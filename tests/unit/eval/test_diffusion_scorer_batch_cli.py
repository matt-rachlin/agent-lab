"""Unit tests for the diffusion scorer subprocess entrypoint — CPU-only, no weights.

Pins the wire contract of ``python -m lab.eval.scorers.diffusion`` in BOTH modes:

* *single* — ``--metric/--image/--prompt``, one JSON object. Unchanged, and still the
  path ``lab.diffusion.media_worker``'s ``score`` op speaks; a regression here silently
  breaks the media body.
* *batch* — ``--batch-json``, one JSON line per item with its ``id`` echoed back, and
  **exactly ONE model load** for the whole batch (the property that took EXP-080 scoring
  from 5 model loads per image down to 5 per block).

A fake scorer is registered so nothing GPU-heavy is imported; the load is counted to
prove the batch really amortizes it.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, ClassVar

import pytest

from lab.eval.scorers.diffusion.__main__ import main
from lab.eval.scorers.diffusion.base import (
    _SCORERS,
    ImageInput,
    ImageScore,
    MetricAxis,
    PerImageScorer,
)


class _FakeScorer(PerImageScorer):
    """A torch-free stand-in: counts loads, scores by a deterministic path→value rule."""

    metric = "fake_metric"
    version = "fake-v1"
    axis = MetricAxis.ALIGNMENT

    #: Class-level so the count survives the entrypoint building its own instance.
    loads = 0
    #: Image stems whose `score` should raise (per-item failure isolation).
    fail_on: ClassVar[set[str]] = set()

    def load(self) -> None:
        type(self).loads += 1
        self._model = object()

    def score(self, image: ImageInput, prompt: str) -> ImageScore:
        self.ensure_loaded()
        name = Path(str(image)).stem
        if name in type(self).fail_on:
            raise OSError(f"cannot read {name}")
        # Value encodes the image AND the prompt, so cross-attribution is detectable.
        return ImageScore(
            metric=self.metric,
            version=self.version,
            axis=self.axis,
            value=float(len(name)) + 0.001 * len(prompt),
            extra={"image": name, "prompt": prompt},
        )


class _BatchingScorer(_FakeScorer):
    """A scorer with a REAL batched forward pass — the entrypoint must prefer it."""

    metric = "fake_batching_metric"
    batch_calls = 0

    def score_batch(self, images: Sequence[ImageInput], prompts: Sequence[str]) -> list[ImageScore]:
        type(self).batch_calls += 1
        self.ensure_loaded()
        return [self.score(i, p) for i, p in zip(images, prompts, strict=True)]


class _BrokenBatchScorer(_FakeScorer):
    """Its batched pass explodes; the entrypoint must fall back per-item, not re-load."""

    metric = "fake_broken_batch_metric"

    def score_batch(self, images: Sequence[ImageInput], prompts: Sequence[str]) -> list[ImageScore]:
        raise RuntimeError("batched forward pass exploded")


@pytest.fixture(autouse=True)
def _register_fakes() -> Iterator[None]:
    """Register the fakes for the test only — never leak into the real registry."""
    added = (_FakeScorer, _BatchingScorer, _BrokenBatchScorer)
    for cls in added:
        _SCORERS[cls.metric] = cls
        cls.loads = 0
        cls.fail_on = set()
    _BatchingScorer.batch_calls = 0
    try:
        yield
    finally:
        for cls in added:
            _SCORERS.pop(cls.metric, None)


def _manifest(tmp_path: Path, items: list[dict[str, Any]]) -> str:
    p = tmp_path / "batch.json"
    p.write_text(json.dumps(items), encoding="utf-8")
    return str(p)


def _lines(capsys: pytest.CaptureFixture[str]) -> list[dict[str, Any]]:
    out = capsys.readouterr().out
    return [json.loads(ln) for ln in out.splitlines() if ln.strip().startswith("{")]


def _items(n: int = 3) -> list[dict[str, Any]]:
    return [{"id": f"seed{i}", "image": f"/tmp/img{i}.png", "prompt": f"p{i}"} for i in range(n)]


# --- batch mode ------------------------------------------------------------


def test_batch_mode_round_trips_ids_to_scores(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Every item comes back with its id echoed and its OWN image's score."""
    rc = main(["--metric", "fake_metric", "--batch-json", _manifest(tmp_path, _items(3))])
    assert rc == 0
    rows = _lines(capsys)
    assert [r["id"] for r in rows] == ["seed0", "seed1", "seed2"]
    for i, row in enumerate(rows):
        assert row["metric"] == "fake_metric"
        assert row["version"] == "fake-v1"
        assert row["axis"] == "alignment"
        # Each row carries ITS OWN image + prompt — no cross-attribution in the batch.
        assert row["extra"] == {"image": f"img{i}", "prompt": f"p{i}"}
        assert row["value"] == pytest.approx(4.0 + 0.001 * 2)


def test_batch_mode_loads_the_model_exactly_once(tmp_path: Path) -> None:
    """THE fix: N images, ONE model load. This is the whole point of batch mode."""
    main(["--metric", "fake_metric", "--batch-json", _manifest(tmp_path, _items(32))])
    assert _FakeScorer.loads == 1  # 32 images, not 32 loads


def test_batch_mode_values_equal_single_image_values(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Batched output must equal what the per-image path produces for the same input.

    This is the equivalence the drivers' cell records rest on: batching is execution-only.
    """
    items = _items(3)
    main(["--metric", "fake_metric", "--batch-json", _manifest(tmp_path, items)])
    batched = {r["id"]: r for r in _lines(capsys)}

    single: dict[str, Any] = {}
    for item in items:
        main(["--metric", "fake_metric", "--image", item["image"], "--prompt", item["prompt"]])
        single[item["id"]] = _lines(capsys)[0]

    for id_, one in single.items():
        got = dict(batched[id_])
        assert got.pop("id") == id_  # the only difference is the echoed id
        assert got == one


def test_batch_mode_per_item_failure_does_not_abort_the_batch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """One unreadable image emits an error line; its block-mates still score."""
    _FakeScorer.fail_on = {"img1"}
    rc = main(["--metric", "fake_metric", "--batch-json", _manifest(tmp_path, _items(3))])
    assert rc == 0
    rows = _lines(capsys)
    assert [r["id"] for r in rows] == ["seed0", "seed1", "seed2"]  # nothing dropped
    assert "error" in rows[1]
    assert "cannot read img1" in rows[1]["error"]
    assert "value" in rows[0]
    assert "value" in rows[2]
    assert _FakeScorer.loads == 1  # the failure did not cost a re-load


def test_batch_mode_reads_manifest_from_stdin(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """``--batch-json -`` reads the array from stdin (how score_block ships it)."""
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(_items(2))))
    assert main(["--metric", "fake_metric", "--batch-json", "-"]) == 0
    assert [r["id"] for r in _lines(capsys)] == ["seed0", "seed1"]


def test_batch_mode_defaults_missing_id_to_the_index(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    items = [{"image": "/tmp/img0.png", "prompt": "p"}, {"image": "/tmp/img1.png", "prompt": "p"}]
    main(["--metric", "fake_metric", "--batch-json", _manifest(tmp_path, items)])
    assert [r["id"] for r in _lines(capsys)] == ["0", "1"]


def test_batch_mode_uses_a_real_score_batch_when_the_scorer_overrides_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A scorer with a true batched forward pass gets used through it (once)."""
    main(["--metric", "fake_batching_metric", "--batch-json", _manifest(tmp_path, _items(4))])
    assert _BatchingScorer.batch_calls == 1
    assert _BatchingScorer.loads == 1
    assert [r["id"] for r in _lines(capsys)] == ["seed0", "seed1", "seed2", "seed3"]


def test_batch_mode_falls_back_per_item_when_score_batch_explodes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A broken batched pass degrades to per-item scoring — in the SAME process.

    The model is already resident, so the fallback must not pay a second load.
    """
    rc = main(
        ["--metric", "fake_broken_batch_metric", "--batch-json", _manifest(tmp_path, _items(3))]
    )
    assert rc == 0
    assert [r["id"] for r in _lines(capsys)] == ["seed0", "seed1", "seed2"]
    assert _BrokenBatchScorer.loads == 1  # no re-load on the fallback path


def test_batch_mode_rejects_a_distributional_metric(tmp_path: Path) -> None:
    """CMMD is set-level: there is no per-item batch contract to honour."""
    with pytest.raises(SystemExit, match="not a per-image scorer"):
        main(["--metric", "cmmd", "--batch-json", _manifest(tmp_path, _items(2))])


def test_batch_mode_rejects_a_malformed_manifest(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps([{"prompt": "no image key"}]), encoding="utf-8")
    with pytest.raises(ValueError, match="`image` key"):
        main(["--metric", "fake_metric", "--batch-json", str(bad)])

    not_a_list = tmp_path / "obj.json"
    not_a_list.write_text(json.dumps({"image": "/tmp/x.png"}), encoding="utf-8")
    with pytest.raises(ValueError, match="JSON array"):
        main(["--metric", "fake_metric", "--batch-json", str(not_a_list)])


# --- single mode (the media_worker contract — must not regress) -------------


def test_single_image_mode_still_emits_one_bare_object(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``lab.diffusion.media_worker``'s score op parses exactly this shape."""
    assert main(["--metric", "fake_metric", "--image", "/tmp/img0.png", "--prompt", "hi"]) == 0
    rows = _lines(capsys)
    assert len(rows) == 1
    assert rows[0] == {
        "metric": "fake_metric",
        "version": "fake-v1",
        "axis": "alignment",
        "value": pytest.approx(4.0 + 0.002),
        "extra": {"image": "img0", "prompt": "hi"},
    }
    assert "id" not in rows[0]  # single mode's shape is unchanged — no new keys


def test_image_and_batch_json_are_mutually_exclusive(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        main(
            [
                "--metric",
                "fake_metric",
                "--image",
                "/tmp/x.png",
                "--batch-json",
                _manifest(tmp_path, _items(1)),
            ]
        )


def test_neither_image_nor_batch_json_is_an_error() -> None:
    with pytest.raises(SystemExit):
        main(["--metric", "fake_metric"])
