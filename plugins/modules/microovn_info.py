#!/usr/bin/python
# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

DOCUMENTATION = r"""
module: microovn_info
short_description: Read the state of MicroOVN on a host
version_added: 0.1.0
description:
  - Read whether the host is in a MicroOVN cluster, the members, the services of each member, and the chassis of OVN with
    their tunnel addresses.
  - The module talks to the control socket of the MicroOVN daemon on the host. The daemon has no call for the chassis, so
    the module runs C(microovn.ovn-sbctl) with JSON output to read them from the OVN Southbound database.
  - The module needs root.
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
    description: The control socket of the MicroOVN daemon.
    type: path
    default: /var/snap/microovn/common/state/control.socket
  chassis:
    description:
      - Whether to read the chassis from the OVN Southbound database.
      - Set it to V(false) on a host where C(microovn.ovn-sbctl) cannot reach the database.
    type: bool
    default: true
  timeout:
    description: Seconds that one run of C(microovn.ovn-sbctl) can take.
    type: int
    default: 30
"""

EXAMPLES = r"""
- name: Read MicroOVN
  smcavoy.microcloud.microovn_info:
  register: ovn

- name: Check that the tunnels use the storage network
  ansible.builtin.assert:
    that: ovn.chassis | map(attribute='tunnel_address') | select('match', '^10[.]0[.]1[.]') | list | length == ovn.chassis | length
"""

RETURN = r"""
installed:
  description: Whether the MicroOVN snap runs on the host.
  returned: always
  type: bool
initialized:
  description: Whether the host is a member of a MicroOVN cluster.
  returned: always
  type: bool
name:
  description: The name of the host in MicroOVN.
  returned: when installed
  type: str
version:
  description: The MicroOVN version.
  returned: when installed
  type: str
members:
  description: The members of the MicroOVN cluster.
  returned: when initialized
  type: list
  elements: dict
  contains:
    name: {description: The member name., type: str}
    address: {description: The address and port of the MicroOVN daemon., type: str}
    role: {description: The database role., type: str}
    status: {description: V(ONLINE) or another status., type: str}
    services: {description: "The services of the member, sorted: V(central), V(chassis), V(switch).", type: list, elements: str}
services:
  description: The MicroOVN services of all members.
  returned: when initialized
  type: list
  elements: dict
  contains:
    service: {description: "The service: V(central), V(chassis) or V(switch).", type: str}
    location: {description: The member that runs the service., type: str}
chassis:
  description: The chassis in the OVN Southbound database, sorted by name.
  returned: when initialized and O(chassis=true)
  type: list
  elements: dict
  contains:
    name: {description: The chassis name. MicroOVN uses the member name., type: str}
    hostname: {description: The host name that the chassis reports., type: str}
    tunnel_address: {description: The address of the Geneve tunnel endpoint. Empty when the chassis has no Geneve tunnel., type: str}
    encaps:
      description: All tunnel endpoints of the chassis.
      type: list
      elements: dict
      contains:
        type: {description: "The tunnel type, for example V(geneve).", type: str}
        ip: {description: The address of the endpoint., type: str}
"""

import json
import typing as t

from ansible.module_utils.basic import AnsibleModule

from ansible_collections.smcavoy.microcloud.plugins.module_utils._micro import MicroClient, MicroError, read_state


def read_table(module: AnsibleModule, table: str, columns: list[str]) -> list[dict[str, t.Any]]:
    """Return the rows of a table of the OVN Southbound database."""
    command = [
        module.get_bin_path("microovn.ovn-sbctl", required=True, opt_dirs=["/snap/bin"]),
        f"--timeout={module.params['timeout']}",
        "--format=json",
        f"--columns={','.join(columns)}",
        "list",
        table,
    ]
    rc, out, err = module.run_command(command)
    if rc != 0:
        lines = [line for line in (err + "\n" + out).splitlines() if line.strip()]
        raise MicroError(f"microovn.ovn-sbctl list {table} failed with code {rc}: {lines[-1] if lines else 'no output'}")
    try:
        answer = json.loads(out)
        return [dict(zip(answer["headings"], row)) for row in answer["data"]]
    except (ValueError, KeyError, TypeError) as exc:
        raise MicroError(f"microovn.ovn-sbctl list {table} did not print the JSON table that the module expects") from exc


def read_chassis(module: AnsibleModule) -> list[dict[str, t.Any]]:
    """Return each chassis with its tunnel endpoints."""
    encaps: dict[str, list[dict[str, str]]] = {}
    for row in read_table(module, "Encap", ["chassis_name", "type", "ip"]):
        encaps.setdefault(str(row["chassis_name"]), []).append({"type": str(row["type"]), "ip": str(row["ip"])})
    chassis = []
    for row in read_table(module, "Chassis", ["name", "hostname"]):
        own = sorted(encaps.get(str(row["name"]), []), key=lambda item: (item["type"], item["ip"]))
        geneve = [item["ip"] for item in own if item["type"] == "geneve"]
        chassis.append({"name": str(row["name"]), "hostname": str(row["hostname"]), "tunnel_address": geneve[0] if geneve else "", "encaps": own})
    return sorted(chassis, key=lambda item: item["name"])


def main() -> None:
    module = AnsibleModule(
        argument_spec={
            "socket": {"type": "path", "default": "/var/snap/microovn/common/state/control.socket"},
            "chassis": {"type": "bool", "default": True},
            "timeout": {"type": "int", "default": 30},
        },
        supports_check_mode=True,
    )
    client = MicroClient("microovn", module.params["socket"])
    result: dict[str, t.Any] = {"changed": False, "installed": client.installed(), "initialized": False}
    try:
        result.update(read_state(client))
        if result["initialized"]:
            services = [{"service": item.get("service"), "location": item.get("location")} for item in client.get("/1.0/services") or []]
            result["services"] = sorted(services, key=lambda item: (str(item["location"]), str(item["service"])))
            result["members"] = client.members()
            for member in result["members"]:
                member["services"] = [str(item["service"]) for item in result["services"] if item["location"] == member["name"]]
            if module.params["chassis"]:
                result["chassis"] = read_chassis(module)
    except MicroError as exc:
        module.fail_json(msg=str(exc), **result)
    module.exit_json(**result)


if __name__ == "__main__":
    main()
