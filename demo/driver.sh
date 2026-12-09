#!/usr/bin/env bash
# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see LICENSES/GPL-3.0-or-later.txt or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later
#
# The script of the demo. demo/record.yml runs it on the control machine, inside "asciinema rec".
# It types each command and runs it. Every output on the screen is the real output of the command.
# The script adds only the title screens, the comment lines and the pauses.
# It needs these files in its folder: vms.yml, ansible.cfg, inventory.yml and site.yml.
set -u
cd "$(dirname "$0")" || exit 1
export PAGER=cat TERM=xterm-256color
PROMPT=$'\033[1;32mcontrol$\033[0m '

# Keep the screen for some seconds. The conversion cuts each pause without output to 2 seconds,
# so this writes a sequence that shows nothing once a second.
hold() {
  local n=$1
  while [ "$n" -gt 0 ]; do
    sleep 1
    printf '\033[0m'
    n=$((n - 1))
  done
}

# Comment lines before a step.
note() {
  printf '\033[1;36m# %s\033[0m\n' "$@"
  hold 2
}

# Type a command, run it, and keep its output on the screen.
run() {
  local cmd=$1 after=${2:-3} i
  printf '%s' "$PROMPT"
  hold 1
  for ((i = 0; i < ${#cmd}; i++)); do
    printf '%s' "${cmd:i:1}"
    sleep 0.025
  done
  sleep 0.5
  printf '\n'
  eval "$cmd"
  hold "$after"
  printf '\n'
}

# A screen of plain text.
screen() {
  local line
  clear
  printf '\n\n'
  while IFS= read -r line; do
    printf '    \033[1m%s\033[0m\n' "$line"
  done
}

screen <<'TEXT'
smcavoy.microcloud

An Ansible collection that brings up MicroCloud on your hosts:
LXD for the instances, MicroCeph for their disks, MicroOVN for their networks.

In this demo, three plain Ubuntu 26.04 hosts become a MicroCloud
with one inventory and one playbook run.

Every output on the screen is real. Long pauses are cut.
TEXT
hold 7

clear
note "1. Requirements" \
  "On the machine that runs Ansible: ansible-core 2.19 or newer." \
  "On each host: Ubuntu 22.04 or newer, a user who can become root, a fixed address," \
  "one empty disk for Ceph, and internet access to the snap store."
hold 5
run 'python3 --version' 1
run 'ansible --version' 4

clear
note "2. The hosts: three LXD virtual machines from the Canonical image of Ubuntu 26.04." \
  "cloud-init gives each one its host name and one SSH key for the user ubuntu. Nothing else."
run "sed -n '/Make the VMs/,/wait_for/p' vms.yml" 8
note "A bare host: no snap is installed, and /dev/sdb is the empty disk."
run "ssh ubuntu@mc1 'hostname; lsb_release -ds; snap list; lsblk -d -o NAME,SIZE,TYPE'" 5

clear
note "3. The install, from Ansible Galaxy. One command gets smcavoy.microcloud" \
  "and the collection smcavoy.lxd that it needs."
run 'ansible-galaxy collection install smcavoy.microcloud' 3
note "What is installed: one role and six modules."
run 'ansible-doc -t role -l smcavoy.microcloud' 2
run 'ansible-doc -l smcavoy.microcloud' 5

clear
note "4. The configuration: an inventory and a playbook." \
  "Layout \"one NIC\": the role makes the bridge br0 on the NIC of each host and uses it as the uplink."
run 'cat ansible.cfg' 1
run 'cat inventory.yml' 8
run 'cat site.yml' 5

clear
note "5. The run. The role installs the snaps, prepares the network," \
  "forms the cluster and checks every host."
run 'ansible-playbook -i inventory.yml site.yml' 5

clear
note "6. The result: three members online, and Ceph is healthy."
run 'ssh ubuntu@mc1 sudo microcloud status' 5
run 'ssh ubuntu@mc1 sudo ceph -s' 6
clear
note "A container on the new cloud: its disk is on Ceph and its network is OVN." \
  "It reaches the internet."
run 'ssh -t ubuntu@mc1 sudo lxc launch ubuntu:26.04 c1' 1
# Wait without output until the container has its address. The conversion cuts this pause.
sleep 12
run 'ssh ubuntu@mc1 sudo lxc list -c ns4L' 3
run 'ssh ubuntu@mc1 sudo lxc exec c1 -- ping -c 3 ubuntu.com' 4

clear
note "7. The second run changes nothing: the recap shows changed=0 for every host."
run 'ansible-playbook -i inventory.yml site.yml' 6

screen <<'TEXT'
What the collection does not do (from its README):

  - VLAN setup is not in yet. The role does not make VLAN interfaces.
  - It does not remove a member from the cluster.
  - It does not upgrade a MicroCloud.
  - It does not change the uplink network or the Ceph settings
    after the cluster formed.
  - It does not manage instances, projects or other LXD objects.
    Use smcavoy.lxd for that.

To add a host: add it to the inventory and run the same playbook again.
TEXT
hold 9
