"""Unit tests for the refine loop — mocked generator + critic, no network/GPU."""

from __future__ import annotations

from collections.abc import Sequence

import pytest
from lab.diffusion.refine import (
    Critique,
    ElementCheck,
    GeneratedImage,
    RefineStep,
    StopReason,
    parse_critique,
    refine,
)


class ScriptedCritic:
    """Returns a pre-scripted critique per iteration; records the prompts seen."""

    def __init__(self, critiques: Sequence[Critique]) -> None:
        self._critiques = list(critiques)
        self.seen_prompts: list[str] = []
        self.calls = 0

    def critique(self, image: GeneratedImage, prompt: str) -> Critique:
        self.seen_prompts.append(prompt)
        c = self._critiques[min(self.calls, len(self._critiques) - 1)]
        self.calls += 1
        return c


class RecordingGenerator:
    """Yields a fresh GeneratedImage per call; records the prompts/seeds it got."""

    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.seeds: list[int | None] = []
        self.n = 0

    def __call__(self, prompt: str, seed: int | None) -> GeneratedImage:
        self.prompts.append(prompt)
        self.seeds.append(seed)
        img = GeneratedImage(sha=f"sha{self.n}", image_bytes=b"x", seed=seed)
        self.n += 1
        return img


def _critique(score: float, *, all_pass: bool = False, revised: str | None = None) -> Critique:
    elements = (ElementCheck("obj", passed=all_pass),) if all_pass else ()
    return Critique(score=score, elements=elements, revised_prompt=revised)


def test_improves_then_stops_at_threshold() -> None:
    critic = ScriptedCritic([_critique(0.5), _critique(0.7), _critique(0.9)])
    gen = RecordingGenerator()
    result = refine("a red cube", gen, critic=critic, budget=5, score_threshold=0.8)
    assert result.stop_reason is StopReason.THRESHOLD_MET
    assert result.iterations == 3  # stopped as soon as 0.9 >= 0.8
    assert result.best_index == 2
    assert result.best.gate_score == pytest.approx(0.9)


def test_never_exceeds_budget() -> None:
    critic = ScriptedCritic([_critique(0.1)])  # never reaches threshold
    gen = RecordingGenerator()
    result = refine("x", gen, critic=critic, budget=3, score_threshold=0.8)
    assert result.iterations == 3
    assert gen.n == 3
    assert critic.calls == 3
    assert result.stop_reason is StopReason.BUDGET_EXHAUSTED


def test_stops_when_all_elements_pass_even_below_threshold() -> None:
    # Score 0.5 < threshold 0.8, but every element passed → stop.
    critic = ScriptedCritic([_critique(0.5, all_pass=True)])
    gen = RecordingGenerator()
    result = refine("x", gen, critic=critic, budget=4, score_threshold=0.8)
    assert result.iterations == 1
    assert result.stop_reason is StopReason.ALL_ELEMENTS_PASSED


def test_lineage_is_complete_and_chained() -> None:
    critic = ScriptedCritic([_critique(0.1)])
    gen = RecordingGenerator()
    result = refine("x", gen, critic=critic, budget=3, score_threshold=0.99)
    edges = result.lineage_edges()
    assert edges == [("sha0", None), ("sha1", "sha0"), ("sha2", "sha1")]
    # Every intermediate image + its critique is retained.
    assert all(isinstance(s, RefineStep) for s in result.steps)
    assert [s.iteration for s in result.steps] == [0, 1, 2]
    assert all(s.critique is not None for s in result.steps)


def test_revised_prompt_steers_next_generation() -> None:
    critic = ScriptedCritic([_critique(0.1, revised="a bright red cube"), _critique(0.95)])
    gen = RecordingGenerator()
    refine("a red cube", gen, critic=critic, budget=3, score_threshold=0.8)
    # First gen used the original; second used the critic's rewrite.
    assert gen.prompts[0] == "a red cube"
    assert gen.prompts[1] == "a bright red cube"
    # The critic always evaluates against the ORIGINAL intent, never the rewrite.
    assert critic.seen_prompts == ["a red cube", "a red cube"]


def test_score_fn_verifier_overrides_critic_score_for_the_gate() -> None:
    # Critic is optimistic (0.95) but the verifier says 0.1 → keep going to budget.
    critic = ScriptedCritic([_critique(0.95)])
    gen = RecordingGenerator()

    def verifier(image: GeneratedImage, prompt: str) -> float:
        return 0.1

    result = refine("x", gen, critic=critic, score_fn=verifier, budget=2, score_threshold=0.8)
    assert result.iterations == 2
    assert result.stop_reason is StopReason.BUDGET_EXHAUSTED
    assert all(s.gate_score == pytest.approx(0.1) for s in result.steps)


def test_on_step_hook_receives_every_step() -> None:
    critic = ScriptedCritic([_critique(0.1)])
    gen = RecordingGenerator()
    seen: list[RefineStep] = []
    result = refine("x", gen, critic=critic, budget=3, score_threshold=0.99, on_step=seen.append)
    assert len(seen) == result.iterations == 3
    assert [s.image.sha for s in seen] == ["sha0", "sha1", "sha2"]


def test_seeds_are_applied_per_iteration() -> None:
    critic = ScriptedCritic([_critique(0.1)])
    gen = RecordingGenerator()
    refine("x", gen, critic=critic, budget=3, score_threshold=0.99, seeds=[11, 22])
    # index 0->11, 1->22, 2->last (22)
    assert gen.seeds == [11, 22, 22]


def test_budget_must_be_positive() -> None:
    with pytest.raises(ValueError, match="budget must be >= 1"):
        refine("x", RecordingGenerator(), critic=ScriptedCritic([_critique(1.0)]), budget=0)


# ---------------------------------------------------------------------------
# parse_critique tolerance
# ---------------------------------------------------------------------------


def test_parse_critique_bare_json() -> None:
    c = parse_critique(
        '{"score": 0.7, "elements": [{"element": "a red cube", "pass": true, '
        '"note": "ok"}], "revised_prompt": "a red cube on white"}'
    )
    assert c.score == pytest.approx(0.7)
    assert len(c.elements) == 1
    assert c.elements[0].passed is True
    assert c.revised_prompt == "a red cube on white"


def test_parse_critique_fenced_json() -> None:
    c = parse_critique('```json\n{"score": 1.0, "elements": []}\n```')
    assert c.score == pytest.approx(1.0)
    assert c.elements == ()
    assert c.revised_prompt is None


def test_parse_critique_embedded_object() -> None:
    c = parse_critique('here is my verdict: {"score": 0.3} — done')
    assert c.score == pytest.approx(0.3)


def test_parse_critique_garbage_is_zero() -> None:
    c = parse_critique("the image looks fine to me")
    assert c.score == 0.0
    assert c.elements == ()
    assert c.revised_prompt is None
    assert c.all_passed is False


def test_parse_critique_clamps_out_of_range() -> None:
    assert parse_critique('{"score": 5.0}').score == 1.0
    assert parse_critique('{"score": -2.0}').score == 0.0


def test_generated_image_read_bytes_and_mime(tmp_path) -> None:  # type: ignore[no-untyped-def]
    p = tmp_path / "img.jpg"
    p.write_bytes(b"jpegdata")
    gi = GeneratedImage(sha="s", image_path=p)
    assert gi.read_bytes() == b"jpegdata"
    assert gi.mime == "jpeg"
    with pytest.raises(ValueError, match="neither"):
        GeneratedImage(sha="s").read_bytes()
