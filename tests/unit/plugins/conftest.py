# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import json
import os
import stat
import sys
import typing as t

import pytest
from ansible.module_utils.ansible_release import __version__ as ansible_version
from ansible.module_utils.testing import patch_module_args

from .fake_micro import FakeMicroCeph, FakeMicroCloud, FakeMicroOVN

# A fake snap command. It reads its answers from the directory in FAKE_DIR: each call takes the first line of "<name>.plan"
# ("ok", "ok <text>" or "fail <code> <text>"; "\n" in the text is a new line), writes its arguments and stdin to "<name>.calls",
# and with "ok" makes the file "<name>.done".
# Without a plan it prints the file "<name>.<last argument>.out", or fails when that file is missing.
# The ansible-core of this run, for example (2, 21).
CORE_VERSION = tuple(int(part) for part in ansible_version.split(".")[:2])

COMMAND = r"""#!{python}
import json, os, sys
name = os.path.basename(sys.argv[0])
base = os.path.join(os.environ["FAKE_DIR"], name)
with open(base + ".calls", "a", encoding="utf-8") as handle:
    handle.write(json.dumps({{"args": sys.argv[1:], "stdin": "" if sys.stdin.isatty() else sys.stdin.read()}}) + "\n")
if os.path.exists(base + ".plan"):
    with open(base + ".plan", encoding="utf-8") as handle:
        lines = handle.read().splitlines()
    with open(base + ".plan", "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines[1:]) + ("\n" if lines[1:] else ""))
    word, _sep, rest = (lines[0] if lines else "fail 1 Error: the plan is empty").partition(" ")
    if word == "ok":
        print(rest)
        open(base + ".done", "w").close()
        sys.exit(0)
    code, _sep, text = rest.partition(" ")
    print(text.replace("\\n", "\n"), file=sys.stderr)
    sys.exit(int(code))
try:
    with open(base + "." + sys.argv[-1] + ".out", encoding="utf-8") as handle:
        sys.stdout.write(handle.read())
except OSError:
    print(name + ": database connection failed (No such file or directory)", file=sys.stderr)
    sys.exit(1)
"""


class FakeCommands:
    """Fake snap commands on PATH."""

    def __init__(self, directory: str) -> None:
        self.dir = directory

    def install(self, name: str) -> None:
        path = os.path.join(self.dir, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(COMMAND.format(python=sys.executable))
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)

    def plan(self, name: str, *lines: str) -> None:
        with open(os.path.join(self.dir, name + ".plan"), "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")

    def output(self, name: str, last_argument: str, text: str) -> None:
        with open(os.path.join(self.dir, f"{name}.{last_argument}.out"), "w", encoding="utf-8") as handle:
            handle.write(text)

    def done_flag(self, name: str) -> str:
        return os.path.join(self.dir, name + ".done")

    def calls(self, name: str) -> list[dict[str, t.Any]]:
        try:
            with open(os.path.join(self.dir, name + ".calls"), encoding="utf-8") as handle:
                return [json.loads(line) for line in handle.read().splitlines()]
        except OSError:
            return []


@pytest.fixture
def commands(tmp_path, monkeypatch) -> FakeCommands:
    """A directory at the front of PATH for fake snap commands."""
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_DIR", str(tmp_path))
    return FakeCommands(str(tmp_path))


@pytest.fixture
def microcloud():
    daemon = FakeMicroCloud()
    yield daemon
    daemon.close()


@pytest.fixture
def microceph(monkeypatch):
    from ansible_collections.smcavoy.microcloud.plugins.modules import microceph_service

    daemon = FakeMicroCeph()
    monkeypatch.setattr(microceph_service, "RGW_CONF", daemon.conf)
    monkeypatch.setattr(microceph_service, "RGW_CERT", f"{daemon.dir}/server.crt")
    # The ports of the fake host, not of the machine that runs the tests.
    monkeypatch.setattr(microceph_service, "port_in_use", lambda port: port in daemon.other_listeners | daemon.rgw_listening)
    monkeypatch.setattr(microceph_service, "port_accepts", lambda port, seconds: port in daemon.other_listeners | daemon.rgw_listening)
    yield daemon
    daemon.close()


@pytest.fixture
def microovn():
    daemon = FakeMicroOVN()
    yield daemon
    daemon.close()


@pytest.fixture
def run(capsys):
    """Return a function that runs the main() of a module: run(module, args, check_mode=False, diff=False)."""

    def runner(module: t.Any, args: dict[str, t.Any], check_mode: bool = False, diff: bool = False) -> dict[str, t.Any]:
        full = dict(args)
        # Only ansible-core 2.21 needs to be asked for the task arguments in the result. See masked() below.
        if CORE_VERSION == (2, 21):
            full["_ansible_inject_invocation"] = True
        if check_mode:
            full["_ansible_check_mode"] = True
        if diff:
            full["_ansible_diff"] = True
        capsys.readouterr()
        with patch_module_args(full), pytest.raises(SystemExit):
            module.main()
        return json.loads(capsys.readouterr().out)

    return runner


@pytest.fixture
def shown():
    """Return a function that gives the part of a raw module result that the module itself wrote.

    Left out: the task arguments in ``invocation``, which only ansible-core up to 2.21 adds in the module (with the ``no_log``
    values masked), and the ``_ansible_`` keys for the controller, for example ``_ansible_new_secrets``.
    """

    def part(result: dict[str, t.Any]) -> dict[str, t.Any]:
        return {key: value for key, value in result.items() if key != "invocation" and not key.startswith("_ansible_")}

    return part


@pytest.fixture
def masked():
    """Return a function that says if Ansible masks a ``no_log`` argument of the task: masked(result, argument, secret).

    ansible-core up to 2.21 masks in the module: ``invocation`` holds the arguments, the secret one without its value.
    ansible-core 2.21 adds ``invocation`` only when the controller asks for it, so the ``run`` fixture asks for it.
    ansible-core 2.22 masks on the controller: the raw result has no ``invocation`` and names the secret in ``_ansible_new_secrets``.
    """

    def check(result: dict[str, t.Any], argument: str, secret: str) -> bool:
        if "invocation" in result:
            value = result["invocation"]["module_args"][argument]
            return bool(value) and secret not in json.dumps(result["invocation"])
        # The secret is listed without the white space at its ends.
        return secret.strip() in [value.strip() for value in result.get("_ansible_new_secrets", [])]

    return check
