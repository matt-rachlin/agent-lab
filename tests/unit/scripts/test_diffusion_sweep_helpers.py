"""Unit tests for the shared diffusion-sweep helpers — CPU-only, no GPU/subprocess.

Exercises the pure logic in ``scripts/_diffusion_sweep.py``: bootstrap CIs, pass^k,
pooled SD, prompt hashing, ``.env`` parsing, config validation, and the worker-stdout
parser (fed a canned ``RESULT:`` line, no real subprocess).
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"


def _load() -> ModuleType:
    sys.path.insert(0, str(_SCRIPTS))
    spec = importlib.util.spec_from_file_location(
        "_diffusion_sweep", _SCRIPTS / "_diffusion_sweep.py"
    )
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_diffusion_sweep"] = mod
    spec.loader.exec_module(mod)
    return mod


ds = _load()


def test_pass_hat_k() -> None:
    assert ds.pass_hat_k(4, 8, 1) == pytest.approx(0.5)
    assert ds.pass_hat_k(8, 8, 8) == pytest.approx(1.0)
    assert ds.pass_hat_k(3, 8, 4) == 0.0
    assert ds.pass_hat_k(4, 8, 2) == pytest.approx(6 / 28)


def test_mean_ci_brackets_point() -> None:
    ci = ds.mean_ci([1.0, 1.0, 1.0, 1.0], n_boot=200, seed=1)
    assert ci["point"] == pytest.approx(1.0)
    assert ci["lo"] == pytest.approx(1.0)
    assert ci["hi"] == pytest.approx(1.0)
    assert ci["n"] == 4
    empty = ds.mean_ci([], n_boot=10)
    assert empty["point"] is None


def test_cluster_mean_ci_weights_clusters_equally() -> None:
    # cluster A has 3 samples all 0, cluster B has 1 sample at 1 → grand mean 0.5
    clusters = {"a": [0.0, 0.0, 0.0], "b": [1.0]}
    ci = ds.cluster_mean_ci(clusters, n_boot=500, seed=2)
    assert ci["point"] == pytest.approx(0.5)
    assert ci["n_clusters"] == 2


def test_paired_delta_ci_positive_shift() -> None:
    a = {p: [1.0] for p in ("p1", "p2", "p3", "p4")}
    b = {p: [0.0] for p in ("p1", "p2", "p3", "p4")}
    d = ds.paired_delta_ci(a, b, n_boot=500, seed=3)
    assert d["point"] == pytest.approx(1.0)
    assert d["lo"] == pytest.approx(1.0)  # constant delta → tight CI


def test_pooled_sd_matches_hand_value() -> None:
    # two samples with equal variance 1.0 → pooled sd 1.0
    a = [0.0, 2.0]  # var = 2.0
    b = [10.0, 12.0]  # var = 2.0
    assert ds.pooled_sd(a, b) == pytest.approx(2.0**0.5)
    assert ds.pooled_sd([1.0], [2.0]) == 0.0  # too few → 0


def test_prompt_hash_stable_sha1() -> None:
    import hashlib

    p = "a photo of a red bicycle"
    assert ds.prompt_hash(p) == hashlib.sha1(p.encode(), usedforsecurity=False).hexdigest()


def test_load_dotenv(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text('FOO=bar\n# comment\nBAZ="q u x"\nEMPTY=\n', encoding="utf-8")
    parsed = ds.load_dotenv(env)
    assert parsed["FOO"] == "bar"
    assert parsed["BAZ"] == "q u x"
    assert parsed["EMPTY"] == ""
    assert ds.load_dotenv(tmp_path / "missing.env") == {}


def test_load_sweep_config_requires_slug(tmp_path: Path) -> None:
    good = tmp_path / "good.yaml"
    good.write_text("experiment:\n  slug: EXP-XXX\nmodels: [a]\n", encoding="utf-8")
    cfg = ds.load_sweep_config(good)
    assert cfg["experiment"]["slug"] == "EXP-XXX"
    bad = tmp_path / "bad.yaml"
    bad.write_text("models: [a]\n", encoding="utf-8")
    with pytest.raises(ValueError, match="slug"):
        ds.load_sweep_config(bad)


def test_parse_worker_stdout_reads_last_result_line() -> None:
    from lab.diffusion.request import GenerationResult, JobState

    payload = GenerationResult(
        job_id="j1", status=JobState.SUCCEEDED, model_id="m", seeds=[0], artifact_shas=["deadbeef"]
    ).model_dump_json()
    stdout = f"loading model\nsome log\nRESULT:{payload}\n"
    parsed = ds._parse_worker_stdout(stdout)
    assert parsed is not None
    assert parsed.status is JobState.SUCCEEDED
    assert parsed.artifact_shas == ["deadbeef"]
    assert ds._parse_worker_stdout("no result here") is None


# --- seed batching ---------------------------------------------------------


def _result(**kw: object) -> object:
    from lab.diffusion.request import GenerationResult, JobState

    base: dict[str, object] = {"job_id": "j1", "status": JobState.SUCCEEDED, "model_id": "m"}
    base.update(kw)
    return GenerationResult(**base)  # type: ignore[arg-type]


def test_align_seed_shas_prefers_worker_per_seed_list() -> None:
    """per_seed_shas is index-aligned with seeds — it wins over the compacted list."""
    res = _result(
        seeds=[10, 11, 12],
        artifact_shas=["a", "c"],  # compacted: seed 11 was dropped
        per_seed_shas=["a", None, "c"],
    )
    assert ds._align_seed_shas(res, [10, 11, 12]) == ["a", None, "c"]


def test_align_seed_shas_falls_back_to_positional_when_lengths_match() -> None:
    """An older worker reports no per_seed_shas; equal lengths make position safe."""
    res = _result(seeds=[10, 11], artifact_shas=["a", "b"])
    assert ds._align_seed_shas(res, [10, 11]) == ["a", "b"]


def test_align_seed_shas_refuses_to_guess_on_a_compacted_mismatch() -> None:
    """A compacted sha list of the wrong length must NOT be positionally attributed.

    Attributing "b" to seed 11 when it may belong to seed 12 would silently corrupt
    the seed→image mapping the whole EXP rests on. Give up (all None → failed cells)
    rather than record a wrong pairing.
    """
    res = _result(seeds=[10, 11, 12], artifact_shas=["a", "b"])  # which seed dropped?
    assert ds._align_seed_shas(res, [10, 11, 12]) == [None, None, None]


def test_block_outcome_s_per_image_batched_amortizes_the_load() -> None:
    block = ds.BlockOutcome(
        status="succeeded",
        model_id="z-image-turbo",
        seeds=[0, 1, 2, 3, 4, 5, 6, 7],
        results=[ds.SeedResult(seed=s, sha=f"s{s}", generate_s=8.0) for s in range(8)],
        wall_s=160.0,
    )
    assert block.n_seeds == 8
    assert block.s_per_image_batched == pytest.approx(20.0)  # 160 / 8
    # The load-excluded truth rides alongside; the gap is the amortized load.
    assert block.results[0].generate_s == pytest.approx(8.0)


def test_block_outcome_s_per_image_batched_handles_empty_seeds() -> None:
    block = ds.BlockOutcome(status="failed", model_id="m", seeds=[], wall_s=5.0)
    assert block.s_per_image_batched == pytest.approx(5.0)  # no div-by-zero


def test_block_outcome_by_seed_lookup() -> None:
    block = ds.BlockOutcome(
        status="succeeded",
        model_id="m",
        seeds=[3, 7],
        results=[ds.SeedResult(seed=3, sha="a"), ds.SeedResult(seed=7, sha="b")],
    )
    assert block.by_seed(7) is not None
    assert block.by_seed(7).sha == "b"  # type: ignore[union-attr]
    assert block.by_seed(99) is None


def test_seed_result_ok_requires_both_sha_and_path() -> None:
    assert not ds.SeedResult(seed=0).ok
    assert not ds.SeedResult(seed=0, sha="a").ok  # sha without a resolved path
    assert ds.SeedResult(seed=0, sha="a", image_path=Path("/tmp/a.png")).ok


def test_default_block_timeout_matches_legacy_flat_budget_at_one_seed() -> None:
    assert ds.default_block_timeout_s(1) == pytest.approx(1800.0)  # the old flat value
    assert ds.default_block_timeout_s(8) > ds.default_block_timeout_s(1)
    assert ds.default_block_timeout_s(16) > ds.default_block_timeout_s(8)


def test_run_worker_multiseed_rejects_empty_seeds() -> None:
    with pytest.raises(ValueError, match="at least one seed"):
        ds.run_worker_multiseed(prompt="p", model_id="m", seeds=[])


# --- score_block: the batched scoring protocol ------------------------------
#
# One process per (metric, block) instead of one per (image, metric) — the fix for
# scoring being half the EXP-080 wall-clock. These pin the wire contract (ids round-trip,
# per-item vs process-level failure) with a faked subprocess; no scorer is loaded.


def _items(n: int = 3) -> list[object]:
    return [
        ds.ScoreItem(id=str(s), image_path=Path(f"/tmp/x{s}.png"), prompt="a red bicycle")
        for s in range(n)
    ]


def _fake_run(
    monkeypatch: pytest.MonkeyPatch,
    *,
    stdout: str = "",
    stderr: str = "",
    rc: int = 0,
    capture: dict[str, object] | None = None,
) -> None:
    """Replace ``subprocess.run`` with a canned scorer response."""
    import subprocess

    class _Proc:
        returncode = rc

        def __init__(self) -> None:
            self.stdout = stdout
            self.stderr = stderr

    def _run(cmd: list[str], **kw: object) -> object:
        if capture is not None:
            capture["cmd"] = cmd
            capture.update(kw)
        return _Proc()

    monkeypatch.setattr(subprocess, "run", _run)


def _line(id_: str, value: float, metric: str = "vqascore") -> str:
    import json

    return json.dumps(
        {"id": id_, "metric": metric, "version": "v1", "axis": "alignment", "value": value}
    )


def test_score_block_round_trips_ids_to_scores(monkeypatch: pytest.MonkeyPatch) -> None:
    """Scores are re-attributed by id — never by output order."""
    # Deliberately out of order: id matching must not depend on the emission order.
    stdout = "\n".join([_line("2", 0.3), _line("0", 0.9), _line("1", 0.5)]) + "\n"
    _fake_run(monkeypatch, stdout=stdout)
    out = ds.score_block(metric="vqascore", items=_items(3), env={})
    assert set(out.scores) == {"0", "1", "2"}
    assert out.scores["0"].value == pytest.approx(0.9)
    assert out.scores["1"].value == pytest.approx(0.5)
    assert out.scores["2"].value == pytest.approx(0.3)
    assert out.scores["0"].metric == "vqascore"
    assert out.scores["0"].version == "v1"
    assert out.scores["0"].axis == "alignment"
    assert not out.errors


def test_score_block_sends_manifest_on_stdin_under_a_memory_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The manifest rides stdin, and the process is memory-capped (MANDATORY).

    An uncapped model-load subprocess has OOM-killed this box; ``capped_argv`` is not
    optional decoration.
    """
    import json
    import shutil

    cap: dict[str, object] = {}
    _fake_run(monkeypatch, stdout=_line("0", 0.9) + "\n", capture=cap)
    ds.score_block(metric="vqascore", items=_items(1), env={})

    cmd = cap["cmd"]
    assert isinstance(cmd, list)
    assert "--batch-json" in cmd
    assert cmd[cmd.index("--batch-json") + 1] == "-"
    assert "lab.eval.scorers.diffusion" in cmd
    manifest = json.loads(str(cap["input"]))
    assert manifest == [{"id": "0", "image": "/tmp/x0.png", "prompt": "a red bicycle"}]
    if shutil.which("systemd-run"):  # the cap is applied wherever systemd-run exists
        assert any(str(a).startswith("MemoryMax=") for a in cmd)


def test_score_block_per_item_error_costs_only_that_item(monkeypatch: pytest.MonkeyPatch) -> None:
    """One unreadable image must not cost its block-mates their scores."""
    import json

    stdout = "\n".join(
        [
            _line("0", 0.9),
            json.dumps({"id": "1", "error": "OSError: truncated file"}),
            _line("2", 0.4),
        ]
    )
    _fake_run(monkeypatch, stdout=stdout)
    out = ds.score_block(metric="vqascore", items=_items(3), env={})
    assert set(out.scores) == {"0", "2"}
    assert "truncated file" in out.errors["1"]


def test_score_block_missing_line_becomes_an_error_not_a_dropped_item(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An item the scorer never mentioned is recorded as failed, never silently lost."""
    _fake_run(monkeypatch, stdout="\n".join([_line("0", 0.9), _line("2", 0.4)]))
    out = ds.score_block(metric="vqascore", items=_items(3), env={})
    assert set(out.scores) == {"0", "2"}
    assert "1" in out.errors  # the un-mentioned item is accounted for
    assert set(out.scores) | set(out.errors) == {"0", "1", "2"}  # every item accounted for


def test_score_block_process_failure_raises_scorer_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """A dead process raises — the caller degrades every cell in the block."""
    _fake_run(monkeypatch, rc=1, stderr="CUDA out of memory")
    with pytest.raises(ds.ScorerError, match="CUDA out of memory"):
        ds.score_block(metric="vqascore", items=_items(3), env={})


def test_score_block_no_output_at_all_raises_scorer_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """rc=0 but zero scores is a process-level failure, not 3 silent per-item errors."""
    _fake_run(monkeypatch, stdout="Loading checkpoint shards...\n", stderr="")
    with pytest.raises(ds.ScorerError, match="no scores for any image"):
        ds.score_block(metric="vqascore", items=_items(3), env={})


def test_score_block_timeout_raises_scorer_error(monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess

    def _run(cmd: list[str], **kw: object) -> object:
        raise subprocess.TimeoutExpired(cmd, 1.0)

    monkeypatch.setattr(subprocess, "run", _run)
    with pytest.raises(ds.ScorerError, match="batch timeout"):
        ds.score_block(metric="vqascore", items=_items(3), env={})


def test_score_block_empty_items_spawns_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """A block whose seeds all failed generation must not launch a scorer at all."""
    import subprocess

    def _boom(*_a: object, **_kw: object) -> object:
        raise AssertionError("no subprocess should be spawned for an empty block")

    monkeypatch.setattr(subprocess, "run", _boom)
    out = ds.score_block(metric="vqascore", items=[], env={})
    assert not out.scores
    assert not out.errors


def test_score_block_ignores_scorer_chatter_on_stdout(monkeypatch: pytest.MonkeyPatch) -> None:
    """Progress bars / HF warnings on stdout must not break the parse."""
    stdout = "\n".join(
        ["Loading checkpoint shards: 100%|####| 2/2", _line("0", 0.9), "some trailing note"]
    )
    _fake_run(monkeypatch, stdout=stdout)
    out = ds.score_block(metric="vqascore", items=_items(1), env={})
    assert out.scores["0"].value == pytest.approx(0.9)


def test_default_score_timeout_grows_with_batch_size() -> None:
    assert ds.default_score_timeout_s(1) == pytest.approx(600.0)  # the old flat per-image budget
    assert ds.default_score_timeout_s(8) > ds.default_score_timeout_s(1)
    assert ds.default_score_timeout_s(32) > ds.default_score_timeout_s(8)


def test_score_block_reports_its_wall_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """The subprocess's wall-clock rides on the result — scoring cost is measurable."""
    _fake_run(monkeypatch, stdout=_line("0", 0.9) + "\n")
    out = ds.score_block(metric="vqascore", items=_items(1), env={})
    assert out.wall_s >= 0.0
    assert isinstance(out.wall_s, float)
