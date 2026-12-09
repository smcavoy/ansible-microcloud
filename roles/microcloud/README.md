<!--
Copyright (c) 2026, Sean McAvoy
GNU General Public License v3.0+ (see LICENSES/GPL-3.0-or-later.txt or https://www.gnu.org/licenses/gpl-3.0.txt)
SPDX-License-Identifier: GPL-3.0-or-later
-->

# Role smcavoy.microcloud.microcloud

The role installs MicroCloud on a group of hosts and forms one cluster from them. When the cluster exists, the role
adds the hosts of the group that are not members yet.

Run the role on all hosts of the group in one play:

```yaml
- name: Bring up MicroCloud
  hosts: microcloud
  become: true
  gather_facts: false
  roles:
    - smcavoy.microcloud.microcloud
```

The role gathers the facts that it needs. The collection `README.md` has a full inventory for each network layout,
and `docs/network.md` explains the networks.

## What the role does, in order

1. **Check the host** (tag `microcloud_preflight`). The host runs Ubuntu 22.04 or newer. `microcloud_name` is the host
   name. `microcloud_address` is an address of the host. The second NIC exists and has no IPv4 address. Each disk is a
   block device. Each host can ping the admin address of each other host. The role stops when one check fails.
2. **Set up the uplink** (tag `microcloud_network`). The role writes `/etc/netplan/90-microcloud.yaml` and applies it.
   `docs/network.md` shows what the file holds for each layout. Set `microcloud_manage_network: false` to skip this step.
3. **Install the snaps** (tag `microcloud_install`). The role installs `lxd`, `microceph`, `microovn` and `microcloud`
   from `microcloud_channels`, moves a snap that follows another channel, and holds the automatic refreshes. It stops
   when the hosts do not have the same snap versions.
4. **Form the cluster or add hosts** (tag `microcloud_form`). The role builds a MicroCloud preseed and runs
   `microcloud preseed` on the hosts at the same time, with the module `smcavoy.microcloud.microcloud_preseed`.
   - No host is a member: the first host of the group opens the session and the other hosts join it. The preseed lists
     all hosts.
   - Some hosts are members: the first member opens the session and the new hosts join it. The preseed lists only the
     new hosts.
   - All hosts are members: the role does nothing here.
5. **Check the result** (tag `microcloud_verify`). The role waits until every member is online in MicroCloud, LXD,
   MicroCeph and MicroOVN. Then it checks that LXD has all members, the Ceph pool `remote`, and the networks `UPLINK`
   and `default`.

A second run of the role on a finished cluster changes nothing.

## Variables

Set the variables in the inventory. Variables marked "host" can differ from host to host. The others must be the same
on all hosts of the group.

| Variable | Type | Default | Scope | Purpose |
|---|---|---|---|---|
| `microcloud_group` | string | `microcloud` | all | The inventory group with all hosts of the MicroCloud. |
| `microcloud_channels` | dictionary | see below | all | The snap channel of each of the four snaps. |
| `microcloud_snap_hold` | boolean | `true` | all | Hold the automatic refreshes of the four snaps. |
| `microcloud_name` | string | the host name | host | The name of the host in MicroCloud. It must be the host name. |
| `microcloud_address` | string | the IPv4 address of the default route | host | The admin address of the host. It must not change later. |
| `microcloud_admin_interface` | string | the NIC of the default route | host | The NIC that holds the admin address. |
| `microcloud_uplink_interface` | string | `""` | host | Two NICs: the name of the second NIC. It must have no IPv4 address. |
| `microcloud_uplink_bridge` | string | `""` | host | One NIC: the name of a bridge, for example `br0`. The role makes it on the admin NIC. |
| `microcloud_manage_network` | boolean | `true` | host | Let the role write and apply the netplan file of the uplink. |
| `microcloud_ovn` | dictionary | `{}` | all | The uplink network: `ipv4_gateway`, `ipv4_range`, `dns_servers`. |
| `microcloud_ovn_underlay_ip` | string | not set | host | An address of the host for the tunnels between the hosts. Not set: the admin address. |
| `microcloud_ceph_disks` | list | `[]` | host | The disks of the host for Ceph, each with `path` and `wipe`. |
| `microcloud_local_disk` | dictionary | `{}` | host | One disk of the host for local storage, with `path` and `wipe`. |
| `microcloud_ceph` | dictionary | `{}` | all | Ceph settings: `cephfs`, `internal_network`, `public_network`. |
| `microcloud_session_passphrase` | string | `""` | all | The passphrase of the join session. Empty: a random one for each run. |
| `microcloud_join_timeout` | integer | `300` | all | Seconds that the first host waits for the others, and the others for the first. |
| `microcloud_form_timeout` | integer | `2400` | all | Seconds for the whole forming of the cluster. |

The default of `microcloud_channels`:

```yaml
microcloud_channels:
  lxd: 6/stable
  microceph: tentacle/stable
  microovn: 26.03/stable
  microcloud: 3/stable
```

Notes:

- Set only one of `microcloud_uplink_interface` and `microcloud_uplink_bridge`. With none of them the MicroCloud gets
  no uplink for instances, and `microcloud_ovn` is not needed.
- With an uplink, `microcloud_ovn` needs `ipv4_gateway` and `ipv4_range`, or `ipv6_gateway`.
- The role passes `microcloud_ovn` and `microcloud_ceph` to MicroCloud only when it forms the cluster. A change of them
  later has no effect.
- `meta/argument_specs.yml` holds the variables with their types. Ansible checks them at the start of the role.
  `microcloud_name`, `microcloud_address` and `microcloud_admin_interface` are not checked there: their defaults come
  from the facts, and the role gathers the facts after that check.

## What the role does not do

- It does not set up VLANs.
- It does not remove a member.
- It does not upgrade a cluster that runs. It moves a snap to the channel of `microcloud_channels`, but it does not
  follow the upgrade order that a running cluster needs.
- It does not change `microcloud_ovn` or `microcloud_ceph` after the cluster formed.
