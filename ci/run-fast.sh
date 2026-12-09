#!/usr/bin/env bash
# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see LICENSES/GPL-3.0-or-later.txt or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later
#
# The fast checks: lint, licenses, role documentation, build, sanity and unit tests. They need no LXD server.
# They run on any machine with Python 3.11 or newer, git and a network connection (pip and Ansible Galaxy).
# Sanity and unit tests run with ansible-test --venv for each ansible-core version of CI_CORES.
#
# Environment:
#   CI_PYTHON  Python version for ansible-test. Default: the version of python3.
#   CI_CORES   ansible-core versions for sanity, unit tests and the build, for example "2.20 2.21".
#              Each one gets its own venv. Default: the minimum of meta/runtime.yml and the newest
#              version that the Python of this run supports.
#   SKIP_LINT  Set to 1 to skip the lint, license and documentation checks.
# The functions run through step and trap.
# shellcheck disable=SC2329
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CI_PYTHON="${CI_PYTHON:-$(python3 -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')}"
TOOLS="$(mktemp -d)"
TMP=""
remove_tree() {
  if [ -n "$1" ] && [ -d "$1" ]; then find "$1" -depth -delete 2>/dev/null; fi
}
trap 'remove_tree "$TOOLS"; remove_tree "$TMP"' EXIT

# ansible-test needs the path ansible_collections/<namespace>/<name>.
case "$ROOT" in
  */ansible_collections/smcavoy/microcloud) COLL="$ROOT" ;;
  *)
    TMP="$(mktemp -d)"
    mkdir -p "$TMP/ansible_collections/smcavoy"
    cp -R "$ROOT" "$TMP/ansible_collections/smcavoy/microcloud"
    COLL="$TMP/ansible_collections/smcavoy/microcloud"
    ;;
esac
cd "$COLL" || exit 2
# A copied tree can have another owner. Mark it as safe for git in this process only.
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0="*"
if [ ! -d .git ]; then
  git init -q && git add -A
fi

status=0
failed=()
step() {
  echo "=== $*"
  if ! "$@"; then
    echo "=== FAILED: $*"
    failed+=("$*")
    status=1
  fi
}

# The tarball of the collection must hold the role, the modules and the documents, and no test output.
check_tarball() {
  local tarball="$1" list path bad=0
  list="$(tar -tzf "$tarball")" || return 1
  for path in MANIFEST.json README.md meta/runtime.yml roles/microcloud/tasks/main.yml roles/microcloud/defaults/main.yml \
    roles/microcloud/meta/argument_specs.yml roles/microcloud/templates/preseed.yaml.j2 plugins/module_utils/_micro.py \
    plugins/modules/microcloud_info.py plugins/modules/microcloud_preseed.py; do
    if ! grep -qx "$path" <<<"$list"; then
      echo "The tarball does not hold $path"
      bad=1
    fi
  done
  if grep -E '^(tests/output|\.git|\.github|\.ansible|\.ruff_cache)(/|$)|__pycache__|\.pyc$' <<<"$list"; then
    echo "The tarball holds the files above. They must not be in it."
    bad=1
  fi
  echo "$(wc -l <<<"$list") files in $(basename "$tarball")"
  return "$bad"
}

build() {
  local galaxy="$1" dest="$2"
  mkdir -p "$dest" && "$galaxy" collection build --force --output-path "$dest" . && check_tarball "$dest"/smcavoy-microcloud-*.tar.gz
}

if [ "${SKIP_LINT:-}" != "1" ]; then
  if python3 -m venv "$TOOLS/lint" && "$TOOLS/lint/bin/pip" install -q -r ci/requirements-fast.txt; then
    export PATH="$TOOLS/lint/bin:$PATH"
    step yamllint -c ci/yamllint.yml .
    step shellcheck tests/run.sh tests/bed/controller.sh tests/bed/play.sh tests/bed/env.sh ci/run-fast.sh
    step ruff check --no-cache --config ci/ruff.toml plugins tests ci
    step ruff format --no-cache --check --config ci/ruff.toml plugins tests ci
    # ansible-lint installs the collections into a .ansible folder of the working copy. Delete it, or the sanity tests read it.
    keep_cache=0
    if [ -e .ansible ]; then keep_cache=1; fi
    step ansible-lint --nocolor -c ci/ansible-lint.yml
    if [ "$keep_cache" -eq 0 ]; then remove_tree .ansible; fi
    step reuse lint
    step antsibull-changelog lint
    step python3 ci/check-role-docs.py
  else
    echo "=== FAILED: install the lint tools"
    failed+=("install the lint tools")
    status=1
  fi
fi

# Sanity tests, unit tests and the build for each ansible-core version, each in its own venv. No Docker is needed.
if [ -z "${CI_CORES:-}" ]; then
  case "$CI_PYTHON" in
    3.11) CI_CORES="2.19" ;;
    3.12) CI_CORES="2.19 2.21" ;;
    *) CI_CORES="2.19 2.22" ;;
  esac
fi
for core in $CI_CORES; do
  echo "=== Sanity tests, unit tests and build with ansible-core $core on Python $CI_PYTHON."
  venv="$TOOLS/core-$core"
  if ! { python3 -m venv "$venv" && "$venv/bin/pip" install -q "ansible-core==$core.*"; }; then
    echo "=== FAILED: install ansible-core $core"
    failed+=("install ansible-core $core")
    status=1
    continue
  fi
  step "$venv/bin/ansible-test" sanity --venv --python "$CI_PYTHON" --color no
  if [ -d tests/unit ]; then
    step "$venv/bin/ansible-test" units --venv --python "$CI_PYTHON" --color no
  else
    echo "=== No tests/unit folder: no unit tests."
  fi
  step build "$venv/bin/ansible-galaxy" "$TOOLS/build-$core"
done

echo "=== Summary"
if [ "$status" -eq 0 ]; then
  echo "All fast checks passed."
else
  printf 'FAILED: %s\n' "${failed[@]}"
fi
exit "$status"
