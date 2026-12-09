# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

"""microcloud_info against the fake MicroCloud daemon."""

from __future__ import annotations

from ansible_collections.smcavoy.microcloud.plugins.modules import microcloud_info

from ..fake_micro import FakeError, member


def test_not_installed(run, tmp_path, shown):
    result = run(microcloud_info, {"socket": str(tmp_path / "control.socket")})
    assert shown(result) == {"changed": False, "installed": False, "initialized": False}


def test_not_initialized(run, microcloud):
    microcloud.ready = False
    result = run(microcloud_info, {"socket": microcloud.socket})
    assert (result["installed"], result["initialized"], result["name"], result["version"]) == (True, False, "m1", "3.4.1")
    assert "members" not in result and "healthy" not in result and "failed" not in result
    assert [request[1] for request in microcloud.requests] == ["/core/1.0"]


def test_healthy(run, microcloud):
    result = run(microcloud_info, {"socket": microcloud.socket})
    assert result["changed"] is False
    assert (result["initialized"], result["healthy"], result["problems"]) == (True, True, [])
    assert [item["name"] for item in result["members"]] == ["m1", "m2", "m3"]
    assert [system["name"] for system in result["systems"]] == ["m1", "m2", "m3"]
    first = result["systems"][0]
    assert first["address"] == "10.0.0.11"
    assert first["ceph_services"] == ["mds", "mgr", "mon"]
    assert first["ovn_services"] == ["central", "chassis", "switch"]
    assert sorted(first["clusters"]) == ["LXD", "MicroCeph", "MicroCloud", "MicroOVN"]
    assert first["clusters"]["LXD"][0] == {"name": "m1", "address": "10.0.0.11:8443", "role": "voter", "status": "ONLINE"}
    # No certificate leaves the module.
    assert "CERTIFICATE" not in str(result)
    assert microcloud.writes() == []


def test_check_mode_reads_the_same(run, microcloud):
    assert run(microcloud_info, {"socket": microcloud.socket}, check_mode=True)["healthy"] is True


def test_member_offline(run, microcloud):
    microcloud.members[1] = member("m2", 2, 9443, status="UNREACHABLE")
    result = run(microcloud_info, {"socket": microcloud.socket})
    assert result["healthy"] is False
    assert result["problems"] == [
        "MicroCloud member m2 is UNREACHABLE",
        "LXD member m2 is UNREACHABLE",
        "MicroCeph member m2 is UNREACHABLE",
        "MicroCloud member m2 is UNREACHABLE",
        "MicroOVN member m2 is UNREACHABLE",
    ]
    assert "failed" not in result


def test_member_missing_in_one_service(run, microcloud):
    status = microcloud.status()
    for system in status:
        system["clusters"]["MicroOVN"] = system["clusters"]["MicroOVN"][:2]
    microcloud.status = lambda: status
    result = run(microcloud_info, {"socket": microcloud.socket})
    assert result["problems"] == ["MicroOVN has no member m3"]
    assert result["healthy"] is False


def test_no_status(run, microcloud):
    microcloud.status = lambda: []
    assert run(microcloud_info, {"socket": microcloud.socket})["problems"] == ["MicroCloud returned no status"]


def test_daemon_error_text(run, microcloud):
    microcloud.errors[("GET", "/1.0/status")] = FakeError(500, "Failed to get the status of MicroOVN: context deadline exceeded")
    result = run(microcloud_info, {"socket": microcloud.socket})
    assert result["failed"] is True
    assert result["msg"] == "microcloud: GET /1.0/status: Failed to get the status of MicroOVN: context deadline exceeded"
    # What the module read before the error is in the result.
    assert result["initialized"] is True and len(result["members"]) == 3


def test_one_member_sees_another_view(run, microcloud):
    # Only the view of m3 has m2 as not online. The module sorts the members by name, so that view is the last one.
    status = microcloud.status()
    view = next(system for system in status if system["name"] == "m3")
    view["clusters"] = dict(view["clusters"], LXD=[dict(item, status="OFFLINE" if item["name"] == "m2" else "ONLINE") for item in view["clusters"]["LXD"]])
    microcloud.status = lambda: status
    result = run(microcloud_info, {"socket": microcloud.socket})
    assert (result["healthy"], result["problems"]) == (False, ["LXD member m2 is OFFLINE"])


def test_member_without_the_view_of_a_service(run, microcloud):
    # Seen on a live MicroCloud with the MicroOVN daemon of one member stopped: the entry of that member has no MicroOVN cluster,
    # and the other members see it as not reachable.
    status = microcloud.status()
    for system in status:
        if system["name"] == "m1":
            system["clusters"] = {service: cluster for service, cluster in system["clusters"].items() if service != "MicroOVN"}
            system["ovn_services"] = []
        else:
            system["clusters"] = dict(
                system["clusters"], MicroOVN=[dict(item, status="UNREACHABLE" if item["name"] == "m1" else "ONLINE") for item in system["clusters"]["MicroOVN"]]
            )
    microcloud.status = lambda: status
    result = run(microcloud_info, {"socket": microcloud.socket})
    assert result["healthy"] is False
    assert result["problems"] == ["m1 does not report its MicroOVN cluster", "MicroOVN member m1 is UNREACHABLE"]


def test_status_without_a_member(run, microcloud):
    status = [system for system in microcloud.status() if system["name"] != "m2"]
    microcloud.status = lambda: status
    assert run(microcloud_info, {"socket": microcloud.socket})["problems"] == ["MicroCloud returned no status for m2"]
