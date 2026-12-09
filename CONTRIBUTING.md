<!--
Copyright (c) 2026, Sean McAvoy
GNU General Public License v3.0+ (see LICENSES/GPL-3.0-or-later.txt or https://www.gnu.org/licenses/gpl-3.0.txt)
SPDX-License-Identifier: GPL-3.0-or-later
-->

# Contributing

Issues and pull requests are on GitHub: <https://github.com/smcavoy/ansible-microcloud>.
By taking part you agree to the `CODE_OF_CONDUCT.md`. For a security problem, read `SECURITY.md` first.

## Report a defect

Open an issue with:

- the version of the collection (`ansible-galaxy collection list smcavoy.microcloud`) and of ansible-core
- the versions of the snaps on the hosts (`snap list lxd microceph microovn microcloud`) and the Ubuntu release
- the inventory variables of the role and the task, with secrets and public addresses removed
- what you expected and what happened; the output of the failed task with `-v`

## Send a change

1. Fork the repository and make a branch.
2. Make the change. `AGENTS.md` describes the layout of the code and the rules: a new variable goes into the defaults,
   the argument specification and the role `README.md`, and each user-visible change has a changelog fragment in
   `changelogs/fragments/`.
3. Run the fast checks: `ci/run-fast.sh`. They need Python 3.11 or newer and no LXD server.
4. Open a pull request. Say what the change does and why, and how you tested it. GitHub Actions runs the fast
   checks on it.

The scenarios (`tests/run.sh`) need an LXD server with virtual machines and do not run on GitHub. The maintainer
runs them on a test server before a merge that changes the role or a module. If you ran a scenario on your own
server, say which one and paste its step lines.

## Changelog fragments

A fragment is a small YAML file, for example `changelogs/fragments/12-uplink-check.yml`:

```yaml
bugfixes:
  - microcloud role - the check of the uplink NIC now accepts a NIC with an IPv6 link-local address (https://github.com/smcavoy/ansible-microcloud/pull/12).
```

The sections are those of [antsibull-changelog](https://github.com/ansible-community/antsibull-changelog/blob/main/docs/changelogs.md):
`bugfixes`, `minor_changes`, `security_fixes`, `breaking_changes`, and others.

## License

Contributions are under the GNU General Public License v3.0 or later, as the rest of the collection.
