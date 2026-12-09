#!/usr/bin/python
# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

DOCUMENTATION = r"""
module: microcloud_info
short_description: Read the state of MicroCloud on a host
version_added: 0.1.0
description:
  - Read whether the host is in a MicroCloud, its members, and the state of LXD, MicroCeph and MicroOVN on each member.
  - The module talks to the control socket of the MicroCloud daemon on the host. It needs root.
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
    description: The control socket of the MicroCloud daemon.
    type: path
    default: /var/snap/microcloud/common/state/control.socket
"""

EXAMPLES = r"""
- name: Read MicroCloud
  smcavoy.microcloud.microcloud_info:
  register: mc

- name: Stop when a member is not online
  ansible.builtin.assert:
    that: mc.healthy
"""

RETURN = r"""
installed:
  description: Whether the MicroCloud snap runs on the host.
  returned: always
  type: bool
initialized:
  description: Whether the host is a member of a MicroCloud.
  returned: always
  type: bool
name:
  description: The name of the host in MicroCloud.
  returned: when installed
  type: str
version:
  description: The MicroCloud version.
  returned: when installed
  type: str
members:
  description: The members of the MicroCloud cluster.
  returned: when initialized
  type: list
  elements: dict
  contains:
    name: {description: The member name., type: str}
    address: {description: The address and port of the MicroCloud daemon., type: str}
    role: {description: The database role., type: str}
    status: {description: V(ONLINE) or another status., type: str}
systems:
  description: One entry for each member, with the state of each service as that member sees it.
  returned: when initialized
  type: list
  elements: dict
  contains:
    name: {description: The member name., type: str}
    address: {description: The member address., type: str}
    osds: {description: The Ceph disks of the member., type: list, elements: dict}
    ceph_services: {description: The MicroCeph services of the member., type: list, elements: str}
    ovn_services: {description: The MicroOVN services of the member., type: list, elements: str}
    clusters:
      description: The members of each service cluster. The keys are V(LXD), V(MicroCeph), V(MicroOVN) and V(MicroCloud).
      type: dict
healthy:
  description:
    - Whether every member of every service is V(ONLINE) and every member is in every service.
    - Each member has its own view of the service clusters. The module reads the view of every member, so one member that sees
      another one as not online, or that cannot read one of its services, makes this false.
  returned: when initialized
  type: bool
problems:
  description: The reasons why RV(healthy) is false.
  returned: when initialized
  type: list
  elements: str
"""

import typing as t

from ansible.module_utils.basic import AnsibleModule

from ansible_collections.smcavoy.microcloud.plugins.module_utils._micro import MicroClient, MicroError, strip_member


def read_systems(client: MicroClient) -> list[dict[str, t.Any]]:
    """Return the status entries of MicroCloud without certificates."""
    systems = []
    for item in client.get("/1.0/status") or []:
        clusters = {service: [strip_member(member) for member in members or []] for service, members in (item.get("clusters") or {}).items()}
        systems.append(
            {
                "name": item.get("name"),
                "address": item.get("address"),
                "osds": item.get("osds") or [],
                "ceph_services": sorted(service.get("service") for service in item.get("ceph_services") or []),
                "ovn_services": sorted(service.get("service") for service in item.get("ovn_services") or []),
                "clusters": clusters,
            }
        )
    return sorted(systems, key=lambda system: str(system["name"]))


def find_problems(members: list[dict[str, t.Any]], systems: list[dict[str, t.Any]]) -> list[str]:
    """Return why the MicroCloud is not healthy."""
    problems = []
    names = sorted(str(member["name"]) for member in members)
    for member in members:
        if member["status"] != "ONLINE":
            problems.append(f"MicroCloud member {member['name']} is {member['status']}")
    # Each member has its own view of the clusters, and the views can differ. A member whose daemon of a service does not answer
    # has no entry for that service at all.
    services = sorted({service for system in systems for service in system["clusters"]})
    seen: list[str] = []
    for system in systems:
        for service in services:
            if service not in system["clusters"]:
                seen.append(f"{system['name']} does not report its {service} cluster")
                continue
            cluster = system["clusters"][service]
            for member in cluster:
                if str(member["status"]).upper() != "ONLINE":
                    seen.append(f"{service} member {member['name']} is {member['status']}")
            missing = sorted(set(names) - {str(member["name"]) for member in cluster})
            if missing:
                seen.append(f"{service} has no member {', '.join(missing)}")
    missing = sorted(set(names) - {str(system["name"]) for system in systems})
    if systems and missing:
        seen.append(f"MicroCloud returned no status for {', '.join(missing)}")
    # Several members report the same problem with the same words: keep each text one time.
    problems += list(dict.fromkeys(seen))
    if not systems:
        problems.append("MicroCloud returned no status")
    return problems


def main() -> None:
    module = AnsibleModule(
        argument_spec={"socket": {"type": "path", "default": "/var/snap/microcloud/common/state/control.socket"}},
        supports_check_mode=True,
    )
    client = MicroClient("microcloud", module.params["socket"])
    result: dict[str, t.Any] = {"changed": False, "installed": client.installed(), "initialized": False}
    if not result["installed"]:
        module.exit_json(**result)
    try:
        core = client.core()
        result.update(name=core.get("name"), version=core.get("version"), initialized=bool(core.get("ready")))
        if result["initialized"]:
            result["members"] = client.members()
            result["systems"] = read_systems(client)
            result["problems"] = find_problems(result["members"], result["systems"])
            result["healthy"] = not result["problems"]
    except MicroError as exc:
        module.fail_json(msg=str(exc), **result)
    module.exit_json(**result)


if __name__ == "__main__":
    main()
