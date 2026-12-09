<!--
Copyright (c) 2026, Sean McAvoy
GNU General Public License v3.0+ (see LICENSES/GPL-3.0-or-later.txt or https://www.gnu.org/licenses/gpl-3.0.txt)
SPDX-License-Identifier: GPL-3.0-or-later
-->

# The networks of a MicroCloud, and the two layouts of the role

This guide explains which networks a MicroCloud uses, the two host layouts that the role supports, and what the role
changes on a host for each layout. Every statement comes from a test on a live MicroCloud (`docs/design/facts.md`) or
from the code of the role. The addresses below are examples.

## The four kinds of traffic

| Traffic | What it is | Where it runs with this role |
|---|---|---|
| Admin | The hosts talk to each other: MicroCloud, LXD, MicroCeph and MicroOVN form their clusters over it. You reach the hosts with SSH on it. | The admin address of each host, `microcloud_address`. |
| Uplink for instances | Instances reach the outside, and the outside reaches instances. | The uplink of each host: a second NIC, or a bridge on the only NIC. |
| Tunnels between hosts | Instances on different hosts talk to each other. OVN sends this traffic through Geneve tunnels from host to host. | The admin addresses, or `microcloud_ovn_underlay_ip` of each host when you set it. |
| Ceph | The hosts copy the data of the disks to each other, and LXD reads and writes the disks. | The admin subnet, or the subnets in `microcloud_ceph` (`internal_network`, `public_network`) when you set them. |

So with the defaults, three of the four share the admin network. Only the uplink is apart.

`microcloud_ovn` describes the uplink network: its gateway (`ipv4_gateway`, with the prefix length) and a range of
free addresses for the OVN routers (`ipv4_range`). The range must be addresses that no host and no DHCP server uses.

## What MicroCloud makes in LXD

After the role ran on hosts with an uplink and Ceph disks, LXD has:

- The network `UPLINK`, type `physical`. It holds the gateway (`ipv4.gateway`) and the range for the OVN routers
  (`ipv4.ovn.ranges`) from `microcloud_ovn`.
- The network `default`, type `ovn`, on top of `UPLINK`. MicroCloud picks a random subnet `10.x.y.1/24` for it and
  turns on NAT. Its MTU is 1442.
- The storage pool `remote`, on Ceph.
- The default profile with the NIC `eth0` on `default` and the root disk on `remote`.

A new instance from the default profile gets an address on `default`, and reaches the uplink gateway and the internet
through NAT. The test `tests/scenarios/check.yml` checks exactly that.

## Layout "two NICs"

Each host has one NIC on the admin network and a second NIC on the uplink network. The second NIC has no address.

```
         admin network 198.51.100.0/24
   ----+------------------+------------------+----
       | .11              | .12              | .13
   +---+-----+        +---+-----+        +---+-----+
   |  eth0   |        |  eth0   |        |  eth0   |
   |  host1  |        |  host2  |        |  host3  |
   |  eth1   |        |  eth1   |        |  eth1   |
   +---+-----+        +---+-----+        +---+-----+
       | no address       | no address       | no address
   ----+------------------+------------------+--------+----
         uplink network 192.0.2.0/24                  |
                                               gateway 192.0.2.1
```

The inventory:

```yaml
microcloud:
  hosts:
    host1: {ansible_host: 198.51.100.11}
    host2: {ansible_host: 198.51.100.12}
    host3: {ansible_host: 198.51.100.13}
  vars:
    ansible_user: root
    microcloud_uplink_interface: eth1
    microcloud_ovn:
      ipv4_gateway: 192.0.2.1/24
      ipv4_range: 192.0.2.100-192.0.2.199
    microcloud_ceph_disks:
      - {path: /dev/sdb, wipe: true}
```

What the role checks and changes on each host:

- It checks that `eth1` exists, is not the admin NIC, and has no IPv4 address. It stops when that is not so.
- It writes `/etc/netplan/90-microcloud.yaml` with one entry for `eth1`: no DHCP, no router advertisements, no
  link-local address, and `optional: true` so that the boot does not wait for it. Then it runs `netplan apply`.
- It changes nothing on `eth0`.
- It gives `eth1` to MicroCloud as the uplink interface of the host.

This layout passed the scenarios `two-nic` and `add-member` on 2026-11-28: three hosts form a cluster, a fourth host
joins, a second run changes nothing, and a container reaches the uplink gateway and the internet.

## Layout "one NIC"

Each host has one NIC. The admin network is also the uplink network. The role makes a bridge on the NIC, moves the
host address to the bridge, and gives the bridge to MicroCloud as the uplink.

```
         one network 192.0.2.0/24                gateway 192.0.2.1
   ----+------------------+------------------+--------+----
       |                  |                  |
   +---+-----+        +---+-----+        +---+-----+
   |  eth0   |        |  eth0   |        |  eth0   |
   |   |     |        |   |     |        |   |     |
   |  br0    |        |  br0    |        |  br0    |
   |  .11    |        |  .12    |        |  .13    |
   |  host1  |        |  host2  |        |  host3  |
   +---------+        +---------+        +---------+
```

The inventory:

```yaml
microcloud:
  hosts:
    host1: {ansible_host: 192.0.2.11}
    host2: {ansible_host: 192.0.2.12}
    host3: {ansible_host: 192.0.2.13}
  vars:
    ansible_user: root
    microcloud_uplink_bridge: br0
    microcloud_ovn:
      ipv4_gateway: 192.0.2.1/24
      ipv4_range: 192.0.2.200-192.0.2.249
    microcloud_ceph_disks:
      - {path: /dev/sdb, wipe: true}
```

`ipv4_gateway` is the gateway of the one network. `ipv4_range` is a part of that network that no host and no DHCP
server uses.

What the role changes on each host, when the bridge does not exist yet:

- It reads the addresses of the admin NIC (`microcloud_admin_interface`, by default the NIC of the default route).
- It writes `/etc/netplan/90-microcloud.yaml`:
  - The NIC gets no address and no DHCP.
  - The bridge `br0` has the NIC as its port and takes the MAC address of the NIC. Spanning tree is off.
  - When the NIC got its address from DHCP, the bridge uses DHCP. With the same MAC address the DHCP server sees the
    same client.
  - When the NIC had a static address, the bridge gets the same addresses, a default route through the old gateway,
    and the DNS servers of the host.
- It runs `netplan apply` in the background and waits until the host answers again, up to 180 seconds. The SSH
  connection breaks for a moment, because the address moves from the NIC to the bridge.
- It reads the facts again and stops when the bridge does not exist or the host lost its address.

When the bridge exists already, the role does not write the file again.

This layout passed the scenarios `one-nic` (three hosts) and `single` (one host) on 2026-11-28, on test VMs that get
their address from the DHCP server of the test network. The static address case has no test.

## When the host network is ready

Set `microcloud_manage_network: false` when you made the bridge or prepared the second NIC yourself. The role then
writes no netplan file. It still checks that a second NIC has no IPv4 address, and it still gives the name in
`microcloud_uplink_interface` or `microcloud_uplink_bridge` to MicroCloud.

## A MicroCloud without an uplink

When both `microcloud_uplink_interface` and `microcloud_uplink_bridge` are empty, the role gives MicroCloud no uplink
and does not need `microcloud_ovn`. The checks of the role for the networks `UPLINK` and `default` are then off.
This case has no test.

## Not in the role yet

- VLANs. The role does not make VLAN interfaces. You can make them yourself, set `microcloud_manage_network: false`,
  and give the VLAN interface as `microcloud_uplink_interface`. This has no test.
- A separate network for the tunnels or for Ceph is only passed through (`microcloud_ovn_underlay_ip`,
  `microcloud_ceph`). The role does not set up the interfaces for them, and this has no test.
