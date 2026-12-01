"""Unit tests for the EXP-030b shadow-execution plumbing.

Covers the load-bearing 2026-06-19 amendment behaviors:

  * `record-claim` writes the inbox record to the schema in
    `docs/exp/EXP-030b-monitoring.md` and fires the shadow runner
    as a fire-and-forget subprocess.
  * `shadow-run` invokes the v4 verifier body BLIND (no Claude
    fields in kwargs) and writes a shadow record matching the
    monitoring-doc schema.
  * `join-day` writes the joined processed record + per-cell
    paired-agreement bit and atomic-deletes the sources;
    orphan-shadow records produce an incidents row.
  * `init` creates every required subdirectory and is idempotent.

Tests inject `EXP030B_ROOT` via the env so the production tree at
`/data/lab/exp030b/` is never touched.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import pytest

# Load the script as a module (it lives outside the package tree).
_SCRIPT_PATH = Path(__file__).resolve().parents[2] / "scripts" / "exp030b_drive.py"
_spec = importlib.util.spec_from_file_location("exp030b_drive", _SCRIPT_PATH)
assert _spec is not None
assert _spec.loader is not None
exp030b_drive = importlib.util.module_from_spec(_spec)
sys.modules["exp030b_drive"] = exp030b_drive
_spec.loader.exec_module(exp030b_drive)


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the driver at a tmp_path-rooted EXP-030b tree."""
    monkeypatch.setenv("EXP030B_ROOT", str(tmp_path))
    return tmp_path


@pytest.fixture
def artifact(tmp_path: Path) -> Path:
    """A small artifact file the inbox record can sha256."""
    p = tmp_path / "artifact.md"
    p.write_text("Load-bearing claim X is supported by source S.\n", encoding="utf-8")
    return p


# ---------------------------------------------------------------------------
# init
# ---------------------------------------------------------------------------


def test_init_creates_all_dirs(root: Path) -> None:
    rc1 = exp030b_drive.main(["--action", "init"])
    assert rc1 == 0
    for sub in exp030b_drive.SUBDIRS:
        assert (root / sub).is_dir(), f"missing {sub}/ after init"
    # Idempotent: re-running succeeds and leaves the tree intact.
    rc2 = exp030b_drive.main(["--action", "init"])
    assert rc2 == 0
    for sub in exp030b_drive.SUBDIRS:
        assert (root / sub).is_dir()


# ---------------------------------------------------------------------------
# record-claim
# ---------------------------------------------------------------------------


def test_record_claim_writes_inbox_record(
    root: Path, artifact: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Stub the subprocess spawn so the test never actually launches a child.
    spawned: list[dict[str, Any]] = []

    def fake_spawn(**kwargs: Any) -> Any:
        spawned.append(kwargs)
        return types.SimpleNamespace(pid=12345)

    monkeypatch.setattr(exp030b_drive, "_spawn_shadow_subprocess", fake_spawn)

    rc = exp030b_drive.main(
        [
            "--action",
            "record-claim",
            "--kind",
            "daily-log-claim",
            "--artifact-path",
            str(artifact),
            "--excerpt",
            "Claim X",
            "--question",
            "Is claim X grounded?",
            "--verdict",
            "grounded",
            "--reason",
            "Source S directly supports it.",
            "--confidence",
            "0.85",
            "--model",
            "claude-opus-4-7",
            "--session-id",
            "deadbeef-cafe-feed-face-c0ffeec0ffee",
        ]
    )
    assert rc == 0

    # exactly one inbox file landed in today's UTC date directory.
    inbox_root = root / "inbox"
    day_dirs = list(inbox_root.iterdir())
    assert len(day_dirs) == 1
    files = list(day_dirs[0].iterdir())
    assert len(files) == 1
    record = json.loads(files[0].read_text(encoding="utf-8"))

    # Schema (Claude inbox schema, docs/exp/EXP-030b-monitoring.md).
    assert record["trace_id"].startswith("ep4-")
    assert record["trace_id"] == files[0].stem
    assert record["kind"] == "daily-log-claim"
    assert record["workflow"] == "option-4-hybrid"
    assert "created_at" in record
    assert record["artifact"]["path"] == str(artifact)
    assert len(record["artifact"]["sha256"]) == 64  # hex sha256
    assert record["artifact"]["excerpt"] == "Claim X"
    assert record["question"] == "Is claim X grounded?"
    assert record["claude"] == {
        "verdict": "grounded",
        "reason": "Source S directly supports it.",
        "confidence": 0.85,
        "model": "claude-opus-4-7",
        "session_id": "deadbeef-cafe-feed-face-c0ffeec0ffee",
    }

    # Shadow runner was spawned exactly once with the right knobs.
    assert len(spawned) == 1
    assert spawned[0]["trace_id"] == record["trace_id"]
    assert spawned[0]["question"] == "Is claim X grounded?"
    assert spawned[0]["artifact_path"] == str(artifact)


def test_record_claim_triggers_shadow_subprocess(
    root: Path, artifact: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`_spawn_shadow_subprocess` must Popen the shadow-run subcommand
    with stdin closed, detached from the parent group, and never wait."""
    popen_calls: list[dict[str, Any]] = []

    class _FakeProc:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            popen_calls.append({"args": args, "kwargs": kwargs})
            self.pid = 9999

        # If the real implementation ever waits, the test will hang;
        # so we deliberately do NOT provide a `.wait()` that returns.
        def wait(self, timeout: float | None = None) -> int:
            raise AssertionError("record-claim must NOT wait on the shadow subprocess")

    monkeypatch.setattr(subprocess, "Popen", _FakeProc)

    rc = exp030b_drive.main(
        [
            "--action",
            "record-claim",
            "--kind",
            "qa-query",
            "--artifact-path",
            str(artifact),
            "--excerpt",
            "Q&A claim",
            "--question",
            "Where did SGLang phase 1 land?",
            "--verdict",
            "uncertain",
            "--reason",
            "Need to check the daily log.",
            "--confidence",
            "0.5",
            "--model",
            "claude-opus-4-7",
        ]
    )
    assert rc == 0
    assert len(popen_calls) == 1
    call = popen_calls[0]
    cmd = call["args"][0]
    # cmd must invoke this driver with --action shadow-run and the three
    # required positional flags.
    assert cmd[0] == sys.executable
    assert str(_SCRIPT_PATH) == cmd[1]
    assert "--action" in cmd
    assert "shadow-run" in cmd
    assert "--trace-id" in cmd
    assert "--question" in cmd
    assert "--artifact-path" in cmd
    # Fire-and-forget hygiene.
    assert call["kwargs"]["stdin"] == subprocess.DEVNULL
    assert call["kwargs"]["stdout"] == subprocess.DEVNULL
    assert call["kwargs"]["stderr"] == subprocess.DEVNULL
    assert call["kwargs"]["start_new_session"] is True
    # The env must carry the EXP030B_ROOT override so the child writes under
    # the test tree, not the production tree.
    assert call["kwargs"]["env"]["EXP030B_ROOT"] == str(root)


# ---------------------------------------------------------------------------
# shadow-run
# ---------------------------------------------------------------------------


def _patch_verifier(
    monkeypatch: pytest.MonkeyPatch, result: dict[str, Any]
) -> list[dict[str, Any]]:
    """Install a fake `lab.bodies.verifier.verify` that records its kwargs."""
    calls: list[dict[str, Any]] = []

    def fake_verify(**kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        return result

    fake_module = types.ModuleType("lab.bodies.verifier")
    fake_module.verify = fake_verify  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "lab.bodies.verifier", fake_module)
    return calls


def test_shadow_run_withholds_claude_fields(
    root: Path, artifact: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _patch_verifier(
        monkeypatch,
        {
            "verified_answer": "Claim X is supported.",
            "verified_citations": [],
            "deviation_signals": [],
            "verification_tool_calls": [],
            "stop": "end",
            "tokens_in": {"researcher": 100, "verifier": 50},
            "tokens_out": {"researcher": 40, "verifier": 20},
        },
    )

    rc = exp030b_drive.main(
        [
            "--action",
            "shadow-run",
            "--trace-id",
            "ep4-20260619T140000Z-aaaa",
            "--question",
            "Is claim X grounded?",
            "--artifact-path",
            str(artifact),
        ]
    )
    assert rc == 0

    # Exactly one verifier invocation.
    assert len(calls) == 1
    invoked_kwargs = calls[0]
    # Invariant 2: NO Claude fields reach the verifier.
    for forbidden in ("verdict", "reason", "confidence", "claude"):
        assert all(forbidden not in k for k in invoked_kwargs), (
            f"forbidden field surfaced in verifier kwargs: {invoked_kwargs}"
        )
    # The verifier sees ONLY a researcher_output dict — its keys must not
    # contain any Claude-side data either.
    ro = invoked_kwargs["researcher_output"]
    flat = json.dumps(ro)
    for forbidden in (
        '"verdict"',
        '"reason"',
        '"confidence"',
        '"claude"',
    ):
        assert forbidden not in flat, (
            f"Claude-side field leaked into researcher_output: {forbidden}"
        )


def test_shadow_run_writes_shadow_schema_exactly(
    root: Path, artifact: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_verifier(
        monkeypatch,
        {
            "verified_answer": "Claim X is supported by source S.",
            "verified_citations": ["https://example.com/s"],
            "deviation_signals": [],
            "verification_tool_calls": [],
            "stop": "end",
            "tokens_in": {"researcher": 111, "verifier": 22},
            "tokens_out": {"researcher": 33, "verifier": 44},
        },
    )
    trace_id = "ep4-20260619T140000Z-bbbb"
    rc = exp030b_drive.main(
        [
            "--action",
            "shadow-run",
            "--trace-id",
            trace_id,
            "--question",
            "Q?",
            "--artifact-path",
            str(artifact),
        ]
    )
    assert rc == 0

    # File landed under shadow/<date>/<trace_id>.json
    shadow_root = root / "shadow"
    day_dirs = list(shadow_root.iterdir())
    assert len(day_dirs) == 1
    files = list(day_dirs[0].iterdir())
    assert len(files) == 1
    assert files[0].name == f"{trace_id}.json"
    rec = json.loads(files[0].read_text(encoding="utf-8"))

    # Schema fields (per docs/exp/EXP-030b-monitoring.md Shadow schema).
    assert rec["trace_id"] == trace_id
    assert "created_at" in rec
    v4 = rec["v4"]
    assert v4["verdict"] in exp030b_drive.VERDICTS
    assert isinstance(v4["reason"], str)
    assert v4["seed"] == exp030b_drive._deterministic_seed(trace_id)
    assert v4["tokens_in_researcher"] == 111
    assert v4["tokens_in_verifier"] == 22
    assert v4["tokens_out_researcher"] == 33
    assert v4["tokens_out_verifier"] == 44
    # Provenance fix (2026-07-10): the pinned verifier model is recorded (no
    # config.yaml in the test tree -> the pre-registered default), and cost is
    # computed from tokens + the price table instead of the historical `None`.
    assert v4["model_verifier"] == exp030b_drive.PINNED_MODEL_DEFAULT
    assert isinstance(v4["cost_usd"], float)
    assert v4["cost_usd"] > 0.0
    assert v4["verified_answer"] == "Claim X is supported by source S."
    assert isinstance(v4["wall_clock_s"], float)
    # The structural audit must be intact.
    assert rec["shadow_run_meta"] == {
        "blind": True,
        "inputs_seen": ["question", "artifact"],
        "inputs_withheld": ["claude.verdict", "claude.reason", "claude.confidence"],
    }


def test_shadow_run_failure_writes_uncertain(
    root: Path, artifact: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """v4 invocation failure must NOT crash — write verdict='uncertain'."""

    def boom(**kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("provider 500")

    fake_module = types.ModuleType("lab.bodies.verifier")
    fake_module.verify = boom  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "lab.bodies.verifier", fake_module)

    trace_id = "ep4-20260619T140000Z-cccc"
    rc = exp030b_drive.main(
        [
            "--action",
            "shadow-run",
            "--trace-id",
            trace_id,
            "--question",
            "Q?",
            "--artifact-path",
            str(artifact),
        ]
    )
    assert rc == 0
    files = list((root / "shadow").rglob(f"{trace_id}.json"))
    assert len(files) == 1
    rec = json.loads(files[0].read_text(encoding="utf-8"))
    assert rec["v4"]["verdict"] == "uncertain"
    assert "shadow-run failure" in rec["v4"]["reason"]


# ---------------------------------------------------------------------------
# join-day
# ---------------------------------------------------------------------------


def _write_pair(root: Path, date: str, trace_id: str, *, claude: str, v4: str) -> None:
    inbox_dir = root / "inbox" / date
    shadow_dir = root / "shadow" / date
    inbox_dir.mkdir(parents=True, exist_ok=True)
    shadow_dir.mkdir(parents=True, exist_ok=True)
    (inbox_dir / f"{trace_id}.json").write_text(
        json.dumps(
            {
                "trace_id": trace_id,
                "kind": "qa-query",
                "workflow": "option-4-hybrid",
                "created_at": f"{date}T10:00:00Z",
                "artifact": {"path": "/x", "sha256": "0" * 64, "excerpt": "x"},
                "question": "Q?",
                "claude": {
                    "verdict": claude,
                    "reason": "r",
                    "confidence": 0.7,
                    "model": "claude-opus-4-7",
                    "session_id": "s",
                },
            }
        ),
        encoding="utf-8",
    )
    (shadow_dir / f"{trace_id}.json").write_text(
        json.dumps(
            {
                "trace_id": trace_id,
                "created_at": f"{date}T10:00:05Z",
                "v4": {
                    "verdict": v4,
                    "reason": "r",
                    "model_researcher": "m",
                    "model_verifier": "m",
                    "seed": 42,
                    "verifier_git_sha": "",
                    "tokens_in_researcher": 1,
                    "tokens_out_researcher": 1,
                    "tokens_in_verifier": 1,
                    "tokens_out_verifier": 1,
                    "cost_usd": None,
                    "wall_clock_s": 0.1,
                },
                "shadow_run_meta": {
                    "blind": True,
                    "inputs_seen": ["question", "artifact"],
                    "inputs_withheld": [
                        "claude.verdict",
                        "claude.reason",
                        "claude.confidence",
                    ],
                },
            }
        ),
        encoding="utf-8",
    )


def test_join_day_atomic(root: Path) -> None:
    date = "2026-06-18"
    # Trace A: agreement; Trace B: disagreement.
    _write_pair(root, date, "ep4-A", claude="grounded", v4="grounded")
    _write_pair(root, date, "ep4-B", claude="grounded", v4="ungrounded")

    rc = exp030b_drive.main(["--action", "join-day", "--date", date])
    assert rc == 0

    processed_dir = root / "processed" / date
    files = sorted(p.name for p in processed_dir.iterdir())
    assert files == ["ep4-A.json", "ep4-B.json"]

    rec_a = json.loads((processed_dir / "ep4-A.json").read_text(encoding="utf-8"))
    rec_b = json.loads((processed_dir / "ep4-B.json").read_text(encoding="utf-8"))
    assert rec_a["paired_agreement"] is True
    assert rec_b["paired_agreement"] is False
    # Joined record carries both sides verbatim.
    assert rec_a["inbox"]["trace_id"] == "ep4-A"
    assert rec_a["shadow"]["trace_id"] == "ep4-A"

    # Source files were deleted after the atomic write.
    assert not (root / "inbox" / date / "ep4-A.json").exists()
    assert not (root / "shadow" / date / "ep4-A.json").exists()
    assert not (root / "inbox" / date / "ep4-B.json").exists()
    assert not (root / "shadow" / date / "ep4-B.json").exists()

    # Idempotent: re-running the join is a no-op (no sources -> nothing to do).
    rc2 = exp030b_drive.main(["--action", "join-day", "--date", date])
    assert rc2 == 0
    files_after = sorted(p.name for p in processed_dir.iterdir())
    assert files_after == ["ep4-A.json", "ep4-B.json"]


def test_join_day_inbox_only_waits(root: Path) -> None:
    """Inbox without a shadow yet must be left in place for the next call."""
    date = "2026-06-18"
    inbox_dir = root / "inbox" / date
    inbox_dir.mkdir(parents=True, exist_ok=True)
    (inbox_dir / "ep4-pending.json").write_text(
        json.dumps({"trace_id": "ep4-pending", "claude": {"verdict": "grounded"}}),
        encoding="utf-8",
    )

    rc = exp030b_drive.main(["--action", "join-day", "--date", date])
    assert rc == 0
    # Source still present, no processed file written, no incidents row.
    assert (inbox_dir / "ep4-pending.json").exists()
    assert not (root / "processed" / date).exists() or not any(
        (root / "processed" / date).iterdir()
    )
    assert not (root / "incidents" / f"{date}.json").exists()


def test_join_day_orphan_shadow(root: Path) -> None:
    """Shadow without inbox -> incidents row + orphan deleted."""
    date = "2026-06-18"
    shadow_dir = root / "shadow" / date
    shadow_dir.mkdir(parents=True, exist_ok=True)
    (shadow_dir / "ep4-orphan.json").write_text(
        json.dumps({"trace_id": "ep4-orphan", "v4": {"verdict": "grounded"}}),
        encoding="utf-8",
    )

    rc = exp030b_drive.main(["--action", "join-day", "--date", date])
    assert rc == 0
    incidents_path = root / "incidents" / f"{date}.json"
    assert incidents_path.exists()
    rows = json.loads(incidents_path.read_text(encoding="utf-8"))
    assert isinstance(rows, list)
    assert len(rows) == 1
    assert rows[0]["trace_id"] == "ep4-orphan"
    assert "orphan" in rows[0]["kind"]
    # The orphan shadow file was deleted.
    assert not (shadow_dir / "ep4-orphan.json").exists()


# ---------------------------------------------------------------------------
# helpers — trace_id + deterministic seed
# ---------------------------------------------------------------------------


def test_trace_id_shape() -> None:
    tid = exp030b_drive._new_trace_id()
    parts = tid.split("-")
    assert len(parts) == 3
    assert parts[0] == "ep4"
    # Middle part: YYYYMMDDTHHMMSSZ
    assert parts[1].endswith("Z")
    assert "T" in parts[1]
    # Suffix: 4 hex chars
    assert len(parts[2]) == 4
    int(parts[2], 16)  # valid hex


def test_deterministic_seed_is_stable() -> None:
    tid = "ep4-20260619T140000Z-aaaa"
    s1 = exp030b_drive._deterministic_seed(tid)
    s2 = exp030b_drive._deterministic_seed(tid)
    assert s1 == s2
    # Different trace -> different seed (overwhelmingly likely).
    s3 = exp030b_drive._deterministic_seed("ep4-20260619T140001Z-aaaa")
    assert s1 != s3
    # Inside int32-positive range.
    assert 0 <= s1 < 2**31


# ---------------------------------------------------------------------------
# provenance fix — pinned model, int-token shape, real classify reason
# ---------------------------------------------------------------------------


def _write_config(root: Path, **overrides: Any) -> None:
    cfg: dict[str, Any] = {
        "start_date": "2026-06-19",
        "end_date": "2026-07-10",
        "floor_tasks_per_day": 3,
        "v4_verifier_body": {"model_verifier": "minimax-m3-cloud"},
    }
    cfg.update(overrides)
    (root / "config.yaml").write_text(json.dumps(cfg), encoding="utf-8")


def test_shadow_run_passes_pinned_model_and_records_it(
    root: Path, artifact: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_config(root)
    calls = _patch_verifier(
        monkeypatch,
        {
            "verified_answer": "supported",
            "deviation_signals": [],
            "stop": "end",
            # verify() returns INT token totals — the historical scaffold only
            # handled a {researcher, verifier} dict and dropped ints to 0.
            "tokens_in": 500,
            "tokens_out": 100,
        },
    )
    rc = exp030b_drive.main(
        [
            "--action",
            "shadow-run",
            "--trace-id",
            "ep4-20260707T140000Z-dddd",
            "--question",
            "Q?",
            "--artifact-path",
            str(artifact),
        ]
    )
    assert rc == 0
    # The pinned model from config.yaml was passed to verify().
    assert calls[0]["model"] == "minimax-m3-cloud"

    rec = json.loads(next((root / "shadow").rglob("*.json")).read_text(encoding="utf-8"))
    v4 = rec["v4"]
    assert v4["model_verifier"] == "minimax-m3-cloud"
    # int-token shape is recorded on the verifier legs (researcher stays 0).
    assert v4["tokens_in_verifier"] == 500
    assert v4["tokens_out_verifier"] == 100
    assert v4["tokens_in_researcher"] == 0
    # cost is computed from the recorded tokens + minimax price table.
    assert isinstance(v4["cost_usd"], float)
    assert v4["cost_usd"] > 0.0


def test_classify_v4_verdict_writes_real_reason() -> None:
    # A load-bearing deviation -> ungrounded, reason names the signal (NOT the
    # echoed answer surface the historical scaffold wrote).
    verdict, reason = exp030b_drive._classify_v4_verdict(
        {
            "verified_answer": "Question: X\n\nArtifact: ...",
            "deviation_signals": [{"reason": "min_output_gate_fired"}],
            "stop": "stop",
        }
    )
    assert verdict == "ungrounded"
    assert "min_output_gate_fired" in reason
    assert "Question: X" not in reason  # the answer surface must NOT be the reason

    # No load-bearing deviation -> grounded.
    verdict2, reason2 = exp030b_drive._classify_v4_verdict(
        {"verified_answer": "ok", "deviation_signals": [], "stop": "end"}
    )
    assert verdict2 == "grounded"
    assert "no deviation signals" in reason2

    # Empty surface -> uncertain.
    verdict3, _ = exp030b_drive._classify_v4_verdict({"verified_answer": ""})
    assert verdict3 == "uncertain"


# ---------------------------------------------------------------------------
# daily-eval
# ---------------------------------------------------------------------------


def test_daily_eval_scores_and_writes_results(root: Path) -> None:
    _write_config(root)
    date = "2026-06-22"
    _write_pair(root, date, "ep4-A", claude="grounded", v4="grounded")
    _write_pair(root, date, "ep4-B", claude="grounded", v4="ungrounded")

    rc = exp030b_drive.main(["--action", "daily-eval", "--date", date, "--keep-sources"])
    assert rc == 0

    res = json.loads((root / "eval-results" / f"{date}.json").read_text(encoding="utf-8"))
    assert res["n_cells"] == 2
    # _write_pair uses model_verifier="m" != pinned -> pin never OK (mirrors the
    # historical off-protocol shadow arm).
    assert res["provenance"]["model_pin_ok_cells"] == 0
    # Agreement: 1 of 2 (ep4-A agrees, ep4-B disagrees).
    assert res["metrics"]["paired_agreement"]["rate"] == 0.5
    # Gold-rubric LLM-judge metrics are reported unavailable, not fabricated.
    assert res["metrics"]["llm_judge_research_grounded"]["status"] == "unavailable"
    # --keep-sources preserved the raw capture.
    assert (root / "inbox" / date / "ep4-A.json").exists()
    assert (root / "processed" / date / "ep4-A.json").exists()


# ---------------------------------------------------------------------------
# gold-rubric capture + evaluable gates (ADR-060)
# ---------------------------------------------------------------------------


def test_record_claim_captures_gold_rubric(
    root: Path, artifact: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The three optional rubric flags land as a `rubric` block, cleaned +
    de-duplicated, on the inbox record."""
    monkeypatch.setattr(
        exp030b_drive,
        "_spawn_shadow_subprocess",
        lambda **kw: types.SimpleNamespace(pid=1),
    )
    rc = exp030b_drive.main(
        [
            "--action", "record-claim",
            "--kind", "qa-query",
            "--artifact-path", str(artifact),
            "--excerpt", "x",
            "--question", "Where did SGLang phase 1 land?",
            "--verdict", "grounded",
            "--reason", "r",
            "--confidence", "0.8",
            "--model", "claude-opus-4-7",
            "--answer-substring", "SGLang",
            "--answer-substring", "phase 1",
            "--answer-substring", "SGLang",  # duplicate collapses
            "--required-citation-domain", "docs.sglang.ai",
            "--forbidden-invention", "  vLLM  ",  # stripped
        ]
    )  # fmt: skip
    assert rc == 0
    record = json.loads(next((root / "inbox").rglob("*.json")).read_text(encoding="utf-8"))
    assert record["rubric"] == {
        "answer_substrings": ["SGLang", "phase 1"],
        "required_citation_domains": ["docs.sglang.ai"],
        "forbidden_inventions": ["vLLM"],
    }


def test_record_claim_omits_rubric_when_absent(
    root: Path, artifact: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No rubric flags -> no `rubric` key (the honest no-rubric path)."""
    monkeypatch.setattr(
        exp030b_drive,
        "_spawn_shadow_subprocess",
        lambda **kw: types.SimpleNamespace(pid=1),
    )
    rc = exp030b_drive.main(
        [
            "--action", "record-claim",
            "--kind", "qa-query",
            "--artifact-path", str(artifact),
            "--excerpt", "x",
            "--question", "Q?",
            "--verdict", "grounded",
            "--reason", "r",
            "--confidence", "0.8",
            "--model", "claude-opus-4-7",
        ]
    )  # fmt: skip
    assert rc == 0
    record = json.loads(next((root / "inbox").rglob("*.json")).read_text(encoding="utf-8"))
    assert "rubric" not in record


def test_score_rubric_deterministic_matches() -> None:
    inbox = {
        "rubric": {
            "answer_substrings": ["SGLang", "phase 1"],
            "required_citation_domains": ["docs.sglang.ai"],
            "forbidden_inventions": ["vLLM"],
        }
    }
    # Surface hits both substrings + the domain, no forbidden term (case-insensitive).
    clean = exp030b_drive._score_rubric(inbox, "sglang Phase 1 landed per docs.SGLang.ai")
    assert clean is not None
    assert clean["answer_substring_coverage"] == 1.0
    assert clean["answer_substrings_all_present"] is True
    assert clean["required_citation_domains_coverage"] == 1.0
    assert clean["forbidden_invention_clean"] == 1.0

    # Partial: one substring missing, forbidden term present, domain absent.
    bad = exp030b_drive._score_rubric(inbox, "we shipped vLLM, no phase 1")
    assert bad is not None
    assert bad["answer_substring_coverage"] == 0.5
    assert bad["answer_substrings_all_present"] is False
    assert bad["answer_substrings_missing"] == ["SGLang"]
    assert bad["required_citation_domains_coverage"] == 0.0
    assert bad["forbidden_invention_clean"] == 0.0
    assert bad["forbidden_inventions_hits"] == ["vLLM"]

    # No rubric block -> None (honest no-rubric path).
    assert exp030b_drive._score_rubric({}, "anything") is None
    assert exp030b_drive._score_rubric({"rubric": {}}, "anything") is None


def _write_rubric_pair(
    root: Path,
    date: str,
    trace_id: str,
    *,
    answer: str,
    rubric: dict[str, list[str]] | None,
) -> None:
    """A joinable pair whose v4 answer surface is `answer` and whose inbox
    record optionally carries `rubric`."""
    inbox_dir = root / "inbox" / date
    shadow_dir = root / "shadow" / date
    inbox_dir.mkdir(parents=True, exist_ok=True)
    shadow_dir.mkdir(parents=True, exist_ok=True)
    inbox: dict[str, Any] = {
        "trace_id": trace_id,
        "kind": "qa-query",
        "workflow": "option-4-hybrid",
        "created_at": f"{date}T10:00:00Z",
        "artifact": {"path": "/x", "sha256": "0" * 64, "excerpt": "x"},
        "question": "Q?",
        "claude": {
            "verdict": "grounded",
            "reason": "r",
            "confidence": 0.7,
            "model": "c",
            "session_id": "s",
        },
    }
    if rubric is not None:
        inbox["rubric"] = rubric
    (inbox_dir / f"{trace_id}.json").write_text(json.dumps(inbox), encoding="utf-8")
    (shadow_dir / f"{trace_id}.json").write_text(
        json.dumps(
            {
                "trace_id": trace_id,
                "created_at": f"{date}T10:00:05Z",
                "v4": {
                    "verdict": "grounded",
                    "reason": "note",
                    "verified_answer": answer,
                    "model_verifier": "minimax-m3-cloud",
                    "tokens_in_verifier": 1,
                    "tokens_out_verifier": 1,
                    "cost_usd": None,
                },
                "shadow_run_meta": {"blind": True, "inputs_seen": ["question", "artifact"]},
            }
        ),
        encoding="utf-8",
    )


def test_daily_eval_evaluates_gold_rubric_gates(root: Path) -> None:
    _write_config(root)
    date = "2026-07-14"
    # Cell A: full rubric, answer satisfies all three.
    _write_rubric_pair(
        root,
        date,
        "ep4-A",
        answer="SGLang phase 1 landed; see docs.sglang.ai",
        rubric={
            "answer_substrings": ["SGLang", "phase 1"],
            "required_citation_domains": ["docs.sglang.ai"],
            "forbidden_inventions": ["vLLM"],
        },
    )
    # Cell B: subset rubric (no domains), answer misses substring + hits forbidden.
    _write_rubric_pair(
        root,
        date,
        "ep4-B",
        answer="we actually used vLLM instead",
        rubric={"answer_substrings": ["SGLang"], "forbidden_inventions": ["vLLM"]},
    )

    rc = exp030b_drive.main(["--action", "daily-eval", "--date", date, "--keep-sources"])
    assert rc == 0
    res = json.loads((root / "eval-results" / f"{date}.json").read_text(encoding="utf-8"))
    assert res["n_cells"] == 2
    assert res["n_rubric_cells"] == 2
    m = res["metrics"]

    grounded = m["llm_judge_research_grounded"]
    assert grounded["status"] == "evaluable"
    assert grounded["method"] == "gold-rubric-deterministic"
    assert grounded["n"] == 2  # both cells carry answer_substrings
    assert grounded["mean"] == 0.5  # A=1.0, B=0.0
    assert grounded["all_present_rate"] == 0.5

    citation = m["citation_url_check"]
    assert citation["status"] == "evaluable"
    assert citation["n"] == 1  # only A carries required_citation_domains
    assert citation["mean"] == 1.0

    quality = m["llm_judge_quality"]
    assert quality["status"] == "evaluable"
    assert quality["n"] == 2
    assert quality["mean"] == 0.5  # A clean, B hit


def test_daily_eval_gates_unavailable_without_rubric(root: Path) -> None:
    """A day whose cells carry no rubric keeps every gold-rubric gate on the
    honest `unavailable` path."""
    _write_config(root)
    date = "2026-07-15"
    _write_rubric_pair(root, date, "ep4-N", answer="some answer", rubric=None)
    rc = exp030b_drive.main(["--action", "daily-eval", "--date", date, "--keep-sources"])
    assert rc == 0
    res = json.loads((root / "eval-results" / f"{date}.json").read_text(encoding="utf-8"))
    assert res["n_rubric_cells"] == 0
    m = res["metrics"]
    assert m["llm_judge_research_grounded"]["status"] == "unavailable"
    assert m["citation_url_check"]["status"] == "unavailable"
    assert m["llm_judge_quality"]["status"] == "unavailable"


# ---------------------------------------------------------------------------
# weekly-review
# ---------------------------------------------------------------------------


def test_weekly_review_aggregates_and_gates(root: Path) -> None:
    _write_config(root)
    # Two days in week 1 (starts 2026-06-19).
    for date in ("2026-06-19", "2026-06-20"):
        _write_pair(root, date, f"ep4-{date}-A", claude="grounded", v4="ungrounded")
        exp030b_drive.main(["--action", "daily-eval", "--date", date, "--keep-sources"])

    rc = exp030b_drive.main(["--action", "weekly-review", "--week", "1"])
    assert rc == 0

    summary = json.loads((root / "weekly" / "week-1.json").read_text(encoding="utf-8"))
    assert summary["n_cells"] == 2
    gates = summary["gates"]
    # `_write_pair` uses model "m" (pin broken) + no rubric: H6 is
    # computable-but-invalid, H1/H3 have no gold-rubric signal.
    assert gates["H6_shadow_agreement"]["status"] == "reportable-invalid"
    assert gates["H1_research_grounded"]["status"] == "unavailable"
    assert gates["H3_no_regression"]["status"] == "unavailable"
    # H8 is refuted by the model-pin provenance breach.
    assert gates["H8_protocol_integrity"]["status"] == "refuted-by-provenance"
    assert summary["gold_rubric_arm"]["n_rubric_cells"] == 0
    # Frozen-seed + contamination arms were not run (no live sweep output).
    assert summary["frozen_seed_arm"]["status"] == "not-run"
    # The human-readable markdown was written too.
    assert (root / "weekly" / "week-1.md").is_file()


def test_weekly_review_evaluates_gold_rubric_when_pinned(root: Path) -> None:
    """With rubric cells on the pinned model, H1/H3 are evaluable, and H6/H8
    read the enforced provenance (pass) rather than the run-1 invalid/refuted
    language."""
    _write_config(root)
    _write_rubric_pair(
        root,
        "2026-06-19",
        "ep4-A",
        answer="SGLang phase 1 landed; see docs.sglang.ai",
        rubric={
            "answer_substrings": ["SGLang", "phase 1"],
            "required_citation_domains": ["docs.sglang.ai"],
            "forbidden_inventions": ["vLLM"],
        },
    )
    _write_rubric_pair(
        root,
        "2026-06-20",
        "ep4-B",
        answer="SGLang phase 1 confirmed",
        rubric={"answer_substrings": ["SGLang", "phase 1"], "forbidden_inventions": ["vLLM"]},
    )
    for date in ("2026-06-19", "2026-06-20"):
        exp030b_drive.main(["--action", "daily-eval", "--date", date, "--keep-sources"])

    rc = exp030b_drive.main(["--action", "weekly-review", "--week", "1"])
    assert rc == 0
    summary = json.loads((root / "weekly" / "week-1.json").read_text(encoding="utf-8"))
    gates = summary["gates"]

    h1 = gates["H1_research_grounded"]
    assert h1["status"] == "pass"
    assert h1["value"] == 1.0
    assert h1["n"] == 2
    assert h1["method"] == "gold-rubric-deterministic"

    h3 = gates["H3_no_regression"]
    assert h3["status"] == "pass"
    assert set(h3["sub_metrics"]) == {"research_grounded", "quality", "not_empty"}

    # Provenance is enforced (pinned model on both cells) -> H8 pass, H6 valid.
    assert gates["H8_protocol_integrity"]["status"] == "pass"
    assert gates["H6_shadow_agreement"]["status"] == "pass"
    assert gates["H6_shadow_agreement"]["value"] == 1.0

    # H4 stays unavailable but with the refreshed (non-stale) reason.
    assert gates["H4_note_overshadowed"]["status"] == "unavailable"
    assert "attribution labeler" in gates["H4_note_overshadowed"]["detail"]

    gra = summary["gold_rubric_arm"]
    assert gra["n_rubric_cells"] == 2
    assert gra["research_grounded"]["mean"] == 1.0
    assert gra["quality"]["mean"] == 1.0
    md = (root / "weekly" / "week-1.md").read_text(encoding="utf-8")
    assert "Gold-rubric arm" in md


def test_weekly_review_unavailable_without_rubric_but_pin_ok(root: Path) -> None:
    """Pinned model, no rubric: H1/H3 stay unavailable, but H8/H6 report from the
    enforced provenance (pass), independent of the gold rubric."""
    _write_config(root)
    _write_rubric_pair(root, "2026-06-19", "ep4-N", answer="an answer", rubric=None)
    exp030b_drive.main(["--action", "daily-eval", "--date", "2026-06-19", "--keep-sources"])

    rc = exp030b_drive.main(["--action", "weekly-review", "--week", "1"])
    assert rc == 0
    gates = json.loads((root / "weekly" / "week-1.json").read_text(encoding="utf-8"))["gates"]
    assert gates["H1_research_grounded"]["status"] == "unavailable"
    assert gates["H3_no_regression"]["status"] == "unavailable"
    assert gates["H8_protocol_integrity"]["status"] == "pass"
    assert gates["H6_shadow_agreement"]["status"] == "pass"


# ---------------------------------------------------------------------------
# abort-check
# ---------------------------------------------------------------------------


def test_abort_check_fires_on_consecutive_zero_days(root: Path) -> None:
    _write_config(root)
    # Tasks on 06-19 and 06-20, then a 3-day zero gap (21/22/23), then 06-24.
    for date in ("2026-06-19", "2026-06-20", "2026-06-24"):
        inbox_dir = root / "inbox" / date
        inbox_dir.mkdir(parents=True, exist_ok=True)
        (inbox_dir / "ep4-x.json").write_text(json.dumps({"trace_id": "ep4-x"}), "utf-8")

    rc = exp030b_drive.main(["--action", "abort-check", "--as-of", "2026-06-24"])
    # Non-zero exit signals the abort fired.
    assert rc == 1
    assert (root / "ABORT.md").is_file()
    note = (root / "ABORT.md").read_text(encoding="utf-8")
    assert "consecutive" in note


def test_abort_check_clean_when_dense(root: Path) -> None:
    _write_config(root)
    for i in range(4):
        date = f"2026-06-{19 + i}"
        inbox_dir = root / "inbox" / date
        inbox_dir.mkdir(parents=True, exist_ok=True)
        for j in range(3):  # meets the 3/day floor, no gaps
            (inbox_dir / f"ep4-{j}.json").write_text(json.dumps({"trace_id": f"ep4-{j}"}), "utf-8")
    rc = exp030b_drive.main(["--action", "abort-check", "--as-of", "2026-06-22"])
    assert rc == 0
    assert not (root / "ABORT.md").exists()
