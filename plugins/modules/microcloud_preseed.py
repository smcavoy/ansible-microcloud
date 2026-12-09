#!/usr/bin/python
# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

DOCUMENTATION = r"""
module: microcloud_preseed
short_description: Form a MicroCloud or add hosts to it
version_added: 0.1.0
description:
  - Run C(microcloud preseed) on a host, so that the host forms a MicroCloud with the other hosts of the preseed or joins one.
  - Run the task on all hosts of the preseed in the same play, with the same O(preseed). Use C(async) or enough forks,
    because the first host waits for the others.
  - The first host, the initiator, opens a session. A host that joins tries again until the session is open.
  - The module does nothing on a host that is a member already, if all hosts of the preseed are members.
  - After the run the initiator reads the members. It fails when a host of the preseed is not a member, also when C(microcloud preseed)
    reported no error. A joining host does not compare the lists, because it can end before the other hosts are members.
  - To add hosts, give a preseed that lists only the new hosts. Run it on the new hosts and on one member, the initiator.
  - The module needs root.
author:
  - Sean McAvoy (@smcavoy)
attributes:
  check_mode:
    support: full
    description: The module reports whether it would run the preseed.
  diff_mode:
    support: none
    description: The module returns no diff.
options:
  preseed:
    description:
      - The preseed, as the MicroCloud documentation describes it. Do not put C(session_passphrase) here.
      - It must hold C(systems), and C(initiator) or C(initiator_address).
    type: dict
    required: true
  session_passphrase:
    description: The passphrase of the trust session. The same value on all hosts of one run.
    type: str
    required: true
  initiator:
    description:
      - Whether this host is the initiator, the host that opens the session.
      - The initiator runs the preseed one time. The other hosts try again until O(join_timeout) when the session is not open yet.
    type: bool
    required: true
  join_timeout:
    description: Seconds that a joining host waits for the session of the initiator.
    type: int
    default: 300
  timeout:
    description: Seconds for one run of C(microcloud preseed). The module stops the command after that time and fails. It does not try again then.
    type: int
    default: 1800
  socket:
    description: The control socket of the MicroCloud daemon.
    type: path
    default: /var/snap/microcloud/common/state/control.socket
"""

EXAMPLES = r"""
- name: Form the MicroCloud
  smcavoy.microcloud.microcloud_preseed:
    initiator: "{{ inventory_hostname == groups['microcloud'][0] }}"
    session_passphrase: "{{ passphrase }}"
    preseed:
      initiator_address: 10.0.0.11
      lookup_timeout: 300
      systems:
        - name: m1
          address: 10.0.0.11
          ovn_uplink_interface: eth1
        - name: m2
          address: 10.0.0.12
          ovn_uplink_interface: eth1
      ovn:
        ipv4_gateway: 192.0.2.1/24
        ipv4_range: 192.0.2.100-192.0.2.199
  async: 2400
  poll: 10
"""

RETURN = r"""
members:
  description: The names of the MicroCloud members after the run.
  returned: when the host is a member
  type: list
  elements: str
attempts:
  description: How many times the module ran C(microcloud preseed).
  returned: always
  type: int
output:
  description: The last lines that C(microcloud preseed) printed.
  returned: when the module ran the preseed
  type: str
"""

import json
import time
import typing as t

from ansible.module_utils.basic import AnsibleModule

from ansible_collections.smcavoy.microcloud.plugins.module_utils._micro import MicroClient, MicroError

# A joining host gets these answers while the initiator has no open session yet.
RETRY_TEXTS = ("No active session", "connection refused", "Failed to find an eligible system", "i/o timeout", "no route to host")


def member_names(client: MicroClient) -> list[str]:
    return sorted(str(member["name"]) for member in client.members())


def main() -> None:
    module = AnsibleModule(
        argument_spec={
            "preseed": {"type": "dict", "required": True},
            "session_passphrase": {"type": "str", "required": True, "no_log": True},
            "initiator": {"type": "bool", "required": True},
            "join_timeout": {"type": "int", "default": 300},
            "timeout": {"type": "int", "default": 1800},
            "socket": {"type": "path", "default": "/var/snap/microcloud/common/state/control.socket"},
        },
        supports_check_mode=True,
    )
    preseed = dict(module.params["preseed"])
    systems = preseed.get("systems") or []
    wanted = sorted(str(system.get("name")) for system in systems if isinstance(system, dict) and system.get("name"))
    if not wanted:
        module.fail_json(msg="preseed.systems must list at least one host with a name")
    if not (preseed.get("initiator") or preseed.get("initiator_address")):
        module.fail_json(msg="preseed needs initiator or initiator_address")
    if "session_passphrase" in preseed:
        module.fail_json(msg="Give the passphrase in session_passphrase, not in preseed")

    client = MicroClient("microcloud", module.params["socket"])
    result: dict[str, t.Any] = {"changed": False, "attempts": 0}
    try:
        if not client.installed():
            if module.check_mode:
                module.exit_json(changed=True, attempts=0, msg="MicroCloud is not installed yet")
            module.fail_json(msg=f"MicroCloud has no control socket at {client.path}. Install the snap first.", **result)
        if client.initialized():
            names = member_names(client)
            result["members"] = names
            if set(wanted) <= set(names):
                module.exit_json(**result)
            if not module.params["initiator"]:
                module.fail_json(msg="This host is a member already, but the preseed lists hosts that are not. Only the initiator can add them.", **result)
    except MicroError as exc:
        module.fail_json(msg=str(exc), **result)

    result["changed"] = True
    if module.check_mode:
        module.exit_json(**result)

    preseed["session_passphrase"] = module.params["session_passphrase"]
    text = json.dumps(preseed)
    microcloud = module.get_bin_path("microcloud", required=True, opt_dirs=["/snap/bin"])
    command = [module.get_bin_path("timeout", required=True), str(module.params["timeout"]), microcloud, "preseed"]
    deadline = time.monotonic() + module.params["join_timeout"]
    while True:
        result["attempts"] += 1
        rc, out, err = module.run_command(command, data=text, binary_data=False)
        lines = [line for line in (out + "\n" + err).splitlines() if line.strip()]
        result["output"] = "\n".join(lines[-15:])
        if rc == 0:
            break
        if rc == 124:
            # The exit code of the timeout command when it stopped microcloud.
            limit = f"did not end in {module.params['timeout']} seconds (the option timeout), so the module stopped it"
            module.fail_json(msg=f"microcloud preseed {limit}. Its last line: {lines[-1] if lines else 'no output'}", **result)
        retry = not module.params["initiator"] and any(item in result["output"] for item in RETRY_TEXTS)
        if retry and time.monotonic() < deadline:
            time.sleep(5)
            continue
        module.fail_json(msg=f"microcloud preseed failed with code {rc}: {lines[-1] if lines else 'no output'}", **result)
    try:
        result["members"] = member_names(client)
    except MicroError as exc:
        module.fail_json(msg=f"microcloud preseed ended without an error, but the host is not a member: {exc}", **result)
    missing = sorted(set(wanted) - set(result["members"]))
    if module.params["initiator"] and missing:
        text = f"these hosts of the preseed are not members: {', '.join(missing)}. The members are {', '.join(result['members'])}."
        module.fail_json(msg=f"microcloud preseed ended without an error, but {text}", **result)
    module.exit_json(**result)


if __name__ == "__main__":
    main()
