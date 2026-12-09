# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

"""microceph_info against the fake MicroCeph daemon."""

from __future__ import annotations

from ansible_collections.smcavoy.microcloud.plugins.modules import microceph_info

from ..fake_micro import FakeError, member


def test_not_installed(run, tmp_path, shown):
    result = run(microceph_info, {"socket": str(tmp_path / "control.socket")})
    assert shown(result) == {"changed": False, "installed": False, "initialized": False}


def test_not_initialized(run, microceph):
    microceph.ready = False
    result = run(microceph_info, {"socket": microceph.socket})
    assert (result["installed"], result["initialized"], result["name"]) == (True, False, "m1")
    assert "disks" not in result and "failed" not in result


def test_healthy(run, microceph):
    microceph.disks[0]["path"] = "/dev/disk/by-id/scsi-ceph"
    result = run(microceph_info, {"socket": microceph.socket}, check_mode=True)
    assert result["changed"] is False and result["initialized"] is True
    assert result["version"].startswith("ceph-version: 20.2.1")
    assert [item["status"] for item in result["members"]] == ["ONLINE"] * 3
    assert [(disk["osd"], disk["location"]) for disk in result["disks"]] == [(1, "m1"), (2, "m2"), (3, "m3")]
    assert len(result["services"]) == 9
    assert result["services"][0] == {"service": "mds", "location": "m1", "group_id": "", "info": ""}
    assert result["local_services"] == ["mds", "mgr", "mon"]
    assert [pool["pool"] for pool in result["pools"]] == [".mgr", "lxd_remote"]
    assert result["config"] == {"cluster_network": "10.0.0.11/24", "public_network": "10.0.0.11/24"}
    assert result["available_disks"] == []
    assert "CERTIFICATE" not in str(result)
    # The config call needs a JSON body, and the module writes nothing.
    assert ("GET", "/1.0/configs", {}) in microceph.requests
    assert microceph.writes() == []


def test_available_disks(run, microceph):
    microceph.add_spare()
    # A disk that is an OSD only on another member is free here. A read-only disk and a disk without a stable name are handled too.
    microceph.disks.append({"osd": 9, "path": "/dev/disk/by-id/scsi-other", "location": "m2"})
    microceph.resources += [
        {"id": "sdd", "device_id": "scsi-other", "size": 1 << 30, "model": "X", "type": "scsi", "mounted": False, "read_only": False, "partitions": []},
        {"id": "sr0", "device_id": "cd", "size": 1 << 20, "model": "CD", "type": "cdrom", "mounted": False, "read_only": True, "partitions": []},
        {"id": "vdb", "device_id": "", "device_path": "", "size": 2 << 30, "model": "", "type": "virtio", "mounted": False, "read_only": False},
    ]
    microceph.disks[0]["path"] = "/dev/disk/by-id/scsi-ceph"
    result = run(microceph_info, {"socket": microceph.socket})
    assert result["available_disks"] == [
        {"path": "/dev/disk/by-id/scsi-extra", "device": "/dev/sdc", "size": 4 << 30, "model": "QEMU HARDDISK", "type": "scsi"},
        {"path": "/dev/disk/by-id/scsi-other", "device": "/dev/sdd", "size": 1 << 30, "model": "X", "type": "scsi"},
        {"path": "/dev/vdb", "device": "/dev/vdb", "size": 2 << 30, "model": "", "type": "virtio"},
    ]


def test_member_offline(run, microceph):
    microceph.members[2] = member("m3", 3, 7443, status="UNREACHABLE")
    result = run(microceph_info, {"socket": microceph.socket})
    assert [item["status"] for item in result["members"]] == ["ONLINE", "ONLINE", "UNREACHABLE"]
    assert "failed" not in result


def test_daemon_error_text(run, microceph):
    microceph.errors[("GET", "/1.0/pools")] = FakeError(500, "failed to list pools: Failed to run: ceph osd pool ls detail: exit status 1")
    result = run(microceph_info, {"socket": microceph.socket})
    assert result["failed"] is True
    assert result["msg"] == "microceph: GET /1.0/pools: failed to list pools: Failed to run: ceph osd pool ls detail: exit status 1"
