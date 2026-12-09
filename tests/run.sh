#!/usr/bin/env bash
# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see LICENSES/GPL-3.0-or-later.txt or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Run one test scenario on a fresh test bed. See usage() below and AGENTS.md.
# The script needs bash and ansible-core with the collection smcavoy.lxd. When the lease tool lxdtest is in PATH,
# the script takes a lease with it for the bed. Without the tool it takes no lease.
# The functions run through step and trap.
# shellcheck disable=SC2329
set -uo pipefail

usage() {
  cat <<'USAGE'
usage: tests/run.sh <scenario> [--run NAME] [--oct N] [--keep]
       tests/run.sh down [--run NAME]

Scenarios:
  two-nic         3 members with 2 NICs. The second NIC is the uplink. Then the module checks: tests/scenarios/modules.yml.
  one-nic         3 members with 1 NIC. The role makes the bridge br0 as the uplink.
  single          1 member with 1 NIC.
  add-member      4 members with 2 NICs. The role forms a MicroCloud of 3, then adds the fourth.
  single-two-nic  1 member with 2 NICs. A small, fast check of the runner itself.
  down            Delete the bed of a run that --keep left, and release its lease.

Options:
  --run NAME  The name of the run. Every object of the bed starts with "NAME-". 2 to 8 lower-case letters and digits. Default: mcr.
  --oct N     The bed uses the networks 10.253.N.0/24 and 10.253.N+1.0/24. Default: 40.
  --keep      Do not delete the bed and do not release the lease at the end.

Each step prints one line: PASS or FAIL, the step, the seconds. The logs are in tests/output/<run>/.
The exit code is 0 only when every step passed.

Environment:
  LXD_CI_URL, LXD_CI_PROJECT, LXD_CI_CLIENT_CERT, LXD_CI_CLIENT_KEY, LXD_CI_SERVER_CERT
                 The LXD server of the test bed. See tests/bed/env.sh.
  MC_LEASE_TTL   How long the lease lives when the run dies without a release. Default: 3h.
  MC_LEASE_WAIT  How long to wait for the lease when the budget is taken. Default: 60m.
USAGE
}

here="$(cd "$(dirname "$0")/.." && pwd)"
scenario=""
run="mcr"
oct=40
keep=0
while [ $# -gt 0 ]; do
  case "$1" in
    --run) run="${2:-}"; shift 2 || { usage >&2; exit 2; } ;;
    --oct) oct="${2:-}"; shift 2 || { usage >&2; exit 2; } ;;
    --keep) keep=1; shift ;;
    -h | --help) usage; exit 0 ;;
    -*) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
    *)
      if [ -n "$scenario" ]; then echo "Only one scenario for each run." >&2; exit 2; fi
      scenario="$1"; shift ;;
  esac
done

# The shape of the bed for each scenario. "first" is the number of hosts of the first role run.
first=0
case "$scenario" in
  two-nic) members=3 nics=2 ;;
  one-nic) members=3 nics=1 ;;
  single) members=1 nics=1 ;;
  add-member) members=4 nics=2 first=3 ;;
  single-two-nic) members=1 nics=2 ;;
  down) members=0 nics=0 ;;
  *) usage >&2; exit 2 ;;
esac
if ! [[ "$run" =~ ^[a-z][a-z0-9]{1,7}$ ]]; then echo "--run needs 2 to 8 lower-case letters and digits." >&2; exit 2; fi
if ! [[ "$oct" =~ ^[0-9]+$ ]] || [ "$oct" -lt 1 ] || [ "$oct" -gt 253 ]; then echo "--oct needs a number from 1 to 253." >&2; exit 2; fi

# shellcheck source=tests/bed/env.sh
. "$here/tests/bed/env.sh" || exit 2
if ! command -v ansible-playbook >/dev/null 2>&1; then echo "ansible-playbook is not in PATH." >&2; exit 2; fi

out="$here/tests/output/$run"
mkdir -p "$out"
if [ "$scenario" != down ]; then rm -f "$out"/*.log; fi
scenarios="/root/c/ansible_collections/smcavoy/microcloud/tests/scenarios"
count=0      # the number of the step
child=""     # the process group of the step that runs now
lease=0      # 1 after the script asked for the lease
bed=0        # 1 after the script started to make the bed
ready=0      # 1 when the controller can run a command
result=1     # the exit code of the script
started=$SECONDS

# step <name> <command> [arguments]: run one step, print one line, keep the output in a log.
step() {
  local name="$1" begin=$SECONDS rc
  shift
  count=$((count + 1))
  log="$(printf '%s/%02d-%s.log' "$out" "$count" "$name")"
  set -m # The step gets its own process group, so that a signal can stop all of it.
  "$@" >"$log" 2>&1 &
  child=$!
  set +m
  wait "$child"
  rc=$?
  child=""
  if [ "$rc" -eq 0 ]; then
    printf 'PASS  %02d %-18s %5ss\n' "$count" "$name" "$((SECONDS - begin))"
    return 0
  fi
  printf 'FAIL  %02d %-18s %5ss  log: %s\n' "$count" "$name" "$((SECONDS - begin))" "${log#"$here/"}"
  grep -hE '^(fatal|failed):|FAILED|^ERROR|^Error|^lxdtest:|rc=[1-9]|changed or failed|expected' "${log%.log}".*log 2>/dev/null | cut -c1-600 | tail -12 | sed 's/^/      /'
  return 1
}

# A playbook of tests/bed on this machine.
bed_play() {
  local name="$1"
  shift
  ansible-playbook "$here/tests/bed/$name.yml" -e "run=$run" -e "members=$members" -e "nics=$nics" -e "oct=$oct" "$@"
}

# in_controller <command>: run a shell command in the controller. Its output goes to <log of the step>.ansible.log.
in_controller() {
  MC_COMMAND="$1" bed_play exec -e "name=$(basename "${log%.log}")" -e "dest=${log%.log}.ansible.log"
}

lease_take() {
  if ! command -v lxdtest >/dev/null 2>&1; then
    echo "lxdtest is not in PATH: the run takes no lease."
    return 0
  fi
  if lxdtest lease list | grep -q "^lease mc-$run "; then
    echo "Error: the lease mc-$run exists. A run with the name $run is active, or a dead run left its bed."
    echo "Error: use another --run and --oct, or delete the dead bed with: tests/run.sh down --run $run"
    return 1
  fi
  lxdtest lease take --client mc --run "$run" --cpu "$((members * 2 + 1))" --memory "$((members * 6 + 1))GiB" \
    --ttl "${MC_LEASE_TTL:-3h}" --wait "${MC_LEASE_WAIT:-60m}"
}

lease_release() {
  if ! command -v lxdtest >/dev/null 2>&1; then return 0; fi
  lxdtest lease release --client mc --run "$run" && return 0
  # No lease is left to release: that is fine.
  ! lxdtest lease list | grep -q "^lease mc-$run "
}

# unchanged <log> <hosts>: the PLAY RECAP of the log has that many hosts, and each has changed=0, unreachable=0 and failed=0.
unchanged() {
  awk -v want="$2" '
    /^PLAY RECAP/ { recap = 1; next }
    recap && /ok=/ {
      hosts++
      if ($0 !~ /changed=0 / || $0 !~ /unreachable=0 / || $0 !~ /failed=0 /) { print "changed or failed: " $0; bad = 1 }
    }
    END {
      if (hosts != want) { print "The PLAY RECAP has " hosts + 0 " hosts, expected " want; bad = 1 }
      exit bad
    }' "$1"
}

# What the members say after a failed step. The bed is gone a moment later.
diagnose() {
  in_controller "ansible microcloud -m ansible.builtin.shell -a 'snap list; microcloud status; microcloud cluster list; \
    lxc cluster list; microceph status; microovn status; ip -br addr; journalctl -u snap.microcloud.daemon -n 60 --no-pager' 2>&1 | cut -c1-2000"
}

bed_down() {
  local try
  for try in 1 2 3; do
    echo "--- try $try"
    if bed_play down; then return 0; fi
    sleep 10
  done
  return 1
}

finish() {
  trap '' HUP INT TERM
  if [ -n "$child" ]; then
    kill -TERM -- "-$child" 2>/dev/null
    wait "$child" 2>/dev/null
    child=""
  fi
  if [ "$result" -ne 0 ] && [ "$ready" -eq 1 ]; then
    step diagnose diagnose || true
  fi
  if [ "$keep" -eq 1 ] && [ "$bed" -eq 1 ]; then
    echo "KEPT  the bed $run and its lease. Delete them with: tests/run.sh down --run $run"
  elif [ "$lease" -eq 1 ]; then
    if step bed-down bed_down; then
      step lease-release lease_release || result=1
    else
      # A lease must be held while a bed exists, so the script keeps it. It ends by itself after MC_LEASE_TTL.
      echo "LEFT  objects of the bed $run may still exist, so the lease stays. Run: tests/run.sh down --run $run"
      result=1
    fi
  fi
  if [ -n "${MC_PEM_DIR:-}" ] && [ -d "$MC_PEM_DIR" ]; then
    rm -f "$MC_PEM_DIR"/LXD_CI_*.pem
    rmdir "$MC_PEM_DIR" 2>/dev/null
  fi
  if [ "$result" -eq 0 ]; then
    echo "RESULT $scenario PASS in $((SECONDS - started))s"
  else
    echo "RESULT $scenario FAIL in $((SECONDS - started))s, logs in ${out#"$here/"}"
  fi
  exit "$result"
}
trap finish EXIT
trap 'echo "Stopped by a signal."; exit 1' HUP INT TERM

# The steps of a scenario. The first failed step ends the scenario.
scenario_steps() {
  local limit="" i role_log
  step lease lease_take || return 1
  step bed-clean bed_play down || return 1
  bed=1
  step bed-up bed_play up || return 1
  step controller bed_play controller -e "vars_file=$here/tests/scenarios/vars/$([ "$nics" -eq 2 ] && echo two || echo one)-nic.yml" || return 1
  ready=1
  if [ "$first" -gt 0 ]; then
    for i in $(seq 1 "$first"); do limit="$limit${limit:+,}$run-n$i"; done
    step "role-first-$first" in_controller "ansible-playbook $scenarios/site.yml --limit $limit" || return 1
    step "check-first-$first" in_controller "ansible-playbook $scenarios/check.yml --limit $limit --skip-tags container" || return 1
    step role-add-host in_controller "ansible-playbook $scenarios/site.yml" || return 1
  else
    step role in_controller "ansible-playbook $scenarios/site.yml" || return 1
  fi
  step role-again in_controller "ansible-playbook $scenarios/site.yml" || return 1
  role_log="${log%.log}.ansible.log"
  step no-change unchanged "$role_log" "$members" || return 1
  step check in_controller "ansible-playbook $scenarios/check.yml -e expect_members=$members" || return 1
  if [ "$scenario" = two-nic ]; then
    # The module checks need three members. They enable and disable RGW and use a spare disk of the first member as an OSD.
    step spare-disk bed_play extra -e "member=$run-n1" -e state=present || return 1
    step modules in_controller "ansible-playbook $scenarios/modules.yml -e spare_required=true" || return 1
  fi
}

echo "== $scenario: run $run, $members members, $nics NICs, networks 10.253.$oct.0/24 and 10.253.$((oct + 1)).0/24, logs in ${out#"$here/"}"
if [ "$scenario" = down ]; then
  lease=1
  result=0
else
  lease=1
  if scenario_steps; then result=0; fi
fi
exit "$result"
