#!/usr/bin/python
# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

DOCUMENTATION = r"""
module: microceph_info
short_description: Read the state of MicroCeph on a host
version_added: 0.1.0
description:
  - Read whether the host is in a MicroCeph cluster, the members, the disks (OSDs), the services, the pools and the
    cluster config, and the disks of the host that MicroCeph does not use.
  - The module talks to the control socket of the MicroCeph daemon on the host. It needs root.
  - The module does not run C(ceph). It does not return the health of Ceph.
author:
  - Sean McAvoy (@smcavoy)
attributes:
  check_mode:
    support: full
    description: The module does not change anything.
  diff_mode:
    support: none
    description: The module does not change anything.
options:
  socket:
    description: The control socket of the MicroCeph daemon.
    type: path
    default: /var/snap/microceph/common/state/control.socket
seealso:
  - module: smcavoy.microcloud.microceph_disk
  - module: smcavoy.microcloud.microceph_service
"""

EXAMPLES = r"""
- name: Read MicroCeph
  smcavoy.microcloud.microceph_info:
  register: ceph

- name: Stop when the host has no OSD
  ansible.builtin.assert:
    that: ceph.disks | selectattr('location', 'equalto', ceph.name) | list | length > 0

- name: Show the disks that MicroCeph can take
  ansible.builtin.debug:
    msg: "{{ ceph.available_disks | map(attribute='path') | list }}"
"""

RETURN = r"""
installed:
  description: Whether the MicroCeph snap runs on the host.
  returned: always
  type: bool
initialized:
  description: Whether the host is a member of a MicroCeph cluster.
  returned: always
  type: bool
name:
  description: The name of the host in MicroCeph.
  returned: when installed
  type: str
version:
  description: The Ceph and MicroCeph versions, as the daemon reports them.
  returned: when installed
  type: str
members:
  description: The members of the MicroCeph cluster.
  returned: when initialized
  type: list
  elements: dict
  contains:
    name: {description: The member name., type: str}
    address: {description: The address and port of the MicroCeph daemon., type: str}
    role: {description: The database role., type: str}
    status: {description: V(ONLINE) or another status., type: str}
disks:
  description: The disks (OSDs) of all members.
  returned: when initialized
  type: list
  elements: dict
  contains:
    osd: {description: The OSD number., type: int}
    path: {description: The stable path of the disk on its member., type: str}
    location: {description: The member that has the disk., type: str}
services:
  description: The MicroCeph services of all members. An OSD is not a service in this list.
  returned: when initialized
  type: list
  elements: dict
  contains:
    service: {description: "The service, for example V(mon), V(mgr), V(mds) or V(rgw).", type: str}
    location: {description: The member that runs the service., type: str}
    group_id: {description: The group of the service. Empty for most services., type: str}
    info: {description: More data of the service. Empty for most services., type: str}
local_services:
  description: The names of the services on this host, sorted.
  returned: when initialized
  type: list
  elements: str
pools:
  description: The Ceph pools.
  returned: when initialized
  type: list
  elements: dict
  contains:
    pool: {description: The pool name., type: str}
    pool_id: {description: The pool number., type: int}
    size: {description: The number of copies., type: int}
    min_size: {description: The number of copies that the pool needs to take writes., type: int}
    crush_rule: {description: The CRUSH rule of the pool., type: str}
config:
  description: The cluster config that MicroCeph manages, for example C(cluster_network). Each key with its value.
  returned: when initialized
  type: dict
available_disks:
  description:
    - The disks of this host that MicroCeph can take. They have no partition, are not mounted, are not read-only and are not an OSD.
    - This is the list that C(microceph disk list) shows as available.
  returned: when initialized
  type: list
  elements: dict
  contains:
    path: {description: The stable path of the disk. Give it to M(smcavoy.microcloud.microceph_disk)., type: str}
    device: {description: "The kernel name of the disk, for example V(/dev/sdc).", type: str}
    size: {description: The size in bytes., type: int}
    model: {description: The model., type: str}
    type: {description: "The bus type, for example V(scsi) or V(nvme).", type: str}
"""

import typing as t

from ansible.module_utils.basic import AnsibleModule

from ansible_collections.smcavoy.microcloud.plugins.module_utils._micro import MicroClient, MicroError, read_state


def stable_path(disk: dict[str, t.Any]) -> str:
    """Return the path that MicroCeph stores for a disk of /1.0/resources."""
    if disk.get("device_id"):
        return f"/dev/disk/by-id/{disk['device_id']}"
    if disk.get("device_path"):
        return f"/dev/disk/by-path/{disk['device_path']}"
    return f"/dev/{disk.get('id')}"


def available_disks(resources: dict[str, t.Any], disks: list[dict[str, t.Any]], name: str) -> list[dict[str, t.Any]]:
    """Return the disks of this host that are free for MicroCeph, as the microceph CLI selects them."""
    used = {str(disk.get("path")) for disk in disks if disk.get("location") == name}
    found = []
    for disk in resources.get("disks") or []:
        paths = {stable_path(disk), f"/dev/{disk.get('id')}"}
        if disk.get("device_path"):
            paths.add(f"/dev/disk/by-path/{disk['device_path']}")
        if disk.get("partitions") or disk.get("mounted") or disk.get("read_only") or paths & used:
            continue
        found.append(
            {"path": stable_path(disk), "device": f"/dev/{disk.get('id')}", "size": disk.get("size"), "model": disk.get("model"), "type": disk.get("type")}
        )
    return sorted(found, key=lambda item: str(item["path"]))


def main() -> None:
    module = AnsibleModule(
        argument_spec={"socket": {"type": "path", "default": "/var/snap/microceph/common/state/control.socket"}},
        supports_check_mode=True,
    )
    client = MicroClient("microceph", module.params["socket"])
    result: dict[str, t.Any] = {"changed": False, "installed": client.installed(), "initialized": False}
    try:
        result.update(read_state(client))
        if result["initialized"]:
            result["members"] = client.members()
            result["disks"] = sorted(client.get("/1.0/disks") or [], key=lambda disk: int(disk.get("osd") or 0))
            result["services"] = sorted(client.get("/1.0/services") or [], key=lambda item: (str(item.get("location")), str(item.get("service"))))
            result["local_services"] = sorted(str(item.get("service")) for item in result["services"] if item.get("location") == result["name"])
            result["pools"] = client.get("/1.0/pools") or []
            # The daemon reads a JSON body on this GET. An empty object asks for all keys.
            result["config"] = {str(item.get("key")): item.get("value") for item in client.get("/1.0/configs", {}) or []}
            result["available_disks"] = available_disks(client.get("/1.0/resources") or {}, result["disks"], str(result["name"]))
    except MicroError as exc:
        module.fail_json(msg=str(exc), **result)
    module.exit_json(**result)


if __name__ == "__main__":
    main()
