# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

"""microceph_disk against the fake MicroCeph daemon."""

from __future__ import annotations

import os

import pytest

from ansible_collections.smcavoy.microcloud.plugins.modules import microceph_disk

from ..fake_micro import FakeError


@pytest.mark.parametrize("state", ["present", "absent"])
def test_not_installed_and_not_initialized(run, microceph, tmp_path, state):
    result = run(microceph_disk, {"socket": str(tmp_path / "none.socket"), "path": "/dev/sdc", "state": state})
    assert (result["failed"], result["msg"], result["installed"]) == (True, "MicroCeph is not installed on this host.", False)
    microceph.ready = False
    result = run(microceph_disk, {"socket": microceph.socket, "path": "/dev/sdc", "state": state})
    assert (result["failed"], result["msg"], result["installed"]) == (True, "This host is not in a MicroCeph cluster.", True)
    # In check mode the play has not made the cluster yet: a disk would be added, and there is nothing to remove.
    result = run(microceph_disk, {"socket": microceph.socket, "path": "/dev/sdc", "state": state}, check_mode=True)
    assert "failed" not in result and result["changed"] is (state == "present")
    assert microceph.writes() == []


def test_add_then_no_change_then_remove_then_no_change(run, microceph):
    kernel, stable = microceph.add_spare()
    args = {"socket": microceph.socket, "path": kernel, "wipe": True}

    result = run(microceph_disk, args, check_mode=True)
    assert result["changed"] is True and "osd" not in result
    assert microceph.writes() == []

    result = run(microceph_disk, args)
    assert (result["changed"], result["osd"], result["disk_path"]) == (True, 4, stable)
    assert microceph.writes() == [("POST", "/1.0/disks", {"path": [kernel], "wipe": True, "encrypt": False})]

    # The second run finds the OSD by the kernel name and by the stable name, also in check mode.
    for path, check in ((kernel, False), (stable, False), (kernel, True)):
        result = run(microceph_disk, dict(args, path=path), check_mode=check)
        assert (result["changed"], result["osd"], result["disk_path"]) == (False, 4, stable)
    assert len(microceph.writes()) == 1

    result = run(microceph_disk, dict(args, state="absent"), check_mode=True)
    assert (result["changed"], result["osd"]) == (True, 4)
    assert len(microceph.writes()) == 1

    result = run(microceph_disk, dict(args, state="absent", timeout=90))
    assert (result["changed"], result["osd"], result["disk_path"]) == (True, 4, stable)
    body = {"osd": 4, "bypass_safety": False, "confirm_downgrade": False, "prohibit_crush_scaledown": False, "timeout": 90}
    assert microceph.writes()[1] == ("DELETE", "/1.0/disks/4", body)
    assert [disk["osd"] for disk in microceph.disks] == [1, 2, 3]

    result = run(microceph_disk, dict(args, state="absent"))
    assert result["changed"] is False and "osd" not in result
    assert len(microceph.writes()) == 2

    # A disk that was an OSD needs a wipe before the daemon takes it again.
    result = run(microceph_disk, dict(args, wipe=False))
    assert result["failed"] is True
    assert result["msg"] == f"microceph did not add {kernel}: data device {stable} is not pristine (contains data) - use --wipe to override"
    assert run(microceph_disk, args)["osd"] == 4


def test_only_the_osd_of_this_host(run, microceph):
    # Every member has an OSD on the same stable path. The module on m2 must take OSD 2, never OSD 1 or 3.
    microceph.name = "m2"
    both = {"force": True, "confirm_failure_domain_downgrade": True}
    result = run(microceph_disk, dict({"socket": microceph.socket, "path": microceph.ceph_path, "state": "absent"}, **both))
    assert (result["changed"], result["osd"]) == (True, 2)
    assert [request[1] for request in microceph.writes()] == ["/1.0/disks/2"]
    assert [disk["osd"] for disk in microceph.disks] == [1, 3]
    # A host without an OSD on the path does nothing, although other members have one there.
    microceph.name = "m4"
    result = run(microceph_disk, {"socket": microceph.socket, "path": microceph.ceph_path, "state": "absent"})
    assert result["changed"] is False
    assert len(microceph.writes()) == 1


def test_force_and_downgrade(run, microceph):
    # Three hosts with one OSD each, as MicroCeph 20.2.1 answered on a live bed. Each refusal leaves the OSD as it is.
    args = {"socket": microceph.socket, "path": microceph.ceph_path, "state": "absent"}
    downgrade = "microceph: DELETE /1.0/disks/1: removing osd.1 would require a downgrade of the automatic crush rule from 'host' to 'osd' level."
    for more in ({}, {"force": True}):
        result = run(microceph_disk, dict(args, **more))
        assert result["failed"] is True and result["osd"] == 1
        assert result["msg"].startswith(downgrade)
        assert result["msg"].endswith("The OSD is not changed. Set confirm_failure_domain_downgrade to true to allow the removal.")
        assert "CRUSH weight" not in result["msg"]

    result = run(microceph_disk, dict(args, confirm_failure_domain_downgrade=True))
    assert result["failed"] is True
    assert result["msg"] == (
        "microceph: DELETE /1.0/disks/1: cannot remove osd.1 we need at least 3 OSDs, have 3. The OSD is not changed. "
        "With force and confirm_failure_domain_downgrade the daemon removes it; Ceph then has fewer copies of the data."
    )
    assert len(microceph.disks) == 3

    result = run(microceph_disk, dict(args, force=True, confirm_failure_domain_downgrade=True))
    assert result["changed"] is True
    assert microceph.writes()[-1][2] == {"osd": 1, "bypass_safety": True, "confirm_downgrade": True, "prohibit_crush_scaledown": False, "timeout": 1800}
    assert [disk["osd"] for disk in microceph.disks] == [2, 3]


def test_downgrade_with_a_fourth_osd(run, microceph):
    # m2 has two OSDs. The removal of the only OSD of m1 leaves two hosts and three OSDs: the confirm option is enough.
    microceph.disks.append({"osd": 4, "path": "/dev/disk/by-id/scsi-extra", "location": "m2"})
    args = {"socket": microceph.socket, "path": microceph.ceph_path, "state": "absent"}
    assert "confirm_failure_domain_downgrade to true" in run(microceph_disk, args)["msg"]
    result = run(microceph_disk, dict(args, confirm_failure_domain_downgrade=True))
    assert (result["changed"], result["osd"]) == (True, 1)
    assert [disk["osd"] for disk in microceph.disks] == [2, 3, 4]


def test_removal_that_the_daemon_gave_up(run, microceph):
    kernel = microceph.add_spare()[0]
    assert run(microceph_disk, {"socket": microceph.socket, "path": kernel, "wipe": True})["osd"] == 4
    microceph.stuck_osds.add(4)
    args = {"socket": microceph.socket, "path": kernel, "state": "absent"}
    result = run(microceph_disk, args)
    assert result["failed"] is True and result["osd"] == 4
    assert result["msg"].startswith("microceph: DELETE /1.0/disks/4: failed to purge osd.4: Failed to run: ceph osd purge osd.4")
    assert result["msg"].endswith("The OSD can now be down and out with the CRUSH weight 0; see the notes of the module.")
    assert len(microceph.disks) == 4
    assert run(microceph_disk, dict(args, force=True))["changed"] is True


def test_gone_disk_is_found_by_the_stored_path_only(run, microceph):
    # Seen on a live bed: the disk of an OSD was taken from the host. Its kernel name and its stable link are gone.
    kernel, stable = microceph.add_spare()
    assert run(microceph_disk, {"socket": microceph.socket, "path": kernel, "wipe": True})["osd"] == 4
    os.unlink(stable)
    os.unlink(kernel)
    # The kernel name cannot find the OSD. The doubt is real, so the task fails and lists the OSD whose disk is gone.
    for more, check in (({}, False), ({"force": True}, False), ({}, True)):
        result = run(microceph_disk, dict({"socket": microceph.socket, "path": kernel, "state": "absent"}, **more), check_mode=check)
        assert result["failed"] is True and result["changed"] is False and "osd" not in result
        assert result["msg"] == (
            f"The host has no disk at {kernel} and no OSD of m1 has that path, but the disk of an OSD of m1 is gone: OSD 4 at {stable}. "
            "If the task means such an OSD, give the path as it is listed here. The module cannot find an OSD by a path that is gone."
        )
    assert len(microceph.disks) == 4 and microceph.writes()[1:] == []
    result = run(microceph_disk, {"socket": microceph.socket, "path": stable, "state": "absent"})
    assert (result["changed"], result["osd"], result["disk_path"]) == (True, 4, stable)
    assert len(microceph.disks) == 3
    # The second run of the same task, and a run with the kernel name: no OSD of this host has a path that is gone, so no change.
    for path in (stable, kernel):
        result = run(microceph_disk, {"socket": microceph.socket, "path": path, "state": "absent"})
        assert "failed" not in result and result["changed"] is False and "osd" not in result


def test_second_run_fails_while_another_osd_of_the_host_has_a_gone_disk(run, microceph):
    # m1 has two OSDs whose disks are gone. The second run of the removal of one fails until the other is removed by its stored path.
    first, second = "/dev/disk/by-id/scsi-dead-a", "/dev/disk/by-id/scsi-dead-b"
    microceph.disks.extend([{"osd": 4, "path": first, "location": "m1"}, {"osd": 5, "path": second, "location": "m1"}])
    args = {"socket": microceph.socket, "path": first, "state": "absent"}
    assert run(microceph_disk, args)["changed"] is True
    result = run(microceph_disk, args)
    assert result["failed"] is True and result["changed"] is False
    assert f"but the disk of an OSD of m1 is gone: OSD 5 at {second}. " in result["msg"]
    assert run(microceph_disk, dict(args, path=second))["changed"] is True
    result = run(microceph_disk, args)
    assert "failed" not in result and result["changed"] is False


def test_gone_disk_of_another_host_is_no_doubt(run, microceph):
    # The OSD of m2 lost its disk. A task on m1 for a path that never was a disk reports no change, as before.
    microceph.disks[1]["path"] = "/dev/disk/by-id/scsi-dead"
    result = run(microceph_disk, {"socket": microceph.socket, "path": "/dev/nothing", "state": "absent"})
    assert "failed" not in result and result["changed"] is False


def test_path_on_the_host_that_is_no_osd_is_no_doubt(run, microceph):
    # m1 has an OSD whose disk is gone, and the task names a free disk that is on the host: no change, as before.
    kernel = microceph.add_spare()[0]
    microceph.disks.append({"osd": 4, "path": "/dev/disk/by-id/scsi-dead", "location": "m1"})
    result = run(microceph_disk, {"socket": microceph.socket, "path": kernel, "state": "absent"})
    assert "failed" not in result and result["changed"] is False


def test_missing_path(run, microceph):
    result = run(microceph_disk, {"socket": microceph.socket, "path": "/dev/nope"})
    assert (result["failed"], result["msg"]) == (True, "The host has no disk at /dev/nope.")
    assert microceph.writes() == []
    # Absent for a path that does not exist is no change: the disk can be gone already.
    assert run(microceph_disk, {"socket": microceph.socket, "path": "/dev/nope", "state": "absent"})["changed"] is False


def test_failure_in_the_report(run, microceph, tmp_path):
    # The daemon answers "success" and puts the failure of the path into a report.
    other = tmp_path / "not-a-disk"
    other.write_text("")
    result = run(microceph_disk, {"socket": microceph.socket, "path": str(other)})
    assert result["failed"] is True
    assert result["msg"] == f"microceph did not add {other}: failed to set stable disk path: invalid disk path: {other}"
    assert len(microceph.disks) == 3


@pytest.mark.parametrize(
    ("answer", "text"),
    [
        ({"validation_error": "no dm-crypt connection", "report": None}, "microceph did not add {path}: no dm-crypt connection"),
        ({"validation_error": "", "report": None}, "microceph returned no report for {path}"),
        ({"validation_error": "", "report": [{"path": "x", "report": "Success", "error": ""}]}, "microceph reported success, but {path} is not an OSD of m1."),
    ],
)
def test_odd_answers_to_an_add(run, microceph, monkeypatch, answer, text):
    kernel = microceph.add_spare()[0]
    real = microceph.handle
    monkeypatch.setattr(microceph, "handle", lambda method, path, query, body: answer if method == "POST" else real(method, path, query, body))
    result = run(microceph_disk, {"socket": microceph.socket, "path": kernel, "encrypt": True})
    assert (result["failed"], result["msg"]) == (True, text.format(path=kernel))


def test_daemon_error_text(run, microceph):
    microceph.errors[("GET", "/1.0/disks")] = FakeError(500, "failed to list disks: database is locked")
    result = run(microceph_disk, {"socket": microceph.socket, "path": microceph.ceph_path})
    assert (result["failed"], result["msg"]) == (True, "microceph: GET /1.0/disks: failed to list disks: database is locked")


def test_removal_that_leaves_the_osd_is_a_failure(run, microceph, monkeypatch):
    # The daemon answers success and the OSD is still in its list.
    real = microceph.handle
    monkeypatch.setattr(microceph, "handle", lambda method, path, query, body: None if method == "DELETE" else real(method, path, query, body))
    result = run(microceph_disk, {"socket": microceph.socket, "path": microceph.ceph_path, "state": "absent"})
    assert (result.get("failed"), result.get("msg")) == (True, "microceph reported success, but OSD 1 is still a disk of m1.")
    assert (result["osd"], result["disk_path"]) == (1, microceph.ceph_path)
