#!/usr/bin/python
# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

DOCUMENTATION = r"""
module: microceph_disk
short_description: Add a disk of the host to MicroCeph as an OSD, or remove it
version_added: 0.1.0
description:
  - Make one disk of the host where the module runs an OSD of MicroCeph, or remove the OSD of that disk.
  - The module talks to the control socket of the MicroCeph daemon on the host. It needs root.
  - The module finds the OSD by the disk path and the name of this host. It never changes an OSD of another member.
  - With O(state=absent) the daemon moves the data away before it removes the OSD, and refuses when that is not safe. This can take a long time.
  - After a change the module reads the disks of MicroCeph again. It fails when a new OSD is not there or a removed OSD is still there.
author:
  - Sean McAvoy (@smcavoy)
attributes:
  check_mode:
    support: full
    description: The module reports whether it would add or remove the OSD.
  diff_mode:
    support: none
    description: The module returns no diff.
options:
  path:
    description:
      - The path of the disk on this host, for example V(/dev/sdb) or a path below C(/dev/disk/by-id).
      - MicroCeph stores a stable path below C(/dev/disk/by-id). The module compares the devices that the paths point to.
    type: path
    required: true
  state:
    description: The wanted state of the disk.
    type: str
    choices:
      present: The disk is an OSD.
      absent: The disk is not an OSD.
    default: present
  wipe:
    description:
      - Whether MicroCeph wipes the disk before it makes the OSD. All data on the disk is lost.
      - The module uses it only when it adds the disk. A disk that was an OSD before needs it.
    type: bool
    default: false
  encrypt:
    description:
      - Whether MicroCeph encrypts the disk. The snap needs the C(dm-crypt) connection for that.
      - The module uses it only when it adds the disk. It does not change a disk that is an OSD already.
      - MicroCeph 20.2.1 restarted the OSD service of the host when it added an encrypted disk, so the other OSDs of the host were down for some seconds.
    type: bool
    default: false
  force:
    description:
      - With O(state=absent), remove the OSD without the safety checks of the daemon, as C(microceph disk remove --bypass-safety-checks) does.
      - The daemon then does not wait until the data is in another place, and it removes an OSD when fewer than three OSDs stay.
      - It does not replace O(confirm_failure_domain_downgrade). MicroCeph 20.2.1 refused a removal with O(force) alone when the
        removal left fewer than three hosts with an OSD.
      - Data can be lost.
    type: bool
    default: false
  confirm_failure_domain_downgrade:
    description:
      - With O(state=absent), let the daemon change the failure domain from host to OSD when the removal leaves fewer than three hosts with an OSD.
      - MicroCeph 20.2.1 still refused the removal when fewer than three OSDs stayed. That needs O(force) too.
      - The daemon changes the failure domain back to host when three hosts have an OSD again.
    type: bool
    default: false
  timeout:
    description:
      - Seconds that the daemon waits until the OSD is safe to remove. The module waits 60 seconds longer for the answer and then fails.
      - With O(state=present) it is the time for the answer of the daemon.
    type: int
    default: 1800
  socket:
    description: The control socket of the MicroCeph daemon.
    type: path
    default: /var/snap/microceph/common/state/control.socket
notes:
  - The daemon takes the OSD out, with the CRUSH weight 0, and stops it before it knows that the removal can end. When the removal fails or the
    module stops waiting, the OSD stays like that and Ceph has fewer copies of the data. A new run tries the removal again.
  - MicroCeph 20.2.1 was seen to wait longer than O(timeout) for an OSD whose data had no other place to go. Check that the other OSDs have room
    and that every pool keeps enough hosts before you remove an OSD.
  - The file C(docs/design/facts.md) of the collection lists the steps that brought such an OSD back.
  - A disk that was an OSD before needs O(wipe=true) to become an OSD again.
  - When the disk is gone from the host, for example a dead disk, give O(path) as MicroCeph stores it (RV(disk_path), or the C(disks) of
    M(smcavoy.microcloud.microceph_info)). A kernel name such as V(/dev/sdc) cannot find the OSD then.
  - With O(state=absent), when O(path) is not on the host and no OSD has that path, the module looks for OSDs of this host whose
    stored path is not on the host. If there is one, the module fails and lists those OSDs with their paths, because the task can mean
    one of them. If there is none, the module reports no change.
  - This failure also comes for a task that does not mean such an OSD. A second run of a task that removed the OSD of a dead disk, or
    a task for a disk that left the host long ago, fails while another OSD of this host has a stored path that is not on the host.
    The task reports no change again after the removal of that OSD by its stored path.
  - MicroCeph 20.2.1 left the mapping C(/dev/mapper/luksosd-<osd>) open after the removal of an encrypted OSD. The disk is busy until
    C(cryptsetup close luksosd-<osd>). The module does not close it.
seealso:
  - module: smcavoy.microcloud.microceph_info
"""

EXAMPLES = r"""
- name: Make a new disk an OSD
  smcavoy.microcloud.microceph_disk:
    path: /dev/disk/by-id/scsi-0QEMU_QEMU_HARDDISK_lxd_extra
    wipe: true

- name: Remove the OSD of a disk and wait up to one hour for the data to move
  smcavoy.microcloud.microceph_disk:
    path: /dev/sdc
    state: absent
    timeout: 3600
"""

RETURN = r"""
osd:
  description: The number of the OSD. With O(state=absent) it is the OSD that the module removed or would remove.
  returned: when the disk is or was an OSD
  type: int
disk_path:
  description: The stable path of the disk in MicroCeph.
  returned: when the disk is or was an OSD
  type: str
installed:
  description: Whether the MicroCeph snap runs on the host.
  returned: always
  type: bool
initialized:
  description: Whether the host is a member of a MicroCeph cluster.
  returned: always
  type: bool
"""

import os
import typing as t

from ansible.module_utils.basic import AnsibleModule

from ansible_collections.smcavoy.microcloud.plugins.module_utils._micro import MicroClient, MicroError, read_state


def local_disks(client: MicroClient, name: str) -> list[dict[str, t.Any]]:
    """Return the OSDs of this host as MicroCeph stores them."""
    return [disk for disk in client.get("/1.0/disks") or [] if disk.get("location") == name]


def find_disk(client: MicroClient, name: str, path: str) -> dict[str, t.Any] | None:
    """Return the OSD of this host that uses the disk at the path."""
    real = os.path.realpath(path)
    for disk in local_disks(client, name):
        stored = str(disk.get("path"))
        if stored == path or os.path.realpath(stored) == real:
            return disk
    return None


def gone_disks(client: MicroClient, name: str) -> list[dict[str, t.Any]]:
    """Return the OSDs of this host whose stored path is not on the host."""
    return [disk for disk in local_disks(client, name) if not os.path.exists(str(disk.get("path")))]


def add_disk(client: MicroClient, params: dict[str, t.Any]) -> None:
    """Ask the daemon for the OSD. The daemon answers a failure for a path as a success with a report, so read the report."""
    answer = client.post("/1.0/disks", {"path": [params["path"]], "wipe": params["wipe"], "encrypt": params["encrypt"]}, timeout=params["timeout"]) or {}
    if answer.get("validation_error"):
        raise MicroError(f"microceph did not add {params['path']}: {answer['validation_error']}")
    reports = answer.get("report") or []
    for report in reports:
        if report.get("report") != "Success":
            raise MicroError(f"microceph did not add {report.get('path')}: {report.get('error') or report.get('report')}")
    if not reports:
        raise MicroError(f"microceph returned no report for {params['path']}")


def after_refusal(text: str) -> str:
    """Return what to tell the user after a failed removal. The two refusals here came before the daemon touched the OSD."""
    if "confirm-failure-domain-downgrade" in text:
        return "The OSD is not changed. Set confirm_failure_domain_downgrade to true to allow the removal."
    if "we need at least" in text:
        return "The OSD is not changed. With force and confirm_failure_domain_downgrade the daemon removes it; Ceph then has fewer copies of the data."
    return "The OSD can now be down and out with the CRUSH weight 0; see the notes of the module."


def main() -> None:
    module = AnsibleModule(
        argument_spec={
            "path": {"type": "path", "required": True},
            "state": {"type": "str", "choices": ["present", "absent"], "default": "present"},
            "wipe": {"type": "bool", "default": False},
            "encrypt": {"type": "bool", "default": False},
            "force": {"type": "bool", "default": False},
            "confirm_failure_domain_downgrade": {"type": "bool", "default": False},
            "timeout": {"type": "int", "default": 1800},
            "socket": {"type": "path", "default": "/var/snap/microceph/common/state/control.socket"},
        },
        supports_check_mode=True,
    )
    params = module.params
    present = params["state"] == "present"
    client = MicroClient("microceph", params["socket"])
    result: dict[str, t.Any] = {"changed": False, "installed": client.installed(), "initialized": False}
    try:
        result.update(read_state(client))
        if not result["initialized"]:
            if module.check_mode:
                # A play in check mode has not made the cluster yet.
                result["changed"] = present
                module.exit_json(**result)
            module.fail_json(msg="This host is not in a MicroCeph cluster." if result["installed"] else "MicroCeph is not installed on this host.", **result)
        name = str(result["name"])
        disk = find_disk(client, name, params["path"])
        if disk:
            result.update(osd=disk.get("osd"), disk_path=disk.get("path"))
        if not present and not disk and not os.path.exists(params["path"]):
            # The path points to nothing, so the module cannot compare devices. When an OSD of this host lost its disk, the task
            # can mean that OSD. Without such an OSD there is no doubt: nothing to remove.
            gone = gone_disks(client, name)
            if gone:
                listed = ", ".join(f"OSD {item.get('osd')} at {item.get('path')}" for item in gone)
                module.fail_json(
                    msg=f"The host has no disk at {params['path']} and no OSD of {name} has that path, but the disk of an OSD of {name} is gone: {listed}. "
                    "If the task means such an OSD, give the path as it is listed here. The module cannot find an OSD by a path that is gone.",
                    **result,
                )
        if present == bool(disk):
            module.exit_json(**result)
        if present and not os.path.exists(params["path"]):
            module.fail_json(msg=f"The host has no disk at {params['path']}.", **result)
        result["changed"] = True
        if module.check_mode:
            module.exit_json(**result)
        if present:
            add_disk(client, params)
            disk = find_disk(client, name, params["path"])
            if not disk:
                module.fail_json(msg=f"microceph reported success, but {params['path']} is not an OSD of {name}.", **result)
            result.update(osd=disk.get("osd"), disk_path=disk.get("path"))
        else:
            # The daemon takes the OSD number from the URL. The request must go to the member that has the disk; this socket is that member.
            body = {
                "osd": disk["osd"],
                "bypass_safety": params["force"],
                "confirm_downgrade": params["confirm_failure_domain_downgrade"],
                "prohibit_crush_scaledown": False,
                "timeout": params["timeout"],
            }
            try:
                client.delete(f"/1.0/disks/{int(disk['osd'])}", body, timeout=params["timeout"] + 60)
            except MicroError as exc:
                module.fail_json(msg=f"{exc}. {after_refusal(str(exc))}", **result)
            # Do not trust the answer alone: the OSD must be gone from the disks of this host.
            if any(item.get("osd") == disk["osd"] and item.get("location") == name for item in client.get("/1.0/disks") or []):
                module.fail_json(msg=f"microceph reported success, but OSD {disk['osd']} is still a disk of {name}.", **result)
    except MicroError as exc:
        module.fail_json(msg=str(exc), **result)
    module.exit_json(**result)


if __name__ == "__main__":
    main()
