# shellcheck shell=bash
# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see LICENSES/GPL-3.0-or-later.txt or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Source this file before a bed playbook or lxdtest:  . tests/bed/env.sh
# tests/run.sh sources it too.
#
# It reads how to reach the LXD server of the test bed:
#   LXD_CI_URL, LXD_CI_PROJECT             the server and the shared project
#   LXD_CI_CLIENT_CERT, LXD_CI_CLIENT_KEY  the client certificate and its key: a file path or the PEM text
#   LXD_CI_SERVER_CERT                     the server certificate: a file path or the PEM text
# When LXD_CI_URL is not set, it reads them from the file MC_BED_ENV (default ~/.config/lxdtest/bed.env).
#
# It sets what the smcavoy.lxd modules read: LXD_URL, LXD_CLIENT_CERT, LXD_CLIENT_KEY, LXD_SERVER_FINGERPRINT.
# PEM text goes into files in MC_PEM_DIR. The file makes that folder when it is not set; the caller deletes it.
# Other settings:
#   MC_VENV             a Python venv with ansible-core, used when ansible-playbook is not in PATH. Default /root/venv-core219.
#   MC_LXD_COLLECTIONS  a folder that holds ansible_collections/smcavoy/lxd, used when ANSIBLE_COLLECTIONS_PATH is not set.
#                       Default /root/gh. Without it Ansible looks in its usual places.

if [ -z "${LXD_CI_URL:-}" ] && [ -f "${MC_BED_ENV:-$HOME/.config/lxdtest/bed.env}" ]; then
  # shellcheck disable=SC1090
  . "${MC_BED_ENV:-$HOME/.config/lxdtest/bed.env}"
fi
for mc__name in LXD_CI_URL LXD_CI_PROJECT LXD_CI_CLIENT_CERT LXD_CI_CLIENT_KEY LXD_CI_SERVER_CERT; do
  if [ -z "${!mc__name:-}" ]; then
    echo "tests/bed/env.sh: $mc__name is not set" >&2
    unset mc__name
    return 1
  fi
done
for mc__name in LXD_CI_CLIENT_CERT LXD_CI_CLIENT_KEY LXD_CI_SERVER_CERT; do
  if [ ! -f "${!mc__name}" ]; then
    if [ -z "${MC_PEM_DIR:-}" ]; then
      MC_PEM_DIR="$(mktemp -d)" || return 1
    fi
    (umask 077 && printf '%s\n' "${!mc__name}" >"$MC_PEM_DIR/$mc__name.pem") || return 1
    export MC_PEM_DIR "$mc__name=$MC_PEM_DIR/$mc__name.pem"
  fi
done
unset mc__name
export LXD_CI_URL LXD_CI_PROJECT LXD_CI_CLIENT_CERT LXD_CI_CLIENT_KEY LXD_CI_SERVER_CERT

if ! command -v ansible-playbook >/dev/null 2>&1 && [ -x "${MC_VENV:-/root/venv-core219}/bin/ansible-playbook" ]; then
  PATH="${MC_VENV:-/root/venv-core219}/bin:$PATH"
fi
if [ -z "${ANSIBLE_COLLECTIONS_PATH:-}" ] && [ -d "${MC_LXD_COLLECTIONS:-/root/gh}/ansible_collections/smcavoy/lxd" ]; then
  export ANSIBLE_COLLECTIONS_PATH="${MC_LXD_COLLECTIONS:-/root/gh}"
fi
export ANSIBLE_LOCALHOST_WARNING=false ANSIBLE_INVENTORY_UNPARSED_WARNING=false

# The modules pin the server by the SHA-256 fingerprint of its certificate, as lxc does for a remote.
LXD_SERVER_FINGERPRINT="$(python3 -c 'import hashlib, ssl, sys
print(hashlib.sha256(ssl.PEM_cert_to_DER_cert(open(sys.argv[1]).read().strip())).hexdigest())' "$LXD_CI_SERVER_CERT")" || return 1
export LXD_URL="$LXD_CI_URL" LXD_CLIENT_CERT="$LXD_CI_CLIENT_CERT" LXD_CLIENT_KEY="$LXD_CI_CLIENT_KEY" LXD_SERVER_FINGERPRINT

# For a person who looks into a bed with the lxc client. The runner does not use lxc.
if [ -d "$HOME/.config/lxdtest/lxc" ]; then
  export LXD_CONF="$HOME/.config/lxdtest/lxc"
fi
