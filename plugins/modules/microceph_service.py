#!/usr/bin/python
# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

DOCUMENTATION = r"""
module: microceph_service
short_description: Enable or disable a MicroCeph service on a host
version_added: 0.1.0
description:
  - Enable or disable one service of MicroCeph on the host where the module runs, for example the object gateway V(rgw).
  - The module talks to the control socket of the MicroCeph daemon on the host. It needs root.
  - The module waits until the daemon started or stopped the service.
author:
  - Sean McAvoy (@smcavoy)
attributes:
  check_mode:
    support: full
    description:
      - The module reports whether it would enable, disable or change the service.
      - It makes the checks that need no change too, and fails as a run would. These are the check of the ports of V(rgw) and the check
        before a V(mon), V(mgr) or V(mds) is disabled.
  diff_mode:
    support: full
    description: The module returns the state and the RGW options before and after.
options:
  name:
    description:
      - The service.
      - The C(microceph) command cannot disable V(mon), V(mgr) and V(mds). The daemon can, and the module uses the daemon.
      - The daemon disables a V(mon), V(mgr) or V(mds) without a question, also when too few are left then. The module checks that
        before it asks the daemon; see O(force) and the notes.
    type: str
    required: true
    choices: [mon, mgr, mds, rgw]
  state:
    description: The wanted state of the service on this host.
    type: str
    choices:
      enabled: The service runs on this host.
      disabled: The service does not run on this host.
    default: enabled
  port:
    description:
      - The HTTP port of V(rgw). Only for O(name=rgw).
      - If not set, the module does not compare the port of a running V(rgw), and enables a new one on port 80.
    type: int
  ssl_port:
    description:
      - The HTTPS port of V(rgw). Only for O(name=rgw). It needs O(ssl_certificate) and O(ssl_private_key), because MicroCeph ignores it without them.
      - If not set, the module does not compare it, and enables a new V(rgw) with 443.
    type: int
  ssl_certificate:
    description: The TLS certificate of V(rgw), as PEM text. Only for O(name=rgw). The module compares it with the certificate of a running V(rgw).
    type: str
  ssl_private_key:
    description: The private key of O(ssl_certificate), as PEM text. The module does not compare it with the key of a running V(rgw).
    type: str
  force:
    description:
      - With O(state=disabled), disable a V(mon), V(mgr) or V(mds) without the check of the module.
      - Without O(force) the module refuses to disable the last V(mon), a V(mon) without which the other mons are not a majority of
        the mons that Ceph has now, the last V(mgr) and the last V(mds).
      - So the module disables one V(mon) of three, and refuses one of two. MicroCeph 20.2.1 stops the V(mon) first and then asks
        Ceph to remove it. With two mons Ceph had no majority then, and the request of the daemon did not end.
      - A cluster without CephFS needs no V(mds), so O(force) is the way to disable the last one.
      - Without a V(mon) majority the cluster stops, and without any V(mon) it is lost.
      - The option does nothing for V(rgw) and for O(state=enabled).
    type: bool
    default: false
  timeout:
    description: Seconds for one answer of the daemon.
    type: int
    default: 600
  socket:
    description: The control socket of the MicroCeph daemon.
    type: path
    default: /var/snap/microceph/common/state/control.socket
notes:
  - MicroCeph cannot change the options of a running V(rgw). When an option of the task differs, the module disables V(rgw) and enables it again
    with the options of the task. Options that the task does not set then get their defaults.
  - When that enable fails, V(rgw) stays disabled on the host and the error message says so. A new run of the task enables it.
  - Before the module enables or changes V(rgw), it checks that no other program of the host listens on the ports of the new V(rgw),
    on any address. These are O(port) or 80, and with a certificate O(ssl_port) or 443. A port that the running V(rgw) of this host has
    counts as free. If a port is in use the module fails, and V(rgw) stays as it was. MicroCeph itself reports a success for such a
    port, and V(rgw) then does not listen.
  - After the module enabled V(rgw), it waits up to 30 seconds until each of these ports accepts a connection on the host. If one does
    not, the module fails. V(rgw) is then enabled in MicroCeph and does not work; its log says why. A new run of the same task reports
    no change then, because the module makes this check only after an enable.
  - For the check before it disables a V(mon), the module asks Ceph for the quorum with C(microceph.ceph quorum_status), because the
    service list of MicroCeph still names a V(mon) whose daemon does not run. For V(mgr) and V(mds) it counts the service list of MicroCeph.
  - The check reads the state of one moment. Tasks that disable a V(mon) on several hosts at the same time can each pass it.
    Run such a play on one host at a time, with C(serial=1) or C(throttle=1). On a live bed, three tasks at the same time stopped
    all three mons, and the tasks failed after O(timeout). C(snap start --enable microceph.mon) on each host brought the mons back.
seealso:
  - module: smcavoy.microcloud.microceph_info
"""

EXAMPLES = r"""
- name: Run the object gateway on port 8080
  smcavoy.microcloud.microceph_service:
    name: rgw
    port: 8080

- name: Run the object gateway with TLS
  smcavoy.microcloud.microceph_service:
    name: rgw
    port: 8080
    # LXD has the port 8443 on a member of a MicroCloud.
    ssl_port: 8444
    ssl_certificate: "{{ lookup('ansible.builtin.file', 'rgw.crt') }}"
    ssl_private_key: "{{ lookup('ansible.builtin.file', 'rgw.key') }}"

- name: Stop the object gateway
  smcavoy.microcloud.microceph_service:
    name: rgw
    state: disabled

- name: Run a metadata server on this host
  smcavoy.microcloud.microceph_service:
    name: mds

- name: Take the monitor from this host, one host at a time
  smcavoy.microcloud.microceph_service:
    name: mon
    state: disabled
  throttle: 1

- name: Run no metadata server at all, in a cluster without CephFS
  smcavoy.microcloud.microceph_service:
    name: mds
    state: disabled
    force: true
"""

RETURN = r"""
services:
  description: The names of the MicroCeph services on this host after the run, sorted.
  returned: when initialized
  type: list
  elements: str
rgw:
  description: The options of the running V(rgw) on this host after the run, from its config file. Empty when it does not run.
  returned: when initialized and O(name=rgw)
  type: dict
  contains:
    port: {description: The HTTP port., type: int}
    ssl_port: {description: The HTTPS port., type: int}
    ssl_certificate: {description: The path of the certificate file on the host., type: str}
installed:
  description: Whether the MicroCeph snap runs on the host.
  returned: always
  type: bool
initialized:
  description: Whether the host is a member of a MicroCeph cluster.
  returned: always
  type: bool
"""

import base64
import errno
import json
import socket
import time
import typing as t

from ansible.module_utils.basic import AnsibleModule

from ansible_collections.smcavoy.microcloud.plugins.module_utils._micro import MicroClient, MicroError, read_state

# MicroCeph writes the options of RGW here. The daemon has no call that returns them.
RGW_CONF = "/var/snap/microceph/current/conf/radosgw.conf"
# MicroCeph writes the certificate of RGW to this file and names the file in the config.
RGW_CERT = "/var/snap/microceph/common/server.crt"
RGW_OPTIONS = ("port", "ssl_port", "ssl_certificate", "ssl_private_key")
# Seconds to wait until a new RGW accepts a connection on its ports. On a live bed the ports were open when the daemon answered.
RGW_LISTEN_WAIT = 30


def port_in_use(port: int) -> bool:
    """Return whether a program of this host listens on the TCP port, on one address or on all.

    A bind to all addresses fails then, also when the listener has one address only. SO_REUSEADDR keeps a port free that has only
    closed connections left. The bind listens to nothing and the socket is closed at once.
    """
    for family, address in ((socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")):
        try:
            probe = socket.socket(family, socket.SOCK_STREAM)
        except OSError:
            continue
        try:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if family == socket.AF_INET6:
                probe.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            probe.bind((address, port))
        except OSError as exc:
            if exc.errno == errno.EADDRINUSE:
                return True
        finally:
            probe.close()
    return False


def port_accepts(port: int, seconds: float) -> bool:
    """Return whether the TCP port of this host accepts a connection before the seconds are over."""
    end = time.monotonic() + seconds
    while True:
        for address in ("127.0.0.1", "::1"):
            try:
                socket.create_connection((address, port), timeout=2).close()
                return True
            except OSError:
                pass
        if time.monotonic() >= end:
            return False
        time.sleep(1)


def rgw_ports(params: dict[str, t.Any]) -> dict[str, int]:
    """Return the ports of the RGW that a change makes: the options of the task or the defaults."""
    ports = {"port": 80 if params["port"] is None else params["port"]}
    if params["ssl_certificate"] is not None:
        ports["ssl_port"] = 443 if params["ssl_port"] is None else params["ssl_port"]
    return ports


def read_rgw(conf: str) -> dict[str, t.Any]:
    """Return the options of the running RGW from the "rgw frontends" line of its config file."""
    options: dict[str, t.Any] = {}
    try:
        with open(conf, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return options
    for line in lines:
        key, _sep, value = line.partition("=")
        if key.strip() != "rgw frontends":
            continue
        for word in value.split():
            name, sep, text = word.partition("=")
            if sep and name in ("port", "ssl_port"):
                # A port can have an address in front: 10.0.0.1:8080.
                options[name] = int(text.rpartition(":")[2]) if text.rpartition(":")[2].isdigit() else text
            elif sep and name == "ssl_certificate":
                options[name] = text
    return options


def rgw_differs(params: dict[str, t.Any], current: dict[str, t.Any]) -> list[str]:
    """Return the options of the task that the running RGW does not have."""
    differs = [name for name in ("port", "ssl_port") if params[name] is not None and params[name] != current.get(name)]
    if params["ssl_certificate"] is not None:
        try:
            # MicroCeph writes the certificate to a file and names the file in the config.
            with open(str(current.get("ssl_certificate") or ""), encoding="utf-8") as handle:
                same = handle.read().strip() == params["ssl_certificate"].strip()
        except OSError:
            same = False
        if not same:
            differs.append("ssl_certificate")
    return differs


def payload(params: dict[str, t.Any]) -> str:
    """Return the payload of an enable request. The daemon wants a JSON text inside the JSON body."""
    if params["name"] != "rgw":
        return ""
    data: dict[str, t.Any] = {"Port": 80 if params["port"] is None else params["port"], "SSLPort": 443 if params["ssl_port"] is None else params["ssl_port"]}
    if params["ssl_certificate"] is not None:
        data["SSLCertificate"] = base64.b64encode(params["ssl_certificate"].encode()).decode()
        data["SSLPrivateKey"] = base64.b64encode(params["ssl_private_key"].encode()).decode()
    return json.dumps(data)


def local_services(client: MicroClient, name: str) -> list[str]:
    return sorted(str(item.get("service")) for item in client.get("/1.0/services") or [] if item.get("location") == name)


def mon_refusal(module: AnsibleModule, name: str) -> str:
    """Return why the mon of this host must stay, or an empty text. Ceph knows which mons run; the service list of MicroCeph does not."""
    ceph = module.get_bin_path("microceph.ceph", opt_dirs=["/snap/bin"]) or "microceph.ceph"
    rc, out, err = module.run_command([ceph, "--connect-timeout", "10", "--format", "json", "quorum_status"])
    try:
        status = json.loads(out) if rc == 0 else None
        mons = [str(item["name"]) for item in status["monmap"]["mons"]]
        quorum = [str(item) for item in status["quorum_names"]]
    except (KeyError, TypeError, ValueError):
        last = (err or out).strip().splitlines()[-1:] or [f"exit code {rc}"]
        return f"The module cannot read the mon quorum of Ceph ({last[0]}), so it cannot know that the other mons have a majority."
    others = [item for item in mons if item != name]
    if not others:
        return f"mon on {name} is the last mon of the cluster. Without a mon the cluster is lost."
    # MicroCeph stops the mon of this host first and then asks Ceph to take it from the monitor map. Ceph answers that only when
    # the other mons are a majority of the map as it is now, with this mon in it. Seen on a live bed: with two mons the request
    # of the daemon did not end.
    left = [item for item in quorum if item != name]
    need = len(mons) // 2 + 1
    if len(left) < need:
        out_of = ", ".join(item for item in others if item not in left) or "none"
        verb = "is" if len(left) == 1 else "are"
        return (
            f"The monitor map of Ceph has {len(mons)} mons, and without the mon of {name} only {len(left)} of them {verb} in the quorum; "
            f"Ceph needs {need}. Other mons that are not in the quorum: {out_of}. MicroCeph stops the mon before Ceph takes it from the map, "
            "and without a majority of the mons the cluster stops and the removal does not end."
        )
    return ""


def refusal(module: AnsibleModule, client: MicroClient, service: str, name: str) -> str:
    """Return why the module does not disable the mon, mgr or mds of this host, or an empty text."""
    if service == "mon":
        return mon_refusal(module, name)
    if not any(item.get("service") == service and item.get("location") != name for item in client.get("/1.0/services") or []):
        return f"{service} on {name} is the last {service} of the cluster."
    return ""


def describe(enabled: bool, rgw: dict[str, t.Any] | None) -> dict[str, t.Any]:
    return dict({"state": "enabled" if enabled else "disabled"}, **(rgw or {}))


def main() -> None:
    module = AnsibleModule(
        argument_spec={
            "name": {"type": "str", "required": True, "choices": ["mon", "mgr", "mds", "rgw"]},
            "state": {"type": "str", "choices": ["enabled", "disabled"], "default": "enabled"},
            "port": {"type": "int"},
            "ssl_port": {"type": "int"},
            "ssl_certificate": {"type": "str"},
            "ssl_private_key": {"type": "str", "no_log": True},
            "force": {"type": "bool", "default": False},
            "timeout": {"type": "int", "default": 600},
            "socket": {"type": "path", "default": "/var/snap/microceph/common/state/control.socket"},
        },
        required_together=[["ssl_certificate", "ssl_private_key"]],
        required_by={"ssl_port": ["ssl_certificate"]},
        supports_check_mode=True,
    )
    params = module.params
    service = params["name"]
    is_rgw = service == "rgw"
    wanted = params["state"] == "enabled"
    used = [name for name in RGW_OPTIONS if params[name] is not None]
    if used and not is_rgw:
        module.fail_json(msg=f"The option {used[0]} is only for the service rgw.")
    client = MicroClient("microceph", params["socket"])
    result: dict[str, t.Any] = {"changed": False, "installed": client.installed(), "initialized": False}
    try:
        result.update(read_state(client))
        if not result["initialized"]:
            if module.check_mode:
                # A play in check mode has not made the cluster yet.
                result["changed"] = wanted
                module.exit_json(**result)
            module.fail_json(msg="This host is not in a MicroCeph cluster." if result["installed"] else "MicroCeph is not installed on this host.", **result)
        name = str(result["name"])
        result["services"] = local_services(client, name)
        enabled = service in result["services"]
        current = read_rgw(RGW_CONF) if is_rgw and enabled else {}
        differs = rgw_differs(params, current) if is_rgw and enabled and wanted else []
        if is_rgw:
            result["rgw"] = current
        before = describe(enabled, current if is_rgw else None)
        if enabled == wanted and not differs:
            module.exit_json(**result)
        if not wanted and service in ("mon", "mgr", "mds") and not params["force"]:
            reason = refusal(module, client, service, name)
            if reason:
                hint = (
                    f"A play that disables {service} on more than one host must run on one host at a time (serial or throttle 1): "
                    "this check cannot see a task that runs on another host at the same moment."
                )
                module.fail_json(msg=f"{reason} The module did not disable it. {hint} Set force to true to disable it without this check.", **result)
        # A change always makes a new RGW, and a new RGW has the options of the task or the defaults.
        planned: dict[str, t.Any] = {}
        if wanted and is_rgw:
            planned.update(rgw_ports(params))
            # MicroCeph reports a success for a port that another program has, and RGW then does not listen. So look first, while
            # RGW is as it was. The ports of the running RGW of this host get free when the module disables it.
            mine = (current.get("port"), current.get("ssl_port"))
            busy = [f"{number} ({option})" for option, number in planned.items() if number not in mine and port_in_use(number)]
            if busy:
                ports, them = ("ports", "them") if len(busy) > 1 else ("port", "it")
                module.fail_json(
                    msg=f"Another program of {name} listens on the {ports} {' and '.join(busy)}, so rgw cannot use {them}. "
                    f"rgw is not changed: it is {'enabled with its old options' if enabled else 'disabled'}.",
                    **result,
                )
            if params["ssl_certificate"] is not None:
                # The config names the file of the certificate, not its text. A new RGW with TLS names the same file.
                planned["ssl_certificate"] = current.get("ssl_certificate") or RGW_CERT
        result["changed"] = True
        result["diff"] = {"before": before, "after": describe(wanted, planned if is_rgw else None)}
        if module.check_mode:
            module.exit_json(**result)
        if enabled:
            client.delete(f"/1.0/services/{service}", timeout=params["timeout"])
        if wanted:
            # MicroCeph 20.2 reads the wait flag from the key "bool". Without it the daemon answers at once and a failure shows only in its log.
            try:
                client.put(f"/1.0/services/{service}", {"name": service, "wait": True, "bool": True, "payload": payload(params)}, timeout=params["timeout"])
            except MicroError as exc:
                result["services"] = local_services(client, name)
                if not enabled or service in result["services"]:
                    raise
                # The change was a disable and an enable, and only the disable worked.
                if is_rgw:
                    result["rgw"] = {}
                result["diff"]["after"] = describe(False, {} if is_rgw else None)
                left = f"The module disabled {service} on {name} to change its options, and the enable with the new options failed."
                module.fail_json(msg=f"{exc}. {left} {service} is now disabled on {name}.", **result)
        result["services"] = local_services(client, name)
        if (service in result["services"]) != wanted:
            module.fail_json(msg=f"microceph reported success, but the service {service} is {'not ' if wanted else 'still '}on {name}.", **result)
        if is_rgw:
            result["rgw"] = read_rgw(RGW_CONF) if wanted else {}
            result["diff"]["after"] = describe(wanted, result["rgw"])
        if is_rgw and wanted:
            end = time.monotonic() + RGW_LISTEN_WAIT
            silent = [f"{number} ({option})" for option, number in rgw_ports(params).items() if not port_accepts(number, max(0.0, end - time.monotonic()))]
            if silent:
                module.fail_json(
                    msg=f"rgw is enabled in MicroCeph on {name}, but after {RGW_LISTEN_WAIT} seconds it does not accept a connection on the "
                    f"port{'s' if len(silent) > 1 else ''} {' and '.join(silent)}. rgw does not work. See the log of the snap service microceph.rgw.",
                    **result,
                )
    except MicroError as exc:
        module.fail_json(msg=str(exc), **result)
    module.exit_json(**result)


if __name__ == "__main__":
    main()
