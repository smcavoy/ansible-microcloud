# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

"""microcloud_preseed against the fake MicroCloud daemon and a fake microcloud command."""

from __future__ import annotations

import json

import pytest

from ansible_collections.smcavoy.microcloud.plugins.modules import microcloud_preseed

from ..fake_micro import FakeError

PRESEED = {"initiator_address": "10.0.0.11", "systems": [{"name": "m1", "address": "10.0.0.11"}, {"name": "m2", "address": "10.0.0.12"}]}
NO_SESSION = 'fail 1 Error: Failed to send our intent to join "10.0.0.11": No active session'


@pytest.fixture
def sleeps(monkeypatch) -> list[float]:
    """Do not wait between the tries of a joining host."""
    waited: list[float] = []
    monkeypatch.setattr(microcloud_preseed.time, "sleep", waited.append)
    return waited


@pytest.fixture
def new_host(microcloud, commands):
    """A host with the snap, not in a cluster. It becomes a member when the fake microcloud command ends with success."""
    commands.install("microcloud")
    microcloud.ready_flag = commands.done_flag("microcloud")
    return microcloud


def args(daemon, **more):
    return dict({"socket": daemon.socket, "preseed": PRESEED, "session_passphrase": "s3cret-words", "initiator": True}, **more)


def test_not_installed(run, tmp_path, commands):
    commands.install("microcloud")
    missing = {"socket": str(tmp_path / "none.socket"), "preseed": PRESEED, "session_passphrase": "x", "initiator": True}
    result = run(microcloud_preseed, missing)
    assert result["failed"] is True
    assert "MicroCloud has no control socket at" in result["msg"] and "Install the snap first" in result["msg"]
    result = run(microcloud_preseed, missing, check_mode=True)
    assert (result["changed"], result["msg"]) == (True, "MicroCloud is not installed yet")
    assert commands.calls("microcloud") == []


def test_initiator_forms_then_no_change(run, new_host, commands, sleeps, shown, masked):
    commands.plan("microcloud", "ok MicroCloud is ready")
    result = run(microcloud_preseed, args(new_host))
    assert (result["changed"], result["attempts"], result["output"]) == (True, 1, "MicroCloud is ready")
    assert result["members"] == ["m1", "m2", "m3"]
    call = commands.calls("microcloud")[0]
    assert call["args"] == ["preseed"]
    sent = json.loads(call["stdin"])
    assert sent == dict(PRESEED, session_passphrase="s3cret-words")
    # The passphrase is in no result.
    assert "s3cret-words" not in json.dumps(shown(result))
    assert masked(result, "session_passphrase", "s3cret-words")

    # A second run finds the members and does not run the command.
    result = run(microcloud_preseed, args(new_host))
    assert (result["changed"], result["attempts"], result["members"]) == (False, 0, ["m1", "m2", "m3"])
    assert len(commands.calls("microcloud")) == 1
    assert sleeps == []


def test_check_mode(run, new_host, commands):
    result = run(microcloud_preseed, args(new_host), check_mode=True)
    assert (result["changed"], result["attempts"]) == (True, 0)
    assert commands.calls("microcloud") == []
    new_host.ready_flag = None
    result = run(microcloud_preseed, args(new_host), check_mode=True)
    assert result["changed"] is False


def test_joiner_tries_again_on_no_active_session(run, new_host, commands, sleeps):
    commands.plan("microcloud", NO_SESSION, NO_SESSION, "ok joined")
    result = run(microcloud_preseed, args(new_host, initiator=False))
    assert (result["changed"], result["attempts"]) == (True, 3)
    assert sleeps == [5, 5]
    assert len(commands.calls("microcloud")) == 3


def test_joiner_gives_up_after_join_timeout(run, new_host, commands, sleeps):
    commands.plan("microcloud", NO_SESSION, NO_SESSION)
    result = run(microcloud_preseed, args(new_host, initiator=False, join_timeout=0))
    assert result["failed"] is True and result["attempts"] == 1
    assert result["msg"] == 'microcloud preseed failed with code 1: Error: Failed to send our intent to join "10.0.0.11": No active session'
    assert sleeps == []


def test_initiator_does_not_try_again(run, new_host, commands, sleeps):
    commands.plan("microcloud", NO_SESSION, "ok")
    result = run(microcloud_preseed, args(new_host))
    assert result["failed"] is True and result["attempts"] == 1
    assert sleeps == []


def test_failed_preseed(run, new_host, commands, sleeps):
    commands.plan("microcloud", r'fail 1 Waiting for systems\nError: System "m2" has not reached out')
    result = run(microcloud_preseed, args(new_host, initiator=False))
    assert result["failed"] is True
    assert result["msg"] == 'microcloud preseed failed with code 1: Error: System "m2" has not reached out'
    assert result["output"].splitlines() == ["Waiting for systems", 'Error: System "m2" has not reached out']
    assert (result["attempts"], sleeps) == (1, [])
    assert "members" not in result


def test_success_without_membership_is_a_failure(run, microcloud, commands):
    commands.install("microcloud")
    commands.plan("microcloud", "ok")
    microcloud.ready = False
    result = run(microcloud_preseed, args(microcloud))
    assert result["failed"] is True
    assert result["msg"].startswith("microcloud preseed ended without an error, but the host is not a member: ")
    assert "Database is not yet initialized" in result["msg"]


def test_member_adds_new_hosts_only_as_initiator(run, microcloud, commands):
    commands.install("microcloud")
    more = dict(PRESEED, systems=[{"name": "m4", "address": "10.0.0.14"}])
    result = run(microcloud_preseed, args(microcloud, preseed=more, initiator=False))
    assert result["failed"] is True
    assert result["msg"] == "This host is a member already, but the preseed lists hosts that are not. Only the initiator can add them."
    assert commands.calls("microcloud") == []

    commands.plan("microcloud", "ok")
    microcloud.join_flag, microcloud.joiners = commands.done_flag("microcloud"), ["m4"]
    result = run(microcloud_preseed, args(microcloud, preseed=more))
    assert (result["changed"], result["attempts"], result["members"]) == (True, 1, ["m1", "m2", "m3", "m4"])
    assert json.loads(commands.calls("microcloud")[0]["stdin"])["systems"] == [{"name": "m4", "address": "10.0.0.14"}]


@pytest.mark.parametrize(
    ("preseed", "text"),
    [
        ({"initiator_address": "10.0.0.11", "systems": []}, "preseed.systems must list at least one host with a name"),
        ({"systems": [{"name": "m1"}]}, "preseed needs initiator or initiator_address"),
        (dict(PRESEED, session_passphrase="x"), "Give the passphrase in session_passphrase, not in preseed"),
    ],
)
def test_bad_preseed(run, microcloud, preseed, text):
    result = run(microcloud_preseed, args(microcloud, preseed=preseed))
    assert (result["failed"], result["msg"]) == (True, text)


def test_daemon_error_text(run, microcloud, commands):
    commands.install("microcloud")
    microcloud.errors[("GET", "/core/1.0/cluster")] = FakeError(500, "database is locked")
    result = run(microcloud_preseed, args(microcloud))
    assert (result["failed"], result["msg"]) == (True, "microcloud: GET /core/1.0/cluster: database is locked")
    assert commands.calls("microcloud") == []


def test_initiator_fails_when_a_host_of_the_preseed_is_no_member(run, new_host, commands):
    # The command ends with code 0, but the cluster has m1, m2 and m3 and the preseed wanted m4 too.
    commands.plan("microcloud", "ok MicroCloud is ready")
    more = dict(PRESEED, systems=PRESEED["systems"] + [{"name": "m4", "address": "10.0.0.14"}])
    result = run(microcloud_preseed, args(new_host, preseed=more))
    assert (result.get("failed"), result["changed"]) == (True, True)
    assert result["msg"] == "microcloud preseed ended without an error, but these hosts of the preseed are not members: m4. The members are m1, m2, m3."
    assert result["members"] == ["m1", "m2", "m3"]


def test_joiner_does_not_wait_for_the_other_hosts(run, new_host, commands, sleeps):
    # A joining host can end before another host of the preseed is a member. Only the initiator compares the lists.
    commands.plan("microcloud", "ok joined")
    more = dict(PRESEED, systems=PRESEED["systems"] + [{"name": "m4", "address": "10.0.0.14"}])
    result = run(microcloud_preseed, args(new_host, preseed=more, initiator=False))
    assert "failed" not in result and result["members"] == ["m1", "m2", "m3"]


@pytest.mark.parametrize("initiator", [True, False])
def test_time_limit(run, new_host, commands, sleeps, initiator):
    # The module runs the command below "timeout <seconds>", which ends with the code 124 when it stops the command.
    commands.plan("microcloud", r"fail 124 Waiting for systems\nNo active session yet")
    result = run(microcloud_preseed, args(new_host, initiator=initiator, timeout=7))
    assert result["failed"] is True
    assert result["msg"] == "microcloud preseed did not end in 7 seconds (the option timeout), so the module stopped it. Its last line: No active session yet"
    assert (result["attempts"], sleeps) == (1, [])
