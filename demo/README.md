<!--
Copyright (c) 2026, Sean McAvoy
GNU General Public License v3.0+ (see LICENSES/GPL-3.0-or-later.txt or https://www.gnu.org/licenses/gpl-3.0.txt)
SPDX-License-Identifier: GPL-3.0-or-later
-->

# The demo video

A terminal recording of about four minutes: three plain Ubuntu 26.04 hosts become a MicroCloud with one inventory
and one playbook run. The stored source is text, `microcloud-demo.cast`. A GIF and an MP4 are made from it and stay
out of git. This folder is not in the built collection.

Every output in the recording is the real output of the command above it. `driver.sh` adds only the title screens,
the comment lines and the pauses. The conversion cuts each pause without output to 2 seconds, so the playbook run of
about three minutes takes about one minute in the video.

## The files

| File | Purpose |
|---|---|
| `bed.yml` | Makes the network and the control machine, a container from the Canonical image of Ubuntu 26.04. |
| `vms.yml` | Makes the three hosts: LXD VMs from the Canonical image of Ubuntu 26.04. The video shows a part of it. |
| `ansible.cfg`, `inventory.yml`, `site.yml` | The configuration that the video shows and uses on the control machine. |
| `driver.sh` | The script of the demo. It types each command and runs it on the control machine. |
| `record.yml` | Copies the files to the control machine, records, and brings the recording back. |
| `convert.sh` | Converts the recording to a GIF and an MP4. |
| `microcloud-demo.cast` | The recording, in the asciicast format of asciinema. Play it with `asciinema play`. |

## What the machines are

- The three hosts `mc1`, `mc2`, `mc3` have 2 CPUs, 6 GiB of memory, one NIC and one empty disk of 8 GiB. cloud-init
  gives each one its host name and one SSH key for the user `ubuntu`. Nothing else is prepared: no snap is installed.
  The host name is set because the instances have the names `<run>-mc1` to `<run>-mc3` in the shared LXD project,
  and the role uses the host name as the name of the member.
- The control machine `control` has `ansible-core`, the SSH client and `asciinema` from the Ubuntu archive, and a
  user `demo` with a new SSH key. The video installs the collection there from Ansible Galaxy. `/etc/hosts` has the names `mc1` to `mc3`. The SSH client of `demo` accepts the
  host key of a host at the first connection. The private key stays in the control machine.
- The network is `10.253.<oct>.0/24`, as for a test bed. `inventory.yml` has the addresses for `oct=70`. With
  another value, change the inventory.

## Record again

The work needs what a test bed needs (`AGENTS.md`): access to the LXD project of the test bed, a lease, a run name
and an `--oct` value that no one else uses. The defaults are the run name `demo` and `oct=70`.

```sh
. tests/bed/env.sh
lxdtest lease take --client mc --run demo --cpu 8 --memory 21GiB --ttl 6h --wait 30m
ansible-playbook demo/bed.yml       # the network and the control machine
ansible-playbook demo/vms.yml       # three new hosts
ansible-playbook demo/record.yml    # about 9 minutes; writes demo/microcloud-demo.cast
ansible-playbook tests/bed/down.yml -e run=demo
lxdtest lease release --client mc --run demo
```

The recording needs new hosts each time: after one recording they are a MicroCloud. Delete the bed with `down.yml`
and start again with `bed.yml`.

`bed.yml` writes the public key of the user `demo` to `demo/control.pub` for `vms.yml`. The file is not in git.

## Convert

```sh
demo/convert.sh
```

It needs [agg](https://github.com/asciinema/agg) and `ffmpeg`, and writes `demo/microcloud-demo.gif` and
`demo/microcloud-demo.mp4` (1280 x 720). Before a video goes to other people, search the recording for names that
must stay private: set `DEMO_PRIVATE_WORDS` to a regular expression, and the script stops when it finds a match.

## Tools of the stored recording

Recorded with asciinema 2.4.0 at 100 columns and 30 rows. Converted with agg 1.9.0 and ffmpeg.
