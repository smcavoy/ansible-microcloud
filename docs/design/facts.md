# Facts found on a live MicroCloud (2026-11-28)

Checked on three Ubuntu 26.04 VMs with the snaps lxd 6.10.2 (6/stable), microceph 20.2.1 (tentacle/stable),
microovn 26.03.0 (26.03/stable), microcloud 3.4.1 (3/stable). Each line is something a test saw, not something from the docs.

## Bring-up
- The four snaps install on a plain VM in about 80 s. `snap install X --channel=C --cohort=+`, then `snap refresh --hold`.
- `microcloud preseed` reads YAML or JSON from stdin. It has no flags.
- A joining host fails at once with `Failed to send our intent to join "<ip>": No active session` when the initiator
  has not opened its session yet. The initiator waits for the joiners (`lookup_timeout`, default 60 s) and then fails with
  `System "<name>" hasn't reached out`. A failed run leaves nothing behind; a later run works.
- With the initiator first and the joiners 12 s later, three hosts form in about 90 s.
- `microcloud preseed` on a member that is already in the cluster prints `Error: MicroCloud is already initialized`.
- With `initiator_address` and an `address` for each system, no multicast lookup is needed.
- The second NIC of a cloud image VM is up with only an IPv6 link-local address and no netplan entry. MicroCloud accepts it
  as `ovn_uplink_interface`.
- Result in LXD: network `UPLINK` (physical; `ipv4.gateway`, `ipv4.ovn.ranges`), network `default` (ovn, `bridge.mtu` 1442,
  `ipv4.nat` true, `network: UPLINK`, a random 10.x.y.1/24), pool `remote` (ceph), default profile with `eth0` on `default`
  and `root` on `remote`. A container on `default` reaches the uplink gateway and the internet.
- Ceph `cluster_network` and `public_network` are the admin subnet when the preseed sets nothing.
- The Geneve tunnel addresses are the admin addresses: `microovn.ovn-sbctl --columns=ip,type find Encap type=geneve`.

## Local APIs (HTTP over a unix socket, root only)
Sockets: `/var/snap/<microcloud|microceph|microovn>/common/state/control.socket`. An answer is
`{"type": "sync"|"error", "error_code": N, "error": "...", "metadata": ...}`.

All three daemons:
- `GET /core/1.0` -> `{"name", "address", "version", "ready", "extensions"}`. `ready` is false before the host is in a cluster.
- `GET /core/1.0/cluster` -> list of `{"name", "address" (ip:port), "role", "status" (ONLINE), "certificate", ...}`.
  Before init: error 503 `Database is not yet initialized`.

MicroCloud (port 9443):
- `GET /1.0/status` -> one entry for each member: `{"name", "address", "clusters": {"LXD": [...], "MicroCeph": [...],
  "MicroOVN": [...], "MicroCloud": [...]}, "osds", "ceph_services", "ovn_services"}`. LXD statuses are `ONLINE` too.

MicroCeph (port 7443):
- `GET /1.0/disks` -> `[{"osd": 3, "path": "/dev/disk/by-id/...", "location": "<member>"}]`
- `GET /1.0/services` -> `[{"service": "mon"|"mgr"|"mds"|..., "location": "<member>", "group_id": "", "info": ""}]`
- `GET /1.0/pools` -> `[{"pool": "lxd_remote", "pool_id": 1, "size": 3, "min_size": 2, "crush_rule": "..."}]`
- `GET /1.0/configs` with the JSON body `{}` -> `[{"key": "cluster_network", "value": "10.253.10.11/24", ...}]`
- `GET /1.0/resources` -> `{"disks": [{"id": "sda", "device_path", "size", "mounted", "serial", ...}]}`
- `microceph disk list --json` gives `{"ConfiguredDisks": [...], "AvailableDisks": [{"Model", "Size": "4.00GiB", "Type", "Path"}]}`.
  The CLI makes the available list itself from `/1.0/resources`: disks with no partition, not mounted, not an OSD of this host.

MicroCeph, the write side (tried on the three-member bed, 2026-11-28):
- Every write runs on the member whose socket gets it. `?target=<member>` on the URL sends it to another member
  (`Forwarding request to specified target` in the log). The CLI does that for `--target` and for `disk remove`.
- An error can come with the HTTP status 200: read `type` and `error_code` of the body, not the status.
- Services. `PUT /1.0/services/<x>` with `{"name": "rgw", "bool": true, "payload": "<JSON as a string>"}`.
  - The daemon takes the service from `name` in the body, not from the URL: `PUT /1.0/services/mds` with `name: rgw` enabled RGW.
  - The wait flag is the key `bool`, not `wait` (a wrong struct tag in MicroCeph 20.2.1). Without `bool: true` the daemon answers
    200 in under 1 ms, does the work in the background, and there it fails with `failed to render ceph config before rgw
    enablement: ... Logger does not exist on context`. Nothing is enabled and only the log shows it. With `bool: true` the
    call takes 11 s and the service is up when it returns.
  - RGW payload: `{"Port": 8080, "SSLPort": 8443, "SSLCertificate": "<base64 of the PEM>", "SSLPrivateKey": "<base64>"}`.
    The lower-case keys `ssl_certificate` and `ssl_private_key` are ignored. `SSLPort` without a certificate is ignored.
    The other services take the payload `""`.
  - The only place that shows the RGW options is `/var/snap/microceph/current/conf/radosgw.conf`:
    `rgw frontends = beast port=8080 ssl_port=8444 ssl_certificate=/var/snap/microceph/common/server.crt ssl_private_key=/var/snap/microceph/common/server.key`.
    The file is gone when RGW is disabled.
  - A second enable is an error (code 500, HTTP 200): `host failed hospitality check for rgw enablement: rgw service already
    active on host`. The CLI prints the same and exits 1. So a port cannot change without disable and enable.
  - `PUT` without a body: 500 `EOF`. With `{}`: 500 ` enablement is not supported`.
  - `DELETE /1.0/services/rgw` needs no body, takes 15 to 30 s, answers `{}`. A second one: 404
    `failed to remove service from db "rgw": Service not found` (CLI: the same text, exit 1).
  - `DELETE /1.0/services/mds`, `/mgr` and `/mon` work too (0.7 s, 0.7 s, 14 s), with no safety question: one of three mons
    went away and Ceph ran on with two. `PUT` brought each back in 11 to 12 s. The CLI has `disable` only for rgw, nfs and
    cephfs-mirror, so only the API can do this.
  - RGW makes four pools (`.rgw.root`, `default.rgw.log`, `default.rgw.control`, `default.rgw.meta`). They stay after a disable.
- Disks. `POST /1.0/disks` with `{"path": ["/dev/sdc"], "wipe": false, "encrypt": false}` (`path` also takes one string).
  - The answer is always a success with `{"validation_error": "", "report": [{"path", "report": "Success"|"Failure", "error"}]}`.
    A failure is only in the report. Seen: `failed to set stable disk path: invalid disk path: /dev/nope`,
    `failed to record disk: This "disks" entry already exists` (a second add; the CLI then exits 1),
    `data device /dev/disk/by-id/... is not pristine (contains data) - use --wipe to override` (a disk that was an OSD before).
  - It must go to the member that has the disk: another member looks for the path on itself. An add took 4 s.
  - The daemon stores the stable path (`/dev/disk/by-id/scsi-..._lxd_extra` for `/dev/sdc`). The VMs of one bed all have the
    same stable path for their Ceph disk, so only path and `location` together name an OSD.
- `DELETE /1.0/disks/<osd>` with `{"osd": N, "bypass_safety": false, "confirm_downgrade": false, "prohibit_crush_scaledown": false,
  "timeout": 300}`. Without a body: 400 `EOF`. An unknown OSD: 404 `osd.99 not found`.
  - The daemon takes the OSD from the URL and ignores `osd` in the body. A test with `/1.0/disks/3` and `osd: 4` in the body
    started to remove OSD 3.
  - On the member that has the OSD, with the data moved away already: 9 s, answer `{}`. The daemon stops the OSD, purges it
    and wipes the start of the disk.
  - On another member, without `?target`, it does half the work: it marks the OSD out with the CRUSH weight 0, cannot stop
    the OSD process (it is not on that host), and fails after 123 s with 500 `failed to purge osd.4: ... Error EBUSY: osd.4 is
    not `down`.` The OSD stays up, out, weight 0. `microceph disk remove` reads the location first and sets the target.
  - When the data has no other place (here: the other OSD of the host was out), the daemon stops the OSD, renames
    `/var/snap/microceph/common/data/osd/ceph-N/ready` to `ready.removing`, and asks Ceph again and again whether the OSD is
    safe to destroy, with waits that double (..., 6 min 49 s, 13 min 39 s). It still did that 14 min after the start, with
    `timeout: 600` in the body, and it wrote no log line when the client closed the connection after 900 s. A restart of
    `microceph.daemon` ended it. Whether the daemon goes on after the client leaves was not seen.
  - To bring such an OSD back: `snap restart microceph.daemon`, rename `ready.removing` to `ready`, send SIGHUP to the pid in
    `/var/snap/microceph/current/run/ceph-osd.pid` (the OSD service starts what is missing), `ceph osd in N`,
    `ceph osd crush reweight osd.N <weight>`. The cluster was HEALTH_OK again 70 s later.
  - `encrypt: true` with `wipe: true` works on the bed (the snap has the `dm-crypt` connection): `lsblk` shows `luksosd-8` on the
    disk, the stored path is still the stable path of the raw disk, and the removal works as for a plain OSD. During that add
    `snap.microceph.osd.service` failed and restarted once, so the other OSD of the host restarted too (and got the device
    class `hdd`, which the OSDs of a new bed do not have).
  - After the removal of that encrypted OSD the mapping `/dev/mapper/luksosd-8` stayed open. The next add of the same disk
    failed in the report: `failed to prepare data device: failed to wipe device ...: ceph-bluestore-tool zap-device ...: (16)
    Device or resource busy`. `dmsetup remove luksosd-8` (or `cryptsetup close`) frees the disk. The module does not do that.
  - MicroCeph counts the OSD numbers up (4, 5, ... 8); it does not use the number of a removed OSD again.
  - `bypass_safety` and `confirm_downgrade`: tried on 2026-12-06, see "Removal of an OSD with force and with the confirm option".
- Choice for the modules: the socket API, not the CLI. The CLI is a thin client of the same calls and adds only the target
  lookup; it cannot disable mon, mgr or mds, it prints a table for `disk add`, and its exit code 1 for "already there" needs the
  same read-first logic. The modules read the state first, send `bool` and `wait`, read the report of an add, and remove only
  an OSD whose `location` is the host of the socket.

MicroOVN (port 6443):
- `GET /1.0/services` -> `[{"service": "central"|"chassis"|"switch", "location": "<member>"}]`
- `microovn status` prints members, services and the state of the two OVN databases.
- The daemon has no call for the chassis. `microovn.ovn-sbctl --format=json --columns=chassis_name,type,ip list Encap` prints
  `{"data": [["mc1-n1", "geneve", "10.253.10.11"], ...], "headings": ["chassis_name", "type", "ip"]}`, and
  `--columns=name,hostname list Chassis` prints the names (`mc1-n1`, `mc1-n1.lxd`). It works on every member.

## Removal of an OSD with force and with the confirm option (2026-12-06)
Bed `mcv`: three members with one OSD of 8 GiB each, 1.1 GiB of data, pools of size 3, failure domain host (CRUSH rule
`microceph_auto_host`). Snaps: lxd 6.10.3, microceph 20.2.1 (revision 1904), microovn 26.03.0, microcloud 3.4.1. Each step is a
task of `microceph_disk` with `state: absent`; `force` is `bypass_safety` and `confirm_failure_domain_downgrade` is
`confirm_downgrade` in the request.

Three hosts with one OSD each, removal of the OSD of the first member:

| force | confirm | Result | Seconds |
|---|---|---|---|
| false | false | Refused: `removing osd.3 would require a downgrade of the automatic crush rule from 'host' to 'osd' level. ... Please confirm by setting the '--confirm-failure-domain-downgrade' flag to true.` | 6 |
| false | true | Refused: `cannot remove osd.3 we need at least 3 OSDs, have 3` | 8 |
| true | false | Refused, with the text of the first line. `bypass_safety` does not answer the question for the downgrade. | 6 |
| true | true | Removed. | 16 |

- After each refusal the OSD was up and in, with its CRUSH weight, and Ceph was `HEALTH_OK`. The daemon had not touched it.
- After the removal with both options: the disk list of MicroCeph had two OSDs, the disk was in the list of free disks, the pools
  had the rule `microceph_auto_osd`, and Ceph was `HEALTH_WARN` with `Degraded data redundancy: 318/954 objects degraded
  (33.333%), 33 pgs degraded` and `OSD count 2 < osd_pool_default_size 3`. All placement groups were active (`undersized+degraded`).
  The daemon did not ask Ceph whether the OSD was safe to destroy: the log has `Purging osd.3` at once.
- The way back: `state: present` with `wipe: true` on the same disk made OSD 4 in 11 s. The daemon wrote `We have 3 nodes,
  switching failure domain to host`, the pools had `microceph_auto_host` again, and Ceph was `HEALTH_OK` 20 s later.

Four OSDs (the second member got a spare disk of 4 GiB as a second OSD), removal of the only OSD of the first member, so that two
hosts with three OSDs stay:

- Without the confirm option: the refusal that asks for the downgrade, in 7 s. The OSD was not changed.
- With the confirm option and without force: removed in 34 s. The daemon stopped the OSD, asked Ceph eight times in 16 s whether it
  was safe to destroy, then purged it. The pools had `microceph_auto_osd` and Ceph was `HEALTH_OK` with three OSDs on two hosts.
- With the disk as an OSD again, the daemon changed the failure domain back to host by itself.

An OSD whose disk is gone (the spare disk was taken from the VM while it was an OSD; Ceph marked the OSD down after some seconds
and was `HEALTH_WARN` with 15 % of the objects degraded):

- The kernel name `/dev/sdc` and the link `/dev/disk/by-id/..._lxd_extra` are both gone from the host. MicroCeph still lists the OSD
  with the stored path.
- `path: /dev/sdc`, without force and with force: the module reported no change and sent no request. The OSD stayed in MicroCeph.
  The module compares the devices that the paths point to, and a path that is gone points to nothing.
- `path:` as MicroCeph stores it, without force: removed in 20 s. The daemon wrote `osd.5 process is already stopped`, waited 9 s
  until Ceph said safe to destroy, purged the OSD, and wrote the error `Failed to clear primary storage for osd.5: lstat ...: no such
  file or directory` into its log. The answer was a success. Ceph was `HEALTH_OK`, because the data had three other OSDs.
- The same with force, on a new OSD of the same disk: removed in 11 s, with no wait for safe to destroy.
- So a dead disk needs the stored path, and it needs force only when the data has no other place.

Left out of `tests/scenarios/modules.yml`: the cases with a disk that is gone, because the test must take the disk from the VM
from outside the MicroCloud. The other cases are in it; they end with three OSDs, the rule `microceph_auto_host` and `HEALTH_OK`.

## Other facts of 2026-12-06 (bed `mcv`)
- `GET /1.0/status` of MicroCloud: each entry holds the view of that member, and the views differ. With `snap stop
  microovn.daemon` on one member, the entry of that member had no key `MicroOVN` in `clusters` and an empty `ovn_services`; the
  entries of the other two members had that member as `UNREACHABLE` in `MicroOVN`. The answer was the same from every socket,
  with HTTP status 200, in 0.2 s. `microcloud_info` read only the first entry before 2026-12-06 and said `healthy: true` on
  every member in that state, when the stopped member was the first by name. It reads every entry now.
- RGW on a port that is in use: `microceph_service` with `port: 22` (sshd has it) on a running RGW. The daemon disabled RGW,
  enabled it with the new port and answered success after 32 s. `radosgw.conf` had `port=22`, the service list had `rgw`, and
  the snap service was active, but nothing of RGW listened: its log had `failed to bind address 0.0.0.0:22: Address already in
  use` and `ERROR: failed initializing frontend`. So a success of the daemon does not mean that RGW answers. No request of
  that day made an enable fail after a disable; the message of the module for that case has only a unit test.
- The spare disk of `tests/bed/extra.yml` shows up in a running VM some seconds after the attach, and goes away some seconds
  after `lxc config device remove`. No reboot is needed.
- `tests/scenarios/modules.yml` with the removal cases took 4 min 12 s on the bed.

## Checks before a change (2026-12-06, bed `mcp`)
Three members, snaps as above. Each case is a task of the module on the bed.

A disk that is gone (`microceph_disk`, `state: absent`). The spare disk of the first member was OSD 7 and was taken from the VM:

- `path: /dev/sdc` (the kernel name, gone), with and without `force`, also in check mode: the task failed and named `OSD 7 at
  /dev/disk/by-id/scsi-0QEMU_QEMU_HARDDISK_lxd_extra`. No request went to the daemon. Before this day the task reported no change.
- `path: /dev/nothing`, a path that never was a disk: the same failure. The module cannot know which of the two the user means.
- `path: /dev/sdb` in check mode, a disk that is there: found as before.
- `path:` as listed in the message: removed in 15 s.
- The same task again, and `path: /dev/sdc` again: no change, because no OSD of the member has a stored path that is gone. Ceph was
  `HEALTH_OK` with three OSDs.

The disable of a mon, mgr or mds (`microceph_service`, `state: disabled`; the daemon call is `DELETE /1.0/services/<name>`):

- The service list of MicroCeph does not show whether a mon runs. With `snap stop microceph.mon` on one member, `GET /1.0/services`
  still had three mons; `microceph.ceph quorum_status --format json` had three names in `monmap.mons` and two in `quorum_names`,
  in 0.6 s. So the check of the module for a mon reads the quorum of Ceph. For mgr and mds it counts the service list.
- The daemon stops the mon of the host first and then runs `ceph mon rm <host>`. Three mons to two: 16 s, `HEALTH_OK`.
- Two mons to one does not work. The daemon stopped the mon, one mon of a map of two was left, Ceph had no quorum, and `ceph mon
  rm` did not end; it was ended by hand after 8 minutes. The daemon then answered `failed to remove monitor "mcp-n2": Failed to
  run: ceph mon rm mcp-n2: signal: terminated`. The service list still had the mon, and its snap service was disabled and
  inactive. So the rule of the module is: the other mons in the quorum must be a majority of the monitor map as it is now. It
  disables one mon of three and refuses one of two.
- The check cannot stop tasks that run at the same moment. `ansible all -f 3` with the disable of the mon on all three members:
  each task read three mons in the quorum and passed the check, each daemon stopped its mon, and three `ceph mon rm` waited for
  a quorum that no mon could make. Each task failed after its `timeout` (here 120 s) with `microceph does not answer ...:
  DELETE /1.0/services/mon: timed out`. Ceph did not answer and the `ceph mon rm` commands kept running.
- The way back from both states: end the `ceph mon rm` that waits, and run `snap start --enable microceph.mon` on each member
  whose mon was stopped. The mons were in the map still, so the quorum of three was back and Ceph was `HEALTH_OK` 20 s later.
- With one host after the other: the mds of the first two members was disabled, the third was refused as the last mds, and
  `force: true` disabled it. Three tasks at the same time enabled the three mds again; `3 up:standby` and `HEALTH_OK`.
- The enable of a mon on a member that had lost it took 13 s.

The ports of RGW (`microceph_service`, `name: rgw`):

- How to know that a port is free: a bind to `0.0.0.0` and to `::` (with `IPV6_V6ONLY`), both with `SO_REUSEADDR`, and no listen.
  On a member: port 22 gave `EADDRINUSE` for both; a listener on `127.0.0.1:8090` only gave `EADDRINUSE` for `0.0.0.0`; a listener
  on `::1` only gave it for `::`; a port with one closed connection in the time-wait state was free with `SO_REUSEADDR` and in
  use without it. A connect is not enough for this question: it does not find a listener on another address.
- RGW with `port=8080` listens on `0.0.0.0:8080` and on `[::]:8080`.
- `port: 22` with RGW disabled, also in check mode: the task failed before any request, and RGW stayed disabled.
- `port: 22` with RGW on 8080: the task failed before the disable, and RGW still answered on 8080 with status 200.
- `port: 8085` with a listener on `127.0.0.1:8085` only: the same failure. `port: 8086` then worked.
- LXD has port 8443 on each member of a MicroCloud (`*:8443`), so `ssl_port: 8443` fails. MicroCloud has 9443, MicroCeph 7443
  and MicroOVN 6443.
- An enable of RGW took 12 s with the wait for the port. The ports were open when the daemon had answered.
- A certificate with a key that does not match: the daemon answered success and RGW listened on both ports. The check after the
  enable passes then; it knows only that the ports are open. No case of that day made an RGW that MicroCeph enabled and that
  did not listen, because the check before the change stops the only known cause. The failure after the enable has only a unit test.

## Test bed
- One LXD project on a test server. Budget: 40 CPU, 48 GiB, 16 instances, 250 GiB.
- The project may create bridges. They are bridges of the whole host: the bed uses the name prefix `<run>-` and deletes only that.
- A `lxc` 5.0 client cannot create instances on LXD 6. The bed uses the smcavoy.lxd modules. `lxc exec` and
  `lxc file push` work.
- NIC names in the member VMs: `enp5s0` (admin), `enp6s0` (second NIC). The Ceph disk is `/dev/sdb`.
- Bed up: 97 s. Role on three plain two-NIC VMs: 3 min 19 s. Second run: no change.

## One NIC (2026-11-28, beds `mca` with three hosts and `mcb` with one host)
The role makes the bridge `br0` on the only NIC, moves the host address to it and gives `br0` as `ovn_uplink_interface`.
- MicroCloud 3.4.1 accepts a Linux bridge that holds the host address as `ovn_uplink_interface`. No OVS bridge and no VLAN
  interface were needed, so they were not tried.
- LXD connects the bridge to OVN with a veth pair: `lxdovn1a` is a port of `br0`, next to the NIC.
- The OVN router takes an address of the host subnet (`volatile.network.ipv4.address: 10.253.20.200`, the first of the range).
  The hosts and the controller can ping it. Keep the range out of the DHCP range and away from the host addresses.
- A container on `default` got an address, and pinged the gateway of the host subnet and 1.1.1.1.
- Three hosts: role 3 min 27 s, second run changed=0 (17 s), `microcloud status` HEALTHY.
- One host: role 2 min 28 s, second run changed=0. The preseed has one system and no joiner; the module ran `microcloud preseed`
  one time. `microcloud status` says WARNING, not HEALTHY, with "3 systems are required for effective fault tolerance" and
  "MicroCeph OSD replication recommends at least 3 disks across 3 systems". The member is ONLINE.
- One host with one disk: MicroCloud makes the pools `lxd_remote` and `.mgr` with size 1. Ceph says HEALTH_WARN
  "2 pool(s) have no replicas configured" and all placement groups are active+clean. The LXD pool `remote` works.
- `netplan apply` with DHCP: the NIC gives the lease up ("DHCP lease lost") and the bridge gets the same address in the same second,
  because the netplan file gives the bridge the MAC of the NIC. The SSH connection of Ansible came back each time.
- With DHCP, `50-cloud-init.yaml` stays and still says `dhcp4: true` for the NIC. The `dhcp4: false` of `90-microcloud.yaml` wins.
- With a fixed address in another netplan file, a later file cannot take it off the NIC: netplan joins the lists. The NIC kept the
  address and netplan printed `Conflicting default route declarations for IPv4 ... first declared in br0 but also in enp5s0`
  (seen with `netplan generate --root-dir`, not on a live host).
- `netplan set ethernets.<nic>.addresses=null` (also `routes`, `nameservers`) takes the key out of the file that holds it, and
  deletes a file that becomes empty. It also writes the other netplan files again in its own layout, so the role runs it before
  it writes `90-microcloud.yaml`. The role copies `addresses`, `routes` and `nameservers` to the bridge.
- Fixed address on one host: the address, two routes and the DNS server moved to `br0`, the host resolved names, the container test
  passed, second run changed=0.
- `netplan get ethernets.<name>` prints `null` when netplan has no such entry.
- A reboot of a member (`reboot` in the VM) keeps the network: `br0` has the address again. Three hosts: the member answered after
  40 s and `microcloud status` was HEALTHY 70 s after the reboot; the container on that member ran again and reached 1.1.1.1.
  One host: the same, with DHCP and with a fixed address. cloud-init did not write `50-cloud-init.yaml` again on the reboot.
- After the change, the fact `default_ipv4.interface` is `br0`, so the default of `microcloud_admin_interface` is `br0` on a later run.
  The role does not write the netplan file again when the bridge exists.
- Not tried: a NIC that netplan names with `match:`/`set-name:`, IPv6 addresses from DHCP or RA on the NIC, bonds and VLANs,
  a fixed address on three hosts, instances that use `br0` directly.
## Scenario runs (2026-11-28, tests/run.sh, role of commit afae153)
- `two-nic`, `one-nic`, `single` and `add-member` passed. Same snap versions as above.
- Times: bed up 144 s (1 member) to 219 s (4 members). Role on 3 hosts: 215 s (two NICs), 213 s (one NIC). Role on 1 host: 131 s.
  Role again without a change: 14 to 25 s. The container check: 51 to 81 s, most of it the download of the Ubuntu 24.04 image.
- Adding a host works as `form.yml` does it. The preseed has `initiator_address` of a member, and `systems` lists only the new host
  with its `address`, `ovn_uplink_interface` and `storage.ceph`; it has no `ovn` and no `ceph` part. `microcloud preseed` runs on that
  member and on the new host at the same time. The fourth host joined in 152 s (the whole role run). The role reported a change only
  on the new host (6) and on the member that opened the session (2).
- After the join, a container placed on the new host (`target`) got an address on `default` and reached the uplink gateway and 1.1.1.1.
- One member with one Ceph disk: MicroCloud reports healthy, the pool `remote` exists, and a container starts on it.
- LXD has the image registry `ubuntu` (cloud-images.ubuntu.com/releases) built in. `lxd_instance` with `source.image: "24.04"` and
  `source.image_registry: ubuntu` starts a container from it.
- A role with `meta/argument_specs.yml` templates every variable of the specification before its first task. A default that reads
  `ansible_facts` then fails in a play with `gather_facts: false`: `object of type 'dict' has no attribute 'hostname'`.
- `lxdtest lease take` for a lease that exists fails with `the lease is held already`.
- The bed gives each VM its address as a fixed DHCP lease of the LXD bridge (`ipv4.address` on the NIC device). So the one-NIC runs
  should have used the DHCP branch of the netplan template only. Not looked at on a VM. The static branch has no test.
