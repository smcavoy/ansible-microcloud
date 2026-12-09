#!/usr/bin/env bash
# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see LICENSES/GPL-3.0-or-later.txt or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Run the role on a bed that is up, by hand: copy this working copy into the controller and run tests/scenarios/site.yml there.
#   play.sh <run> <members> <nics> <oct> <logname> [extra ansible-playbook arguments]
# The log goes to tests/output/<run>/<logname>.log. The script prints the failed tasks and the PLAY RECAP.
set -uo pipefail
if [ $# -lt 5 ]; then
  echo "usage: play.sh <run> <members> <nics> <oct> <logname> [extra ansible-playbook arguments]" >&2
  exit 2
fi
here="$(cd "$(dirname "$0")" && pwd)"
run="$1"
log="$5"
out="$here/../output/$run"
mkdir -p "$out"
"$here/controller.sh" "$1" "$2" "$3" "$4" >"$out/$log.controller.log" 2>&1 || { echo "controller.sh failed: $out/$log.controller.log"; exit 1; }
shift 5
# shellcheck source=tests/bed/env.sh
. "$here/env.sh"
date +%T
MC_COMMAND="ansible-playbook /root/c/ansible_collections/smcavoy/microcloud/tests/scenarios/site.yml $*" \
  ansible-playbook "$here/exec.yml" -e "run=$run" -e "name=$log" -e "dest=$out/$log.log" >"$out/$log.exec.log" 2>&1
rc=$?
echo "rc=$rc"
grep -E '^(fatal|failed)|FAILED|RECAP' -A5 "$out/$log.log" | cut -c1-900 | tail -30
date +%T
exit "$rc"
