<!--
Copyright (c) 2026, Sean McAvoy
GNU General Public License v3.0+ (see LICENSES/GPL-3.0-or-later.txt or https://www.gnu.org/licenses/gpl-3.0.txt)
SPDX-License-Identifier: GPL-3.0-or-later
-->

# CI of smcavoy.microcloud

There are two kinds of checks.

| Check | Script | Workflow | When | Needs |
|---|---|---|---|---|
| Fast checks | `ci/run-fast.sh` | `.github/workflows/fast.yml` | Every pull request, every push to `main` | Python, git, network. No LXD. |
| MicroCloud scenarios | `tests/run.sh <scenario>` | None | By hand | An LXD server with a project for the test bed. |

## The fast checks

`ci/run-fast.sh` runs, in this order:

1. `yamllint` on all YAML files (`ci/yamllint.yml`).
2. `shellcheck` on the shell scripts in `tests/` and `ci/`.
3. `ruff check` and `ruff format --check` on the Python code (`ci/ruff.toml`).
4. `ansible-lint` on the role and the playbooks (`ci/ansible-lint.yml`).
5. `reuse lint`: every file has a license.
6. `antsibull-changelog lint`: every changelog fragment is valid.
7. `ci/check-role-docs.py`: every variable of `roles/microcloud/defaults/main.yml` is in `meta/argument_specs.yml`
   and in the role `README.md`.
8. For each ansible-core version of `CI_CORES`: `ansible-test sanity`, `ansible-test units` (when `tests/unit`
   exists), and `ansible-galaxy collection build` with a check that the tarball holds the role and the modules.

The script installs its tools from `ci/requirements-fast.txt` into a temporary venv. It runs every check, prints
`=== FAILED: <check>` for each one that failed, and ends with a summary. The exit code is 0 only when all passed.

A machine needs: Python 3.11 or newer with `venv` and `pip`, `git`, `tar`, and access to PyPI and Ansible Galaxy.
`SKIP_LINT=1` skips steps 1 to 7. `CI_CORES="2.19 2.22"` picks the ansible-core versions.

## The MicroCloud scenarios

`tests/run.sh <scenario>` makes a test bed in an LXD project, runs the role on it and deletes it. `AGENTS.md`
describes the runner and the bed. The scenarios are `two-nic`, `add-member`, `single` and `one-nic`. Run them one
after the other when the project has little memory, so that only one bed uses it at a time.

The scenario `two-nic` also checks the modules that the role does not use (`microceph_info`, `microceph_disk`,
`microceph_service`, `microovn_info`): its steps `spare-disk` and `modules` run `tests/scenarios/modules.yml` on the
MicroCloud that the role made. So the scenario `two-nic` is the test of these modules.

The machine that runs `tests/run.sh` needs only these tools:

| Tool | Why | Where it comes from |
|---|---|---|
| `bash`, `tar`, `awk`, `python3` | The runner script. `python3` reads the fingerprint of the server certificate. | The system. |
| `ansible-core` 2.19 or newer | The bed playbooks in `tests/bed/` run on the machine. | `pip`, from `ci/requirements-scenarios.txt`. |
| The collection `smcavoy.lxd` 0.2.0 or newer | The bed playbooks make the networks, VMs and the controller with its modules, and run commands and copy files into the controller with `lxd_instance_exec` and `lxd_instance_file`. | `ansible-galaxy collection install`. |

It does not need the `lxc` client, `ssh`, `ssh-keygen` or `openssl`. The SSH key of a bed is made in the controller
container of the bed and never leaves it.

The machine must reach the LXD server (`LXD_CI_URL`), PyPI and Ansible Galaxy.

The access to the LXD server comes from five variables, which `tests/bed/env.sh` reads from the environment or from
the file `MC_BED_ENV`:

- `LXD_CI_URL`: `https://<host>:8443` of the LXD server.
- `LXD_CI_PROJECT`: the project for the beds.
- `LXD_CI_CLIENT_CERT` and `LXD_CI_CLIENT_KEY`: a client certificate and its key, each as a file path or as PEM text.
  The certificate must be allowed to make networks, instances and volumes in the project.
- `LXD_CI_SERVER_CERT`: the certificate of the LXD server. The runner pins its fingerprint.

The bed itself needs, in the LXD project: the images `mcbed/ubuntu-26.04-vm` and `mcbed/ubuntu-26.04-ct`, and the
right to make bridge networks. The members need internet access for the snap store and for the Ubuntu image of the
test container.

### Budget

| Scenario | Members | CPU of the lease | Memory of the lease |
|---|---|---|---|
| `two-nic` | 3 | 7 | 19 GiB |
| `one-nic` | 3 | 7 | 19 GiB |
| `single` | 1 | 3 | 7 GiB |
| `add-member` | 4 | 9 | 25 GiB |

A project that several tests share can have a budget with leases. When the lease tool `lxdtest` is in `PATH`, the
runner takes a lease of this size and waits for it when other clients hold the budget: 60 minutes by default
(`MC_LEASE_WAIT`). When the wait ends without a lease, the scenario fails at the step `lease`. The tool is not part
of this repository. Without it the runner takes no lease.

The scenarios do not run on GitHub, because a GitHub runner has no LXD server for the test bed.

## Run the same things by hand

```sh
ci/run-fast.sh
tests/run.sh two-nic
```
