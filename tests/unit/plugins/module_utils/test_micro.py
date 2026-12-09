# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

"""The socket client against a real unix socket."""

from __future__ import annotations

import os
import socket

import pytest

from ansible_collections.smcavoy.microcloud.plugins.module_utils._micro import SOCKETS, MicroClient, MicroError, read_state, strip_member

from ..fake_micro import FakeError


def test_default_sockets():
    assert MicroClient("microceph").path == SOCKETS["microceph"] == "/var/snap/microceph/common/state/control.socket"
    with pytest.raises(MicroError, match="unknown service 'ceph'"):
        MicroClient("ceph")


def test_no_socket(tmp_path):
    client = MicroClient("microovn", str(tmp_path / "control.socket"))
    assert client.installed() is False
    assert read_state(client) == {"installed": False, "initialized": False}
    with pytest.raises(MicroError, match="microovn has no control socket at .*control.socket. Is the snap installed"):
        client.get("/core/1.0")


def test_socket_without_daemon(microcloud):
    # The snap is installed, but the daemon does not listen.
    path = os.path.join(microcloud.dir, "dead.socket")
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.bind(path)
    sock.close()
    client = MicroClient("microcloud", path)
    assert client.installed() is True
    with pytest.raises(MicroError, match="microcloud does not answer on .*dead.socket: GET /core/1.0: .*Connection refused"):
        client.core()


def test_core_members_and_state(microcloud):
    client = MicroClient("microcloud", microcloud.socket)
    assert client.core()["name"] == "m1"
    assert client.initialized() is True
    assert client.members()[0] == {"name": "m1", "address": "10.0.0.11:9443", "role": "voter", "status": "ONLINE"}
    assert read_state(client) == {"installed": True, "initialized": True, "name": "m1", "version": "3.4.1"}
    assert strip_member({"name": "x", "certificate": "secret"}) == {"name": "x", "address": None, "role": None, "status": None}


def test_not_initialized(microcloud):
    microcloud.ready = False
    client = MicroClient("microcloud", microcloud.socket)
    assert client.initialized() is False
    with pytest.raises(MicroError, match="microcloud: GET /core/1.0/cluster: Database is not yet initialized") as info:
        client.members()
    assert info.value.code == 503


def test_error_with_http_200(microceph):
    # MicroCeph answers this error with the HTTP status 200. The client reads the body.
    microceph.errors[("PUT", "/1.0/services/rgw")] = FakeError(500, "rgw service already active on host", http_status=200)
    client = MicroClient("microceph", microceph.socket)
    with pytest.raises(MicroError, match="microceph: PUT /1.0/services/rgw: rgw service already active on host") as info:
        client.put("/1.0/services/rgw", {"name": "rgw"})
    assert info.value.code == 500


def test_bodies_and_methods(microceph):
    client = MicroClient("microceph", microceph.socket)
    # A GET can carry a body: /1.0/configs wants one.
    assert [item["key"] for item in client.get("/1.0/configs", {})] == ["cluster_network", "public_network"]
    with pytest.raises(MicroError, match="GET /1.0/configs: EOF"):
        client.get("/1.0/configs")
    microceph.errors[("POST", "/x")] = FakeError(400, "bad")
    microceph.errors[("DELETE", "/x")] = FakeError(404, "gone")
    for call, code in ((client.post, 400), (client.delete, 404)):
        with pytest.raises(MicroError) as info:
            call("/x", {"a": 1}, timeout=5)
        assert info.value.code == code
    assert [request for request in microceph.requests if request[1] == "/x"] == [("POST", "/x", {"a": 1}), ("DELETE", "/x", {"a": 1})]


@pytest.mark.parametrize(("raw", "text"), [(b"<html>", "not JSON"), (b"[1]", "not a JSON object")])
def test_answer_that_is_not_json(microovn, raw, text):
    microovn.raw_answer = raw
    with pytest.raises(MicroError, match=f"microovn sent an answer that is {text} for GET /core/1.0"):
        MicroClient("microovn", microovn.socket).core()


def test_empty_answer_is_no_metadata(microovn):
    microovn.raw_answer = b""
    assert MicroClient("microovn", microovn.socket).core() == {}


def test_timeout(microovn, monkeypatch):
    # A daemon that takes the connection and never answers.
    path = os.path.join(microovn.dir, "slow.socket")
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.bind(path)
    sock.listen(1)
    try:
        with pytest.raises(MicroError, match="microovn does not answer on .*slow.socket: GET /core/1.0: timed out"):
            MicroClient("microovn", path, timeout=0.2).core()
    finally:
        sock.close()


@pytest.mark.parametrize("raw", [b"", b'{"type": "sync", "metadata": {"name": "x"}}', b"<html>Bad Gateway</html>", b"[1]"])
def test_http_error_status_without_an_error_in_the_body(microovn, raw):
    # The body has no error text, but the HTTP status says that the request failed.
    microovn.raw_answer = raw
    microovn.raw_status = 500
    with pytest.raises(MicroError, match="microovn: GET /core/1.0: HTTP status 500") as info:
        MicroClient("microovn", microovn.socket).core()
    assert info.value.code == 500


def test_error_in_the_body_counts_before_the_status(microceph):
    # The body has an error: its text and its code are the error, with each HTTP status.
    for http_status in (200, 400, 503):
        microceph.errors[("GET", "/x")] = FakeError(404, "osd.99 not found", http_status=http_status)
        with pytest.raises(MicroError, match="microceph: GET /x: osd.99 not found") as info:
            MicroClient("microceph", microceph.socket).get("/x")
        assert info.value.code == 404
