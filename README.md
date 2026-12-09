<!--
Copyright (c) 2026, Sean McAvoy
GNU General Public License v3.0+ (see LICENSES/GPL-3.0-or-later.txt or https://www.gnu.org/licenses/gpl-3.0.txt)
SPDX-License-Identifier: GPL-3.0-or-later
-->

# smcavoy.microcloud

An Ansible collection that brings up [MicroCloud](https://canonical.com/microcloud) on your hosts. MicroCloud is a
small private cloud from Canonical: LXD runs the instances, MicroCeph stores their disks on all hosts, and MicroOVN
gives the instances their networks.

You list the hosts in an inventory and run one role. The role installs the snaps, prepares the uplink network on each
host, forms the cluster, and checks that every host is online. When you add a host to the inventory later and run the
role again, the host joins the cluster.

Status: early development. The interfaces can change before version 1.0.0.

## What is in the collection

| Content | Purpose |
|---|---|
| Role `microcloud` | Install MicroCloud on a group of hosts, form the cluster, add hosts. See `roles/microcloud/README.md`. |
| Module `microcloud_info` | Read the state of MicroCloud on a host: the members, the services, and whether all of them are online. |
| Module `microcloud_preseed` | Run `microcloud preseed` on a host, so that it forms a MicroCloud with other hosts or joins one. |
| Module `microceph_info` | Read the state of MicroCeph on a host: the members, the disks (OSDs), the services, the pools and the disks that MicroCeph does not use. It does not return the health of Ceph. |
| Module `microceph_disk` | Add a disk of a host to MicroCeph as an OSD, or remove the OSD of that disk. |
| Module `microceph_service` | Enable or disable a MicroCeph service on a host, for example the object gateway `rgw`. |
| Module `microovn_info` | Read the state of MicroOVN on a host: the members, the services of each member, and the chassis of OVN. |

The role uses `microcloud_info` and `microcloud_preseed`. The role does not use the other four modules: they are for
your own plays, after the cluster formed.

## Requirements

On each host of the MicroCloud:

- Ubuntu 22.04 or newer, with `snapd`. The tests run on Ubuntu 26.04.
- SSH access as root, or as a user who can become root.
- A fixed address on the admin network. The address must not change after the cluster formed.
- The host name is the name of the host in MicroCloud. The names must be unique.
- For Ceph storage: at least one empty disk that MicroCloud can take.
- For instances that reach the outside: a second NIC without an address, or one NIC on which the role makes a bridge.
- Internet access to the snap store.

The role installs these snaps, from channels that you can change: MicroCloud track 3 (`3/stable`), LXD 6.10.1 or newer
(`6/stable`), MicroCeph (`tentacle/stable`) and MicroOVN (`26.03/stable`).

On the machine that runs Ansible:

- ansible-core 2.19 or newer.
- The collection `smcavoy.lxd` 0.2.0 or newer. The role uses its info modules for the last checks.

## Install

The collection `smcavoy.lxd` comes from Ansible Galaxy. This collection is not on Ansible Galaxy: you install it
from this repository.

```sh
ansible-galaxy collection install smcavoy.lxd
```

From a clone of this repository, build the tarball and install that file. Run the commands in the top directory of
the clone:

```sh
ansible-galaxy collection build
ansible-galaxy collection install smcavoy-microcloud-0.1.0.tar.gz
```

The build prints the path of the tarball. Its name has the version from `galaxy.yml`.

Or let `ansible-galaxy` get the repository with git:

```sh
ansible-galaxy collection install git+https://github.com/smcavoy/ansible-microcloud
```

## Quick start

Write an inventory for your layout, then run the playbook. `docs/network.md` explains the two layouts and what the
role changes on a host for each.

### Layout "two NICs"

Each host has one NIC on the admin network and a second NIC on the uplink network. The second NIC has no address.

```yaml
# inventory.yml
microcloud:
  hosts:
    host1: {ansible_host: 198.51.100.11}
    host2: {ansible_host: 198.51.100.12}
    host3: {ansible_host: 198.51.100.13}
  vars:
    ansible_user: root
    # The second NIC of each host.
    microcloud_uplink_interface: eth1
    # The uplink network: its gateway, and a range of free addresses for the OVN routers.
    microcloud_ovn:
      ipv4_gateway: 192.0.2.1/24
      ipv4_range: 192.0.2.100-192.0.2.199
    # The empty disk of each host for Ceph.
    microcloud_ceph_disks:
      - {path: /dev/sdb, wipe: true}
```

### Layout "one NIC"

Each host has one NIC. The role makes the bridge `br0` on it, moves the host address to the bridge, and uses the
bridge as the uplink. The uplink network is the admin network.

```yaml
# inventory.yml
microcloud:
  hosts:
    host1: {ansible_host: 192.0.2.11}
    host2: {ansible_host: 192.0.2.12}
    host3: {ansible_host: 192.0.2.13}
  vars:
    ansible_user: root
    # The bridge that the role makes on the NIC of each host.
    microcloud_uplink_bridge: br0
    # The gateway of the network, and a range of addresses that no host and no DHCP server uses.
    microcloud_ovn:
      ipv4_gateway: 192.0.2.1/24
      ipv4_range: 192.0.2.200-192.0.2.249
    microcloud_ceph_disks:
      - {path: /dev/sdb, wipe: true}
```

### The playbook

```yaml
# site.yml
- name: Bring up MicroCloud
  hosts: microcloud
  become: true
  gather_facts: false
  roles:
    - smcavoy.microcloud.microcloud
```

```sh
ansible-playbook -i inventory.yml site.yml
```

Three hosts with two NICs take about four minutes in the tests. A second run changes nothing.

Check the result at any time:

```yaml
- name: Check MicroCloud
  hosts: microcloud
  become: true
  gather_facts: false
  tasks:
    - name: Read MicroCloud
      smcavoy.microcloud.microcloud_info:
      register: mc
    - name: Stop when a member is not online
      ansible.builtin.assert:
        that: mc.healthy
        fail_msg: "{{ mc.problems }}"
```

## Variables

The most used variables are in the inventories above. `roles/microcloud/README.md` lists all of them with their
defaults.

| Variable | Purpose |
|---|---|
| `microcloud_uplink_interface` | Two NICs: the name of the second NIC. |
| `microcloud_uplink_bridge` | One NIC: the name of the bridge that the role makes. |
| `microcloud_ovn` | The uplink network: `ipv4_gateway`, `ipv4_range`, `dns_servers`. |
| `microcloud_ceph_disks` | The disks of a host for Ceph. |
| `microcloud_local_disk` | One disk of a host for local storage. |
| `microcloud_channels` | The snap channels. |
| `microcloud_manage_network` | Set `false` when you prepared the host network yourself. |
| `microcloud_address`, `microcloud_name` | The admin address and the name of a host, when the defaults from the facts do not fit. |

## Add a host

1. Install Ubuntu on the new host, with the same layout as the others.
2. Add the host to the group in the inventory.
3. Run the same playbook again, on all hosts. Do not use `--limit` for the new host alone: the role needs a member
   of the cluster to let the new host in.

The role sees that the new host is not a member. One member opens a join session, the new host joins it, and MicroCloud
adds the host to LXD, MicroCeph and MicroOVN. The role changes nothing on the other members.

## What the collection does not do

- VLAN setup is not in yet. The role does not make VLAN interfaces.
- It does not remove a member from the cluster.
- It does not upgrade a MicroCloud.
- It does not change the uplink network or the Ceph settings after the cluster formed.
- It does not manage instances, projects or other LXD objects. Use `smcavoy.lxd` for that.

## Tests and development

`AGENTS.md` explains the test bed, the scenario runner `tests/run.sh` and the fast checks `ci/run-fast.sh`.
`ci/README.md` explains what the checks need. `CONTRIBUTING.md` says how to report a defect and how to send a change.

## License

GPL-3.0-or-later. See `COPYING`.
