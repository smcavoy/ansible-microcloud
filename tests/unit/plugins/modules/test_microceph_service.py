# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

"""microceph_service against the fake MicroCeph daemon."""

from __future__ import annotations

import base64
import json
import os
import socket

import pytest

from ansible_collections.smcavoy.microcloud.plugins.modules import microceph_service

from ..fake_micro import FakeError

CERT = "-----BEGIN CERTIFICATE-----\nMIIBfake\n-----END CERTIFICATE-----\n"
# Not a key: a marker text that the tests follow through the module. It is built from parts so that a secret scanner
# does not take it for a real key.
KEY = "-----BEGIN " + "PRIVATE KEY-----\nMIIBsecret\n-----END " + "PRIVATE KEY-----\n"


@pytest.mark.parametrize("state", ["enabled", "disabled"])
def test_not_installed_and_not_initialized(run, microceph, tmp_path, state):
    result = run(microceph_service, {"socket": str(tmp_path / "none.socket"), "name": "rgw", "state": state})
    assert (result["failed"], result["msg"], result["installed"]) == (True, "MicroCeph is not installed on this host.", False)
    microceph.ready = False
    result = run(microceph_service, {"socket": microceph.socket, "name": "rgw", "state": state})
    assert (result["failed"], result["msg"], result["installed"]) == (True, "This host is not in a MicroCeph cluster.", True)
    result = run(microceph_service, {"socket": microceph.socket, "name": "rgw", "state": state}, check_mode=True)
    assert "failed" not in result and result["changed"] is (state == "enabled")
    assert microceph.writes() == []


def test_rgw_enable_no_change_disable_no_change(run, microceph):
    args = {"socket": microceph.socket, "name": "rgw", "port": 8080}

    result = run(microceph_service, args, check_mode=True, diff=True)
    assert result["changed"] is True
    assert result["diff"] == {"before": {"state": "disabled"}, "after": {"state": "enabled", "port": 8080}}
    assert microceph.writes() == []

    result = run(microceph_service, args, diff=True)
    assert (result["changed"], result["services"], result["rgw"]) == (True, ["mds", "mgr", "mon", "rgw"], {"port": 8080})
    assert result["diff"] == {"before": {"state": "disabled"}, "after": {"state": "enabled", "port": 8080}}
    method, path, body = microceph.writes()[0]
    assert (method, path) == ("PUT", "/1.0/services/rgw")
    # MicroCeph 20.2.1 reads the wait flag from "bool". Without it the fake does nothing, as the daemon does.
    assert (body["name"], body["bool"], body["wait"]) == ("rgw", True, True)
    assert json.loads(body["payload"]) == {"Port": 8080, "SSLPort": 443}

    for check in (False, True):
        result = run(microceph_service, args, check_mode=check)
        assert (result["changed"], result["rgw"]) == (False, {"port": 8080})
        assert "diff" not in result
    # Without a port the module takes the running one as it is.
    assert run(microceph_service, {"socket": microceph.socket, "name": "rgw"})["changed"] is False
    assert len(microceph.writes()) == 1

    off = dict(args, state="disabled")
    result = run(microceph_service, off, check_mode=True)
    assert (result["changed"], result["services"]) == (True, ["mds", "mgr", "mon", "rgw"])
    result = run(microceph_service, off, diff=True)
    assert (result["changed"], result["services"], result["rgw"]) == (True, ["mds", "mgr", "mon"], {})
    assert result["diff"] == {"before": {"state": "enabled", "port": 8080}, "after": {"state": "disabled"}}
    assert microceph.writes()[1] == ("DELETE", "/1.0/services/rgw", None)

    result = run(microceph_service, off)
    assert result["changed"] is False
    assert len(microceph.writes()) == 2
    assert not os.path.exists(microceph.conf)


def test_rgw_other_port_is_disable_and_enable(run, microceph):
    run(microceph_service, {"socket": microceph.socket, "name": "rgw", "port": 8080})
    result = run(microceph_service, {"socket": microceph.socket, "name": "rgw", "port": 8081}, check_mode=True, diff=True)
    assert result["changed"] is True
    assert result["diff"] == {"before": {"state": "enabled", "port": 8080}, "after": {"state": "enabled", "port": 8081}}
    assert len(microceph.writes()) == 1

    result = run(microceph_service, {"socket": microceph.socket, "name": "rgw", "port": 8081})
    assert (result["changed"], result["rgw"]) == (True, {"port": 8081})
    assert [(request[0], request[1]) for request in microceph.writes()[1:]] == [("DELETE", "/1.0/services/rgw"), ("PUT", "/1.0/services/rgw")]
    assert run(microceph_service, {"socket": microceph.socket, "name": "rgw", "port": 8081})["changed"] is False


def test_rgw_default_port(run, microceph):
    result = run(microceph_service, {"socket": microceph.socket, "name": "rgw"})
    assert (result["changed"], result["rgw"]) == (True, {"port": 80})


def test_rgw_certificate(run, microceph, shown, masked):
    args = {"socket": microceph.socket, "name": "rgw", "port": 8080, "ssl_port": 8443, "ssl_certificate": CERT, "ssl_private_key": KEY}
    result = run(microceph_service, args)
    assert result["changed"] is True
    assert result["rgw"] == {"port": 8080, "ssl_port": 8443, "ssl_certificate": f"{microceph.dir}/server.crt"}
    assert "MIIBsecret" not in json.dumps(shown(result))
    assert masked(result, "ssl_private_key", KEY)
    assert run(microceph_service, args)["changed"] is False
    # Another certificate is a change. Another key alone is not: the module cannot read the key of the daemon.
    assert run(microceph_service, dict(args, ssl_private_key=KEY.replace("secret", "other")))["changed"] is False
    assert run(microceph_service, dict(args, ssl_certificate=CERT.replace("fake", "new")), check_mode=True)["changed"] is True
    assert run(microceph_service, dict(args, ssl_port=9443), check_mode=True)["changed"] is True

    payload = json.loads(microceph.writes()[0][2]["payload"])
    assert sorted(payload) == ["Port", "SSLCertificate", "SSLPort", "SSLPrivateKey"]
    assert base64.b64decode(payload["SSLPrivateKey"]).decode() == KEY

    result = run(microceph_service, {"socket": microceph.socket, "name": "rgw", "ssl_certificate": CERT})
    assert result["failed"] is True and "parameters are required together: ssl_certificate, ssl_private_key" in result["msg"]
    result = run(microceph_service, {"socket": microceph.socket, "name": "rgw", "ssl_port": 8443})
    assert result["failed"] is True and "missing parameter(s) required by 'ssl_port': ssl_certificate" in result["msg"]


def test_mds_disable_and_enable(run, microceph):
    args = {"socket": microceph.socket, "name": "mds"}
    assert run(microceph_service, args)["changed"] is False
    result = run(microceph_service, dict(args, state="disabled"), diff=True)
    assert (result["changed"], result["services"]) == (True, ["mgr", "mon"])
    assert result["diff"] == {"before": {"state": "enabled"}, "after": {"state": "disabled"}}
    assert "rgw" not in result
    # Only this host lost its service.
    assert sorted(item["location"] for item in microceph.services if item["service"] == "mds") == ["m2", "m3"]
    assert run(microceph_service, dict(args, state="disabled"))["changed"] is False

    result = run(microceph_service, args)
    assert (result["changed"], result["services"]) == (True, ["mds", "mgr", "mon"])
    assert microceph.writes()[-1] == ("PUT", "/1.0/services/mds", {"name": "mds", "wait": True, "bool": True, "payload": ""})


def test_rgw_option_with_another_service(run, microceph):
    result = run(microceph_service, {"socket": microceph.socket, "name": "mon", "port": 80})
    assert (result["failed"], result["msg"]) == (True, "The option port is only for the service rgw.")


def test_daemon_error_text(run, microceph):
    microceph.errors[("PUT", "/1.0/services/rgw")] = FakeError(500, "failed to place rgw: port 80 is in use", http_status=200)
    result = run(microceph_service, {"socket": microceph.socket, "name": "rgw"})
    assert (result["failed"], result["changed"]) == (True, True)
    assert result["msg"] == "microceph: PUT /1.0/services/rgw: failed to place rgw: port 80 is in use"


def test_success_without_the_service_is_a_failure(run, microceph, monkeypatch):
    # The daemon answers success and the service is not there, as it does for a request without the wait flag.
    monkeypatch.setattr(microceph, "_enable", lambda body: None)
    result = run(microceph_service, {"socket": microceph.socket, "name": "rgw"})
    assert (result["failed"], result["msg"]) == (True, "microceph reported success, but the service rgw is not on m1.")


def test_rgw_change_whose_enable_fails_says_that_rgw_is_disabled(run, microceph):
    run(microceph_service, {"socket": microceph.socket, "name": "rgw", "port": 8080})
    microceph.errors[("PUT", "/1.0/services/rgw")] = FakeError(500, "failed to place rgw: port 8081 is in use", http_status=200)
    result = run(microceph_service, {"socket": microceph.socket, "name": "rgw", "port": 8081}, diff=True)
    assert (result["failed"], result["changed"]) == (True, True)
    assert result["msg"] == (
        "microceph: PUT /1.0/services/rgw: failed to place rgw: port 8081 is in use. "
        "The module disabled rgw on m1 to change its options, and the enable with the new options failed. rgw is now disabled on m1."
    )
    assert (result["services"], result["rgw"]) == (["mds", "mgr", "mon"], {})
    assert result["diff"] == {"before": {"state": "enabled", "port": 8080}, "after": {"state": "disabled"}}
    # A new run of the same task enables RGW with the options of the task.
    del microceph.errors[("PUT", "/1.0/services/rgw")]
    result = run(microceph_service, {"socket": microceph.socket, "name": "rgw", "port": 8081})
    assert (result["changed"], result["rgw"]) == (True, {"port": 8081})


def test_rgw_check_mode_diff_is_the_diff_of_the_run_with_tls(run, microceph):
    tls = {"socket": microceph.socket, "name": "rgw", "port": 8080, "ssl_port": 8443, "ssl_certificate": CERT, "ssl_private_key": KEY}
    path = f"{microceph.dir}/server.crt"
    with_tls = {"state": "enabled", "port": 8080, "ssl_port": 8443, "ssl_certificate": path}

    # A new RGW with TLS.
    planned = run(microceph_service, tls, check_mode=True, diff=True)["diff"]
    assert planned == {"before": {"state": "disabled"}, "after": with_tls}
    assert run(microceph_service, tls, diff=True)["diff"] == planned

    # Another port: the certificate stays, so the diff must not show that it goes away.
    planned = run(microceph_service, dict(tls, port=8081), check_mode=True, diff=True)["diff"]
    assert planned == {"before": with_tls, "after": dict(with_tls, port=8081)}
    assert run(microceph_service, dict(tls, port=8081), diff=True)["diff"] == planned

    # A task without the certificate makes an RGW without TLS: here the certificate does go away.
    planned = run(microceph_service, {"socket": microceph.socket, "name": "rgw", "port": 8082}, check_mode=True, diff=True)["diff"]
    assert planned == {"before": dict(with_tls, port=8081), "after": {"state": "enabled", "port": 8082}}
    assert run(microceph_service, {"socket": microceph.socket, "name": "rgw", "port": 8082}, diff=True)["diff"] == planned


HINT = (
    " The module did not disable it. A play that disables {0} on more than one host must run on one host at a time (serial or throttle 1): "
    "this check cannot see a task that runs on another host at the same moment. Set force to true to disable it without this check."
)
STOPS_FIRST = "MicroCeph stops the mon before Ceph takes it from the map, and without a majority of the mons the cluster stops and the removal does not end."


@pytest.mark.parametrize("service", ["mgr", "mds"])
def test_the_last_mgr_or_mds_stays_without_force(run, microceph, service):
    args = {"socket": microceph.socket, "name": service, "state": "disabled"}
    # A play on one host at a time: the first two hosts lose the service, the third is refused.
    for host in ("m1", "m2"):
        microceph.name = host
        assert run(microceph_service, args)["changed"] is True
    microceph.name = "m3"
    for check in (True, False):
        result = run(microceph_service, args, check_mode=check)
        assert (result["failed"], result["changed"]) == (True, False)
        assert result["msg"] == f"{service} on m3 is the last {service} of the cluster." + HINT.format(service)
        assert service in result["services"]
    assert len(microceph.writes()) == 2
    # With force the module asks the daemon, and a second run reports no change.
    result = run(microceph_service, dict(args, force=True))
    assert (result["changed"], service in result["services"]) == (True, False)
    assert run(microceph_service, args)["changed"] is False


def test_mon_guard_reads_the_quorum_of_ceph(run, microceph, commands):
    commands.install("microceph.ceph")
    args = {"socket": microceph.socket, "name": "mon", "state": "disabled"}

    # Three mons, and the mon of m3 does not run. MicroCeph still lists it. Without the mon of m1 one of two is left: no majority.
    commands.output("microceph.ceph", "quorum_status", microceph.quorum_status(down=("m3",)))
    for check in (True, False):
        result = run(microceph_service, args, check_mode=check)
        assert (result["failed"], result["changed"]) == (True, False)
        assert result["msg"] == (
            "The monitor map of Ceph has 3 mons, and without the mon of m1 only 1 of them is in the quorum; Ceph needs 2. "
            "Other mons that are not in the quorum: m3. " + STOPS_FIRST + HINT.format("mon")
        )
    assert microceph.writes() == []
    assert commands.calls("microceph.ceph")[0]["args"] == ["--connect-timeout", "10", "--format", "json", "quorum_status"]

    # All three run, one host at a time: the first host loses its mon. The second is refused, because one mon of two is no majority.
    commands.output("microceph.ceph", "quorum_status", microceph.quorum_status())
    result = run(microceph_service, args)
    assert (result["changed"], "mon" in result["services"]) == (True, False)
    microceph.name = "m2"
    commands.output("microceph.ceph", "quorum_status", microceph.quorum_status())
    result = run(microceph_service, args)
    assert result["failed"] is True
    assert result["msg"] == (
        "The monitor map of Ceph has 2 mons, and without the mon of m2 only 1 of them is in the quorum; Ceph needs 2. "
        "Other mons that are not in the quorum: none. " + STOPS_FIRST + HINT.format("mon")
    )
    # A cluster with one mon.
    microceph.services = [item for item in microceph.services if not (item["service"] == "mon" and item["location"] == "m3")]
    commands.output("microceph.ceph", "quorum_status", microceph.quorum_status())
    result = run(microceph_service, args)
    assert result["failed"] is True
    assert result["msg"] == "mon on m2 is the last mon of the cluster. Without a mon the cluster is lost." + HINT.format("mon")
    assert len(microceph.writes()) == 1


def test_mon_guard_when_ceph_does_not_answer(run, microceph, commands):
    # No file with an answer: the fake command fails, as the ceph command does without a quorum.
    commands.install("microceph.ceph")
    args = {"socket": microceph.socket, "name": "mon", "state": "disabled"}
    result = run(microceph_service, args)
    assert (result["failed"], result["changed"]) == (True, False)
    assert result["msg"].startswith("The module cannot read the mon quorum of Ceph (microceph.ceph: database connection failed")
    assert result["msg"].endswith(HINT.format("mon"))
    assert microceph.writes() == []
    # With force the module does not ask Ceph.
    calls = len(commands.calls("microceph.ceph"))
    assert run(microceph_service, dict(args, force=True))["changed"] is True
    assert len(commands.calls("microceph.ceph")) == calls


def test_guard_is_only_for_a_disable_of_mon_mgr_mds(run, microceph, commands):
    commands.install("microceph.ceph")
    # An enable and a disable that changes nothing do not ask Ceph, and rgw has no guard.
    assert run(microceph_service, {"socket": microceph.socket, "name": "mon"})["changed"] is False
    microceph.services = [item for item in microceph.services if not (item["service"] == "mon" and item["location"] == "m1")]
    assert run(microceph_service, {"socket": microceph.socket, "name": "mon", "state": "disabled"})["changed"] is False
    assert run(microceph_service, {"socket": microceph.socket, "name": "rgw", "port": 8080})["changed"] is True
    assert run(microceph_service, {"socket": microceph.socket, "name": "rgw", "state": "disabled"})["changed"] is True
    assert commands.calls("microceph.ceph") == []


def test_rgw_port_of_another_program_fails_before_a_change(run, microceph):
    microceph.other_listeners = {22, 8443}
    # A new RGW: nothing is sent, also in check mode.
    for check in (True, False):
        result = run(microceph_service, {"socket": microceph.socket, "name": "rgw", "port": 22}, check_mode=check)
        assert (result["failed"], result["changed"]) == (True, False)
        assert result["msg"] == "Another program of m1 listens on the port 22 (port), so rgw cannot use it. rgw is not changed: it is disabled."
    assert microceph.writes() == []

    # A running RGW: the module fails before the disable, so RGW keeps its port.
    assert run(microceph_service, {"socket": microceph.socket, "name": "rgw", "port": 8080})["changed"] is True
    tls = {"socket": microceph.socket, "name": "rgw", "port": 22, "ssl_port": 8443, "ssl_certificate": CERT, "ssl_private_key": KEY}
    result = run(microceph_service, tls, diff=True)
    assert (result["failed"], result["changed"], result["rgw"]) == (True, False, {"port": 8080})
    assert result["msg"] == (
        "Another program of m1 listens on the ports 22 (port) and 8443 (ssl_port), so rgw cannot use them. "
        "rgw is not changed: it is enabled with its old options."
    )
    assert "diff" not in result
    assert len(microceph.writes()) == 1 and microceph.rgw_listening == {8080}
    # Without a certificate MicroCeph ignores the TLS port, so the module does not look at 443.
    microceph.other_listeners = {443}
    assert run(microceph_service, {"socket": microceph.socket, "name": "rgw", "port": 8081})["changed"] is True


def test_rgw_own_ports_count_as_free(run, microceph):
    tls = {"socket": microceph.socket, "name": "rgw", "port": 8080, "ssl_port": 8443, "ssl_certificate": CERT, "ssl_private_key": KEY}
    assert run(microceph_service, tls)["changed"] is True
    # The two ports change places, and another certificate with the same ports: the running RGW has these ports.
    result = run(microceph_service, dict(tls, port=8443, ssl_port=8080))
    assert (result["changed"], result["rgw"]["port"], result["rgw"]["ssl_port"]) == (True, 8443, 8080)
    assert run(microceph_service, dict(tls, port=8443, ssl_port=8080, ssl_certificate=CERT.replace("fake", "new")))["changed"] is True
    # No change: the module does not look at the ports at all.
    microceph.other_listeners = {8443}
    assert run(microceph_service, {"socket": microceph.socket, "name": "rgw", "port": 8443})["changed"] is False
    # The default port 80 of a task without a port is checked too.
    microceph.other_listeners = {80}
    result = run(microceph_service, {"socket": microceph.socket, "name": "rgw", "ssl_port": 9443, "ssl_certificate": CERT, "ssl_private_key": KEY})
    assert result["failed"] is True and "listens on the port 80 (port)" in result["msg"]


def test_rgw_that_does_not_listen_after_the_enable(run, microceph):
    microceph.rgw_listens = False
    tls = {"socket": microceph.socket, "name": "rgw", "port": 8080, "ssl_port": 8443, "ssl_certificate": CERT, "ssl_private_key": KEY}
    result = run(microceph_service, tls, diff=True)
    assert (result["failed"], result["changed"]) == (True, True)
    assert result["msg"] == (
        "rgw is enabled in MicroCeph on m1, but after 30 seconds it does not accept a connection on the ports 8080 (port) and 8443 (ssl_port). "
        "rgw does not work. See the log of the snap service microceph.rgw."
    )
    # The result shows what MicroCeph has.
    assert "rgw" in result["services"] and result["rgw"]["port"] == 8080 and result["diff"]["after"]["state"] == "enabled"


def test_port_in_use_and_port_accepts_with_real_sockets(monkeypatch):
    # The fixture microceph is not used here, so these are the real functions.
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        free = probe.getsockname()[1]
    assert microceph_service.port_in_use(free) is False
    assert microceph_service.port_accepts(free, 0) is False
    # A listener on one address only counts.
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", free))
        listener.listen()
        assert microceph_service.port_in_use(free) is True
        assert microceph_service.port_accepts(free, 0) is True
        # A connection that was open and is closed must not keep the port in use.
        with socket.create_connection(("127.0.0.1", free)):
            listener.accept()[0].close()
    assert microceph_service.port_in_use(free) is False
    # The wait ends when the port does not open.
    monkeypatch.setattr(microceph_service.time, "sleep", lambda seconds: None)
    assert microceph_service.port_accepts(free, 0.2) is False
