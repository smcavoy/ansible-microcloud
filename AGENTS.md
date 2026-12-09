<!--
Copyright (c) 2026, Sean McAvoy
GNU General Public License v3.0+ (see LICENSES/GPL-3.0-or-later.txt or https://www.gnu.org/licenses/gpl-3.0.txt)
SPDX-License-Identifier: GPL-3.0-or-later
-->

# AGENTS.md: smcavoy.microcloud

A guide for people and coding agents who work in this repository. The Ansible collection `smcavoy.microcloud` brings
up Canonical MicroCloud (LXD, MicroCeph, MicroOVN) on hosts. Its sibling `smcavoy.lxd` manages LXD objects; this
collection uses its modules in the role checks and in the test bed.

## Layout

- `roles/microcloud/`: the role. `tasks/main.yml` runs `preflight.yml`, `network.yml`, `install.yml`, `form.yml` and
  `verify.yml`. `defaults/main.yml` holds every variable; `meta/argument_specs.yml` and `README.md` must list the same
  variables (`ci/check-role-docs.py` checks that).
- `plugins/modules/`: six modules. `microcloud_info` and `microcloud_preseed` read MicroCloud and form it; the role
  uses these two. `microceph_info`, `microceph_disk` and `microceph_service` read MicroCeph, add or remove an OSD, and
  enable or disable a service. `microovn_info` reads MicroOVN. `plugins/module_utils/_micro.py`: the JSON client for
  the control sockets of the three daemons.
- `tests/unit/`: the unit tests. `plugins/fake_micro.py` holds fake daemons on real unix sockets.
- `tests/bed/`: the test bed. `up.yml` and `down.yml` make and delete it, `controller.yml` prepares its controller,
  `exec.yml` runs a command in the controller, `env.sh` sets the access to the LXD server. `extra.yml` gives one
  member a spare disk of 4 GiB (`/dev/disk/by-id/scsi-0QEMU_QEMU_HARDDISK_lxd_extra`) for the test of `microceph_disk`.
- `tests/scenarios/`: the playbooks that run in the controller. `site.yml` runs the role, `check.yml` checks the
  result. `modules.yml` checks the four modules that the role does not use, on a MicroCloud of three members.
  `vars/` holds the inventory variables of the two layouts.
- `tests/run.sh`: the scenario runner. `tests/output/<run>/`: its logs (not in git).
- `ci/`: `run-fast.sh` (the fast checks) and `README.md` (what the checks need).
- `docs/design/facts.md`: what tests saw on a live MicroCloud. `docs/network.md`: the network guide for users.

## The fast checks

`ci/run-fast.sh` needs no LXD server. It runs yamllint, shellcheck, ruff, ansible-lint, the license check, the
changelog check, the role documentation check, `ansible-test sanity`, `ansible-test units` and a build of the
collection. Run it before each commit. `ci/README.md` has the details.

`ansible-test` needs the tree at `.../ansible_collections/smcavoy/microcloud`. The script copies the tree when it is
somewhere else.

## The test bed

A bed is a set of objects in one LXD project, all with the name prefix `<run>-`:

- `<run>-adm`: the admin network, a bridge with NAT, `10.253.<oct>.0/24`. DHCP gives out `.50` to `.99`.
- `<run>-vm`: the network of the second NIC, `10.253.<oct+1>.0/24`, without DHCP. Only in a bed with two NICs.
- `<run>-n1` to `<run>-n<members>`: the member VMs, Ubuntu 26.04, 2 CPU, 6 GiB, with the fixed addresses `.11`, `.12`
  and so on. Each has a second disk `<run>-n<i>-ceph` of 8 GiB for Ceph, `/dev/sdb` in the VM.
- `<run>-ctl`: the controller, a container at `.5` with Ansible. It makes the SSH key of the bed and keeps it.

NIC names in the members: `enp5s0` (admin) and `enp6s0` (second NIC).

Only the controller reaches the members with SSH. So every playbook that touches a member runs in the controller.
The machine that runs the tests talks only to the LXD API: it makes the bed, copies the collections into the
controller, and runs commands there. It uses the `smcavoy.lxd` modules for all of that and needs no `lxc` client.

## The scenario runner

```
tests/run.sh <scenario> [--run NAME] [--oct N] [--keep]
tests/run.sh down [--run NAME]
```

| Scenario | Bed | Steps |
|---|---|---|
| `two-nic` | 3 members, 2 NICs | Role. Role again: no host reports a change. Check. Spare disk. Module checks. |
| `one-nic` | 3 members, 1 NIC | The same, with `microcloud_uplink_bridge: br0`. |
| `single` | 1 member, 1 NIC | The same. |
| `add-member` | 4 members, 2 NICs | Role on the first 3 hosts. Check 3 members. Role on all 4: the fourth joins. Role again: no change. Check 4 members. |
| `single-two-nic` | 1 member, 2 NICs | The same as `two-nic`. Small and fast, to try a change of the runner. Not in CI. |

"Check" is `tests/scenarios/check.yml`: every member is online in every service (`microcloud_info.healthy`), the member
count is right, and a new container on the last host gets an address on the default OVN network and pings the uplink
gateway and `1.1.1.1`.

"Module checks" is `tests/scenarios/modules.yml`, only in `two-nic`. The step `spare-disk` gives the first member a
spare disk (`tests/bed/extra.yml`). The step `modules` then reads MicroCeph and MicroOVN on every member, enables,
changes and disables RGW on the first member, makes the spare disk an OSD and removes it, disables and enables every
mds and one mon to test the check before a disable, and checks that the cluster
is as before: Ceph `HEALTH_OK`, three OSDs, no RGW. The other four modules have no other test on a live MicroCloud.

The runner does these steps and prints one line for each, with `PASS` or `FAIL` and the seconds:

1. `lease`: take a lease for the bed (members x 2 + 1 CPU, members x 6 + 1 GiB). Only when the lease tool `lxdtest`
   is in `PATH`; see the rules below.
2. `bed-clean`: delete what an earlier run with the same name left.
3. `bed-up`, `controller`: make the bed and prepare the controller.
4. The steps of the scenario. The first failed step ends the scenario.
5. `diagnose`, only after a failure: the state of the snaps and clusters on each member.
6. `bed-down`, `lease-release`: always, also after a failure or a signal. `--keep` skips them.

The logs are in `tests/output/<run>/`: `NN-<step>.log` is what the step printed on this machine, and
`NN-<step>.ansible.log` is the output of the playbook in the controller. The exit code is 0 only when every step
passed.

After `--keep`, look around and then delete the bed with `tests/run.sh down --run NAME`. To run the role by hand on a
kept bed: `tests/bed/play.sh <run> <members> <nics> <oct> <logname> [ansible-playbook arguments]`.

The defaults are the run name `mcr` and the networks `10.253.40.0/24` and `10.253.41.0/24`. Two runs at the same time
need different `--run` and `--oct` values. `--oct N` uses N and N+1.

## Rules for a shared test project

The beds live in one LXD project (`LXD_CI_PROJECT`). When other tests use the same project, they share its limits
for CPU, memory and instances.

- When the project has a budget with leases, hold a lease while a bed exists. `tests/run.sh` does that when the lease
  tool `lxdtest` is in `PATH`. By hand:
  `lxdtest lease take --client mc --run <run> --cpu <members*2+1> --memory <members*6+1>GiB --ttl 6h --wait 60m`, and
  `lxdtest lease release --client mc --run <run>` after `down.yml`. `lxdtest lease list` shows the budget. The tool is
  not part of this repository. Without it the runner takes no lease.
- Touch only objects that start with your run name. `down.yml` deletes by that prefix only. The bridges of a bed are
  bridges of the whole host, so pick a run name and an `--oct` that no one else uses.
- Delete your bed and release the lease when you are done. A lease that nobody releases blocks the others until it
  expires.
- Run the tests on a development machine or in CI. Do not run them on a machine that serves users.
- Do not print, copy or commit a key or a certificate. The access comes from the `LXD_CI_*` variables
  (`tests/bed/env.sh`). Use example addresses in documents (`192.0.2.0/24`, `198.51.100.0/24`).
- Test servers are virtual machines. Do not nest a MicroCloud in a container.

## Rules for changes

- Check a MicroCloud behaviour on a live bed before you code around it, and write what you saw into
  `docs/design/facts.md`.
- A change of the role ships with a scenario run that shows it. Paste the step lines into the pull request.
- A new variable goes into `defaults/main.yml`, `meta/argument_specs.yml` and the role `README.md`.
- A user-visible change gets a changelog fragment in `changelogs/fragments/`.
- Write documents in short plain sentences. Say what a thing does.
