"""labjobs v2 callback normalization + the command-kind path constraint."""

from __future__ import annotations

import pytest

from lab.platform.labjobs._callbacks import (
    Command,
    CrewMsg,
    Ntfy,
    Publish,
    command_allowed,
    normalize,
)


def test_normalize_none_and_empty() -> None:
    assert normalize(None) == []


def test_normalize_single_helper() -> None:
    assert normalize(CrewMsg("opal-walrus")) == [{"kind": "crew-msg", "to": "opal-walrus"}]
    assert normalize(Ntfy("lab-alerts")) == [{"kind": "ntfy", "topic": "lab-alerts"}]
    assert normalize(Publish("chan")) == [{"kind": "publish", "channel": "chan"}]


def test_normalize_list_of_specs() -> None:
    out = normalize([CrewMsg("m"), {"kind": "ntfy", "topic": "t"}])
    assert out == [{"kind": "crew-msg", "to": "m"}, {"kind": "ntfy", "topic": "t"}]


def test_normalize_rejects_unknown_kind() -> None:
    with pytest.raises(ValueError, match="unknown callback kind"):
        normalize({"kind": "webhook", "url": "x"})


def test_normalize_rejects_missing_fields() -> None:
    with pytest.raises(ValueError, match="crew-msg"):
        normalize({"kind": "crew-msg"})
    with pytest.raises(ValueError, match="ntfy"):
        normalize({"kind": "ntfy"})
    with pytest.raises(ValueError, match="publish"):
        normalize({"kind": "publish"})


def test_command_path_constraint_allows_scripts_roots() -> None:
    assert command_allowed("/data/lab/code/scripts/exp099_analyze.py")
    assert command_allowed(str(__import__("pathlib").Path.home() / "scripts" / "notify.sh"))


def test_command_path_constraint_rejects_escapes() -> None:
    assert not command_allowed("/bin/rm")
    assert not command_allowed("/data/lab/code/packages/evil.py")
    assert not command_allowed("/etc/passwd")
    assert not command_allowed("")


def test_normalize_command_enforces_path() -> None:
    ok = normalize(Command(["/data/lab/code/scripts/exp099_analyze.py", "--flag"]))
    assert ok == [
        {"kind": "command", "argv": ["/data/lab/code/scripts/exp099_analyze.py", "--flag"]}
    ]
    with pytest.raises(ValueError, match="argv\\[0\\]"):
        normalize(Command(["/bin/rm", "-rf", "/"]))
    with pytest.raises(ValueError, match="non-empty"):
        normalize({"kind": "command", "argv": []})
