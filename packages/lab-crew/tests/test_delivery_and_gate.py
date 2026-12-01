"""Mid-session inbox delivery + the PreToolUse claim gate (ADR-069 amendment).

No Postgres, no Valkey: the raw-socket round trip is monkeypatched so the RESP
parsing, the two-stage gate, and the fail-open contract are all exercised
without touching live state.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

import lab.crew.hook as hook
import lab.crew.protocol as protocol
import pytest


# ── claim gate mode ──────────────────────────────────────────────────────────
def test_claim_gate_mode_defaults_to_ask(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CREW_CLAIM_GATE", raising=False)
    assert protocol.claim_gate_mode() == protocol.GATE_ASK
    monkeypatch.setenv("CREW_CLAIM_GATE", "deny")
    assert protocol.claim_gate_mode() == protocol.GATE_DENY
    monkeypatch.setenv("CREW_CLAIM_GATE", "off")
    assert protocol.claim_gate_mode() == protocol.GATE_OFF


def test_unknown_gate_mode_degrades_to_ask_not_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """A typo must not silently disable the gate — that fails open on collisions."""
    monkeypatch.setenv("CREW_CLAIM_GATE", "yes-please")
    assert protocol.claim_gate_mode() == protocol.GATE_ASK


# ── canonicalization ─────────────────────────────────────────────────────────
def test_relative_claim_matches_absolute_tool_path() -> None:
    """The whole gate hinged on this and it was silently False.

    `crew claim` stores what the operator typed (repo-relative); PreToolUse hands
    over an absolute file_path. Uncanonicalized they never overlap, so the gate
    matched nothing.
    """
    claim = protocol.canonicalize_resource("packages/lab-crew/**", "/data/lab/code")
    target = protocol.canonicalize_resource("/data/lab/code/packages/lab-crew/src/x.py")
    assert claim == "/data/lab/code/packages/lab-crew/**"
    assert protocol.resources_overlap(target, claim)


def test_spine_symlink_and_raid_paths_canonicalize_together() -> None:
    """/home/user/lab/code and /data/lab/code are one tree; abspath alone misses it."""
    a = protocol.canonicalize_resource("/home/user/lab/code/packages/lab-crew/x.py")
    b = protocol.canonicalize_resource("/data/lab/code/packages/lab-crew/x.py")
    assert a == b


def test_canonicalize_leaves_logical_tokens_alone() -> None:
    assert protocol.canonicalize_resource("EXP-082") == "EXP-082"


def test_canonicalize_preserves_glob_tail() -> None:
    out = protocol.canonicalize_resource("docs/exp/EXP-*.md", "/data/lab/code")
    assert out == "/data/lab/code/docs/exp/EXP-*.md"


def test_canonicalize_absolute_root_path() -> None:
    assert protocol.canonicalize_resource("/tmp") == "/tmp"


def test_unrelated_path_does_not_collide() -> None:
    claim = protocol.canonicalize_resource("packages/lab-crew/**", "/data/lab/code")
    other = protocol.canonicalize_resource("/data/lab/code/docs/notes.md")
    assert not protocol.resources_overlap(other, claim)


# ── RESP array parsing ───────────────────────────────────────────────────────
def test_parse_resp_array_reads_bulk_strings() -> None:
    reply = b"*2\r\n$3\r\nfoo\r\n$3\r\nbar\r\n"
    assert hook._parse_resp_array(reply) == {"foo", "bar"}


def test_parse_resp_array_skips_auth_prefix() -> None:
    """The pipeline is AUTH-prefixed, so the array is not at byte 0."""
    reply = b"+OK\r\n*1\r\n$5\r\nalpha\r\n"
    assert hook._parse_resp_array(reply) == {"alpha"}


def test_parse_resp_array_empty_array() -> None:
    assert hook._parse_resp_array(b"*0\r\n") == set()


@pytest.mark.parametrize(
    "reply",
    [
        b"",  # nothing came back
        b"-NOAUTH Authentication required.\r\n",  # error reply
        b"*2\r\n$3\r\nfoo\r\n",  # truncated: header promises 2, one delivered
        b"*bogus\r\n",  # unparseable count
    ],
)
def test_parse_resp_array_returns_none_not_partial(reply: bytes) -> None:
    """A short/failed reply must be 'unknown', never a partial set.

    A partial set read as authoritative would drop the claims that did not make
    it into the buffer, and the gate would wave the write through.
    """
    assert hook._parse_resp_array(reply) is None


# ── claim index sentinel ─────────────────────────────────────────────────────
def test_claim_index_without_sentinel_is_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    """No sentinel ⇒ no index published ⇒ fall back to Postgres.

    Redis has no empty set, so a cold Valkey answers SMEMBERS with an empty
    array — identical to a genuinely empty board. Treating that as 'no claims'
    would wave every write past the gate after a Valkey restart.
    """
    monkeypatch.setattr(hook, "_fast_roundtrip", lambda *a, **k: b"*0\r\n")
    assert hook._fast_claim_index() is None


def test_claim_index_with_sentinel_only_is_empty_board(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = protocol.CLAIM_INDEX_SENTINEL.encode()
    reply = b"*1\r\n$%d\r\n%s\r\n" % (len(payload), payload)
    monkeypatch.setattr(hook, "_fast_roundtrip", lambda *a, **k: reply)
    assert hook._fast_claim_index() == set()


def test_claim_index_strips_sentinel_from_members(monkeypatch: pytest.MonkeyPatch) -> None:
    sent = protocol.CLAIM_INDEX_SENTINEL.encode()
    res = b"packages/lab-crew/**"
    reply = b"*2\r\n$%d\r\n%s\r\n$%d\r\n%s\r\n" % (len(sent), sent, len(res), res)
    monkeypatch.setattr(hook, "_fast_roundtrip", lambda *a, **k: reply)
    assert hook._fast_claim_index() == {"packages/lab-crew/**"}


# ── unread probe ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        (b"+OK\r\n+OK\r\n:0\r\n:1\r\n", True),  # AUTH, SETEX, PUBLISH, EXISTS=1
        (b"+OK\r\n:0\r\n:0\r\n", False),  # EXISTS=0 — no mail
        (b"", False),  # nothing read back — degrade, don't guess
        (b"-NOAUTH\r\n", False),
    ],
)
def test_fast_emit_probe_reads_trailing_exists(
    monkeypatch: pytest.MonkeyPatch, reply: bytes, expected: bool
) -> None:
    monkeypatch.setattr(hook, "_fast_roundtrip", lambda *a, **k: reply)
    assert hook._fast_emit("sid", "busy", probe_unread=True) is expected


def test_fast_emit_without_probe_never_claims_mail(monkeypatch: pytest.MonkeyPatch) -> None:
    """stop/waiting stay fire-and-forget: no reply is read, so no mail is claimed."""
    monkeypatch.setattr(hook, "_fast_roundtrip", lambda *a, **k: b":1\r\n")
    assert hook._fast_emit("sid", "idle", probe_unread=False) is False


# ── the gate ─────────────────────────────────────────────────────────────────
@dataclass
class _FakeClaim:
    resource: str
    owner_name: str | None = "other-session"
    session_id: str = "other-sid"
    mode: str = "write"
    id: int = 1
    kind: str = "path"
    note: str | None = None
    active: bool = True
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    released_at: datetime | None = None


def _edit(path: str) -> dict[str, object]:
    return {
        "session_id": "my-sid",
        "tool_name": "Edit",
        "tool_input": {"file_path": path},
    }


def test_gate_off_short_circuits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_CLAIM_GATE", "off")

    def _boom(*a: object, **k: object) -> None:
        raise AssertionError("gate must not touch Valkey when disabled")

    monkeypatch.setattr(hook, "_fast_roundtrip", _boom)
    assert hook._gate_decision(_edit("/data/lab/code/x.py")) is None


def test_gate_ignores_tools_without_a_file_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_CLAIM_GATE", "ask")
    data: dict[str, object] = {"tool_name": "Bash", "tool_input": {"command": "ls"}}
    assert hook._gate_decision(data) is None


def test_empty_board_allows_without_touching_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
    """The common case must cost one Valkey round trip and zero PG queries."""
    monkeypatch.setenv("CREW_CLAIM_GATE", "ask")

    def _empty_index() -> set[str]:
        return set()

    monkeypatch.setattr(hook, "_fast_claim_index", _empty_index)

    import lab.crew.claims as claims_mod

    def _boom(*a: object, **k: object) -> None:
        raise AssertionError("hit Postgres despite an authoritative empty index")

    monkeypatch.setattr(claims_mod, "find_collisions", _boom)
    assert hook._gate_decision(_edit("/data/lab/code/x.py")) is None


def test_non_overlapping_claim_allows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_CLAIM_GATE", "ask")
    monkeypatch.setattr(hook, "_fast_claim_index", lambda: {"docs/**"})
    assert hook._gate_decision(_edit("/data/lab/code/packages/x.py")) is None


def test_overlapping_claim_asks_and_names_the_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_CLAIM_GATE", "ask")
    monkeypatch.setattr(hook, "_fast_claim_index", lambda: {"/data/lab/code/pkg/**"})

    import lab.crew.claims as claims_mod

    monkeypatch.setattr(
        claims_mod,
        "find_collisions",
        lambda *a, **k: [_FakeClaim("/data/lab/code/pkg/**", owner_name="brisk-willow")],
    )
    out = hook._gate_decision(_edit("/data/lab/code/pkg/mod.py"))
    assert out is not None
    hso = out["hookSpecificOutput"]
    assert hso["hookEventName"] == "PreToolUse"  # type: ignore[index]
    assert hso["permissionDecision"] == "ask"  # type: ignore[index]
    assert "brisk-willow" in hso["permissionDecisionReason"]  # type: ignore[index]


def test_deny_mode_denies(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_CLAIM_GATE", "deny")
    monkeypatch.setattr(hook, "_fast_claim_index", lambda: None)  # unknown → PG

    import lab.crew.claims as claims_mod

    monkeypatch.setattr(
        claims_mod, "find_collisions", lambda *a, **k: [_FakeClaim("/data/lab/code/pkg/**")]
    )
    out = hook._gate_decision(_edit("/data/lab/code/pkg/mod.py"))
    assert out is not None
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"  # type: ignore[index]


def test_unknown_index_falls_back_to_postgres_and_allows_when_clear(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CREW_CLAIM_GATE", "ask")
    monkeypatch.setattr(hook, "_fast_claim_index", lambda: None)

    import lab.crew.claims as claims_mod

    monkeypatch.setattr(claims_mod, "find_collisions", lambda *a, **k: [])
    assert hook._gate_decision(_edit("/data/lab/code/pkg/mod.py")) is None


def test_gate_never_raises_when_everything_is_down(monkeypatch: pytest.MonkeyPatch) -> None:
    """Valkey down AND Postgres down must not block the user's edit."""
    monkeypatch.setenv("CREW_CLAIM_GATE", "ask")

    def _down(*a: object, **k: object) -> None:
        raise OSError("connection refused")

    monkeypatch.setattr(hook, "_fast_roundtrip", _down)
    import lab.crew.claims as claims_mod

    monkeypatch.setattr(claims_mod, "find_collisions", _down)
    assert hook.main(["pretooluse"]) == 0


# ── auto-claim ───────────────────────────────────────────────────────────────
def test_auto_claim_enabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CREW_AUTO_CLAIM", raising=False)
    assert protocol.auto_claim_enabled()
    for off in ("0", "off", "false", "no", "OFF"):
        monkeypatch.setenv("CREW_AUTO_CLAIM", off)
        assert not protocol.auto_claim_enabled()


def test_dedup_cache_expires_before_the_claim_it_caches() -> None:
    """Ordering invariant, not a preference.

    The cache suppresses re-claims. If it outlived the claim, there would be a
    window where Postgres had expired the claim but the cache still said
    "already claimed" — and an actively-edited file would sit unprotected.
    """
    assert protocol.MY_CLAIMS_TTL_SECONDS < protocol.AUTO_CLAIM_TTL_SECONDS


def test_auto_claim_skips_when_already_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    """A hundred edits of one file must not spawn a hundred Postgres writes."""
    monkeypatch.delenv("LAB_OFFLINE_TESTS", raising=False)
    monkeypatch.setenv("CREW_AUTO_CLAIM", "on")
    monkeypatch.setattr(hook, "_fast_already_claimed", lambda *a: True)

    def _boom(*a: object, **k: object) -> None:
        raise AssertionError("spawned a claim child despite the dedup cache")

    monkeypatch.setattr(hook, "_spawn_auto_claim", _boom)
    hook._maybe_auto_claim(_edit("/data/lab/code/x.py"))


def test_auto_claim_spawns_when_not_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LAB_OFFLINE_TESTS", raising=False)
    monkeypatch.setenv("CREW_AUTO_CLAIM", "on")
    monkeypatch.setattr(hook, "_fast_already_claimed", lambda *a: False)
    spawned: list[str] = []
    monkeypatch.setattr(hook, "_spawn_auto_claim", lambda d, p: spawned.append(p))
    hook._maybe_auto_claim(_edit("/data/lab/code/x.py"))
    assert spawned == ["/data/lab/code/x.py"], "canonical path should be claimed"


def test_auto_claim_disabled_spawns_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_AUTO_CLAIM", "off")

    def _boom(*a: object, **k: object) -> None:
        raise AssertionError("auto-claimed despite CREW_AUTO_CLAIM=off")

    monkeypatch.setattr(hook, "_fast_already_claimed", _boom)
    monkeypatch.setattr(hook, "_spawn_auto_claim", _boom)
    hook._maybe_auto_claim(_edit("/data/lab/code/x.py"))


def test_auto_claim_never_runs_under_offline_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    """The suite must not stamp claims into the live board."""
    monkeypatch.setenv("LAB_OFFLINE_TESTS", "1")
    monkeypatch.setenv("CREW_AUTO_CLAIM", "on")

    def _boom(*a: object, **k: object) -> None:
        raise AssertionError("auto-claimed from a test run")

    monkeypatch.setattr(hook, "_spawn_auto_claim", _boom)
    hook._maybe_auto_claim(_edit("/data/lab/code/x.py"))


def test_collision_suppresses_auto_claim(monkeypatch: pytest.MonkeyPatch) -> None:
    """Do not stack a competing claim on a path someone else owns.

    The human is already being asked; adding our own claim would leave two
    sessions claiming one file and gate them both from then on.
    """
    monkeypatch.setenv("CREW_CLAIM_GATE", "ask")
    monkeypatch.setenv("CREW_AUTO_CLAIM", "on")
    monkeypatch.setattr(hook, "_fast_claim_index", lambda: {"/data/lab/code/pkg/**"})

    import lab.crew.claims as claims_mod

    monkeypatch.setattr(
        claims_mod, "find_collisions", lambda *a, **k: [_FakeClaim("/data/lab/code/pkg/**")]
    )

    def _boom(*a: object, **k: object) -> None:
        raise AssertionError("auto-claimed a path another session holds")

    monkeypatch.setattr(hook, "_maybe_auto_claim", _boom)
    hook._pretooluse(_edit("/data/lab/code/pkg/mod.py"))


# ── delivery ordering + fail-open ────────────────────────────────────────────
def test_drain_clears_the_flag_before_fetching(monkeypatch: pytest.MonkeyPatch) -> None:
    """Clear-then-fetch, or a message landing mid-drain is lost until next start."""
    order: list[str] = []

    class _FakeBus:
        def clear_unread(self, session_id: str) -> None:
            order.append("clear")

    import lab.crew.bus as bus_mod
    import lab.crew.inbox as inbox_mod

    monkeypatch.setattr(bus_mod, "Bus", _FakeBus)

    def _fetch(ident: object, **k: object) -> list[object]:
        order.append("fetch")
        return []

    monkeypatch.setattr(inbox_mod, "fetch", _fetch)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sid-drain-order")
    hook._drain_inbox({"session_id": "sid-drain-order"})
    assert order == ["clear", "fetch"], "flag must be cleared before the fetch"


def test_prompt_context_is_suppressed_under_offline_tests(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The suite must never drain the live inbox — draining is destructive."""
    monkeypatch.setenv("LAB_OFFLINE_TESTS", "1")

    def _boom(*a: object, **k: object) -> None:
        raise AssertionError("drained the real inbox under tests")

    monkeypatch.setattr(hook, "_drain_inbox", _boom)
    hook._emit_prompt_context({"session_id": "x"})
    assert capsys.readouterr().out == ""


def test_format_messages_marks_truncation(monkeypatch: pytest.MonkeyPatch) -> None:
    @dataclass
    class _M:
        from_name: str
        body: str

    lines = hook._format_messages([_M("someone", "x" * 900)])
    assert "chars" in lines[1]
    assert "crew inbox --all" in lines[1]
    short = hook._format_messages([_M("someone", "hi")])
    assert short[1].endswith("hi")


def test_format_messages_notes_hidden_overflow() -> None:
    @dataclass
    class _M:
        from_name: str
        body: str

    msgs = [_M(f"s{i}", "b") for i in range(9)]
    lines = hook._format_messages(msgs)  # type: ignore[arg-type]
    assert lines[0] == "crew: 9 new message(s):"
    assert "+4 older" in lines[-1]
