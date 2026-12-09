# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

"""microovn_info against the fake MicroOVN daemon and a fake microovn.ovn-sbctl command."""

from __future__ import annotations

import json

import pytest

from ansible_collections.smcavoy.microcloud.plugins.modules import microovn_info

from ..fake_micro import FakeError, member

SBCTL = "microovn.ovn-sbctl"
# The JSON that ovn-sbctl 26.03 prints, rows in the order of the database.
ENCAPS = {
    "data": [["m1", "geneve", "10.0.0.11"], ["m3", "geneve", "10.0.0.13"], ["m2", "geneve", "10.0.0.12"], ["m2", "vxlan", "10.0.0.12"]],
    "headings": ["chassis_name", "type", "ip"],
}
CHASSIS = {"data": [["m1", "m1.lxd"], ["m3", "m3.lxd"], ["m2", "m2.lxd"]], "headings": ["name", "hostname"]}


@pytest.fixture
def sbctl(commands):
    commands.install(SBCTL)
    commands.output(SBCTL, "Encap", json.dumps(ENCAPS))
    commands.output(SBCTL, "Chassis", json.dumps(CHASSIS))
    return commands


def test_not_installed(run, tmp_path, sbctl, shown):
    result = run(microovn_info, {"socket": str(tmp_path / "control.socket")})
    assert shown(result) == {"changed": False, "installed": False, "initialized": False}
    assert sbctl.calls(SBCTL) == []


def test_not_initialized(run, microovn, sbctl):
    microovn.ready = False
    result = run(microovn_info, {"socket": microovn.socket})
    assert (result["installed"], result["initialized"], result["version"]) == (True, False, "26.03.0")
    assert "chassis" not in result and "failed" not in result
    assert sbctl.calls(SBCTL) == []


def test_healthy(run, microovn, sbctl):
    result = run(microovn_info, {"socket": microovn.socket}, check_mode=True)
    assert result["changed"] is False and result["initialized"] is True
    assert [(item["name"], item["status"], item["services"]) for item in result["members"]] == [
        (name, "ONLINE", ["central", "chassis", "switch"]) for name in ("m1", "m2", "m3")
    ]
    assert len(result["services"]) == 9 and result["services"][0] == {"service": "central", "location": "m1"}
    assert [(item["name"], item["hostname"], item["tunnel_address"]) for item in result["chassis"]] == [
        ("m1", "m1.lxd", "10.0.0.11"),
        ("m2", "m2.lxd", "10.0.0.12"),
        ("m3", "m3.lxd", "10.0.0.13"),
    ]
    assert result["chassis"][1]["encaps"] == [{"type": "geneve", "ip": "10.0.0.12"}, {"type": "vxlan", "ip": "10.0.0.12"}]
    assert [call["args"] for call in sbctl.calls(SBCTL)] == [
        ["--timeout=30", "--format=json", "--columns=chassis_name,type,ip", "list", "Encap"],
        ["--timeout=30", "--format=json", "--columns=name,hostname", "list", "Chassis"],
    ]
    assert microovn.writes() == []


def test_chassis_without_geneve(run, microovn, sbctl):
    sbctl.output(SBCTL, "Encap", json.dumps(dict(ENCAPS, data=[["m1", "vxlan", "10.0.0.11"]])))
    result = run(microovn_info, {"socket": microovn.socket})
    assert [(item["name"], item["tunnel_address"]) for item in result["chassis"]] == [("m1", ""), ("m2", ""), ("m3", "")]
    assert result["chassis"][2]["encaps"] == []


def test_member_offline(run, microovn, sbctl):
    microovn.members[1] = member("m2", 2, 6443, status="UNREACHABLE")
    microovn.services = [item for item in microovn.services if not (item["location"] == "m3" and item["service"] == "central")]
    result = run(microovn_info, {"socket": microovn.socket})
    assert [(item["name"], item["status"]) for item in result["members"]] == [("m1", "ONLINE"), ("m2", "UNREACHABLE"), ("m3", "ONLINE")]
    assert result["members"][2]["services"] == ["chassis", "switch"]
    assert "failed" not in result


def test_sbctl_fails(run, microovn, commands):
    commands.install(SBCTL)
    result = run(microovn_info, {"socket": microovn.socket, "timeout": 5})
    assert result["failed"] is True
    assert result["msg"] == "microovn.ovn-sbctl list Encap failed with code 1: microovn.ovn-sbctl: database connection failed (No such file or directory)"
    # The members are in the result of the failed task.
    assert len(result["members"]) == 3
    assert commands.calls(SBCTL)[0]["args"][0] == "--timeout=5"

    # Without the chassis the module does not need the command.
    result = run(microovn_info, {"socket": microovn.socket, "chassis": False})
    assert "failed" not in result and "chassis" not in result
    assert len(commands.calls(SBCTL)) == 1


def test_sbctl_prints_no_json(run, microovn, sbctl):
    sbctl.output(SBCTL, "Chassis", "name hostname\nm1 m1.lxd\n")
    result = run(microovn_info, {"socket": microovn.socket})
    assert (result["failed"], result["msg"]) == (True, "microovn.ovn-sbctl list Chassis did not print the JSON table that the module expects")


def test_daemon_error_text(run, microovn, sbctl):
    microovn.errors[("GET", "/1.0/services")] = FakeError(500, "failed to read the services: database is locked")
    result = run(microovn_info, {"socket": microovn.socket})
    assert (result["failed"], result["msg"]) == (True, "microovn: GET /1.0/services: failed to read the services: database is locked")
