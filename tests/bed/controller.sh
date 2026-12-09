#!/usr/bin/env bash
# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see LICENSES/GPL-3.0-or-later.txt or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Prepare the controller of a bed: the collections, the inventory and ansible.cfg. A short form of controller.yml.
#   controller.sh <run> <members> <nics> <oct> [vars-file]
# vars-file holds the group variables of the inventory. Default: tests/scenarios/vars/one-nic.yml or two-nic.yml.
set -euo pipefail
if [ $# -lt 4 ]; then
  echo "usage: controller.sh <run> <members> <nics> <oct> [vars-file]" >&2
  exit 2
fi
here="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=tests/bed/env.sh
. "$here/env.sh"
args=(-e "run=$1" -e "members=$2" -e "nics=$3" -e "oct=$4")
if [ -n "${5:-}" ]; then
  args+=(-e "vars_file=$(realpath "$5")")
fi
exec ansible-playbook "$here/controller.yml" "${args[@]}"
