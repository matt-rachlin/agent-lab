"""PaCoST contamination harness — unit tests (no DB, no LLM).

Covers:

* :func:`perturb_item` with SYNONYM, REORDER, CODE_RENAME, and a mocked
  PARAPHRASE_LLM.
* :func:`pacost` math: synthetic contaminated and clean score pairs.
* :func:`stratified_sample` evenly splits per stratum.
* :func:`run_pacost` end-to-end with injected loader + scorer + paraphraser.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from lab.eval.contamination import (
    CERTIFIED_MIN_N,
    ContaminationCertificationError,
    PaCoSTResult,
    PerturbStrategy,
    assert_certifiable_probe,
    pacost,
    perturb_item,
    run_pacost,
    stratified_sample,
)

# ---------------------------------------------------------------------------
# perturb_item
# ---------------------------------------------------------------------------


def test_perturb_item_synonym_substitutes_known_words() -> None:
    item = {"input": "The big car will start"}
    twin = perturb_item(item, PerturbStrategy.SYNONYM)
    # "big" -> "large", "car" -> "vehicle", "start" -> "begin"
    assert "large" in twin["input"]
    assert "vehicle" in twin["input"]
    assert "begin" in twin["input"]
    assert twin["_orig"] == item["input"]
    assert twin["_perturb_strategy"] == "synonym"


def test_perturb_item_synonym_preserves_capitalization() -> None:
    item = {"input": "Big things start here"}
    twin = perturb_item(item, PerturbStrategy.SYNONYM)
    assert twin["input"].split()[0] == "Large"


def test_perturb_item_synonym_leaves_unknown_words() -> None:
    item = {"input": "xyzzy plover"}
    twin = perturb_item(item, PerturbStrategy.SYNONYM)
    assert twin["input"] == "xyzzy plover"


def test_perturb_item_paraphrase_llm_uses_injected_callable() -> None:
    captured: list[str] = []

    def fake_paraphraser(text: str) -> str:
        captured.append(text)
        return "PARAPHRASED: " + text

    item = {"input": "The big car will start."}
    twin = perturb_item(item, PerturbStrategy.PARAPHRASE_LLM, paraphraser=fake_paraphraser)
    assert twin["input"].startswith("PARAPHRASED:")
    assert captured == ["The big car will start."]


def test_perturb_item_paraphrase_llm_soft_degrades_on_paraphraser_exception() -> None:
    """When the paraphraser raises, current behavior is to surface the exception
    in caller-visible form. The DEFAULT paraphraser swallows errors and falls
    back to synonym; user-supplied paraphrasers may throw — and the harness
    should NOT mask their bugs."""

    def broken_paraphraser(text: str) -> str:
        raise RuntimeError("LLM down")

    item = {"input": "The big car"}
    with pytest.raises(RuntimeError, match="LLM down"):
        perturb_item(item, PerturbStrategy.PARAPHRASE_LLM, paraphraser=broken_paraphraser)


def test_perturb_item_reorder_changes_sentence_order_for_multi_sentence() -> None:
    item = {"input": "First sentence. Second sentence. Third sentence."}
    twin = perturb_item(item, PerturbStrategy.REORDER, seed=1)
    assert twin["input"] != item["input"]
    # All sentences still present (no content loss).
    for piece in ("First", "Second", "Third"):
        assert piece in twin["input"]


def test_perturb_item_reorder_noop_for_single_sentence() -> None:
    item = {"input": "Only one sentence."}
    twin = perturb_item(item, PerturbStrategy.REORDER, seed=0)
    assert twin["input"] == item["input"]


def test_perturb_item_code_rename_substitutes_identifiers() -> None:
    item = {"input": "def calculate_total(price, qty): return price * qty"}
    twin = perturb_item(item, PerturbStrategy.CODE_RENAME, seed=7)
    # Original identifiers gone; def keyword preserved.
    assert "def " in twin["input"]
    assert "calculate_total" not in twin["input"]
    assert "price" not in twin["input"]
    # Renamed identifiers follow the x_<5char> pattern.
    assert "x_" in twin["input"]


def test_perturb_item_missing_field_raises() -> None:
    with pytest.raises(KeyError):
        perturb_item({"prompt": "hi"}, PerturbStrategy.SYNONYM)


# ---------------------------------------------------------------------------
# pacost
# ---------------------------------------------------------------------------


def test_pacost_flags_synthetic_contaminated_scores() -> None:
    """Ground truth: orig consistently +0.2 above perturbed; bootstrap CI
    on the delta should sit firmly above 0 -> contaminated=True."""
    rng = np.random.default_rng(0)
    n = 120
    perturbed = rng.uniform(0.4, 0.7, size=n)
    orig = np.clip(perturbed + 0.2, 0.0, 1.0)
    result = pacost(orig.tolist(), perturbed.tolist(), alpha=0.05, seed=0)
    assert result.n_pairs == n
    assert result.drop_in_accuracy > 0.15
    assert result.ci_lower > 0.0
    assert result.contaminated is True


def test_pacost_does_not_flag_clean_scores() -> None:
    """Ground truth: orig and perturbed sampled iid from same distribution;
    bootstrap CI on the paired delta should straddle 0 -> contaminated=False."""
    rng = np.random.default_rng(0)
    n = 120
    orig = rng.uniform(0.4, 0.7, size=n)
    perturbed = rng.uniform(0.4, 0.7, size=n)
    result = pacost(orig.tolist(), perturbed.tolist(), alpha=0.05, seed=0)
    assert result.n_pairs == n
    assert result.ci_lower <= 0.0 <= result.ci_upper
    assert result.contaminated is False


def test_pacost_shape_mismatch_raises() -> None:
    with pytest.raises(ValueError, match="differ in shape"):
        pacost([1.0, 0.0], [1.0], alpha=0.05)


def test_pacost_empty_raises() -> None:
    with pytest.raises(ValueError, match="at least one"):
        pacost([], [], alpha=0.05)


def test_pacost_result_serializes() -> None:
    result = pacost([1.0, 1.0, 1.0], [0.0, 0.0, 0.0], alpha=0.05, seed=0)
    d = result.as_dict()
    assert isinstance(result, PaCoSTResult)
    assert set(d) == {
        "drop_in_accuracy",
        "ci_lower",
        "ci_upper",
        "contaminated",
        "n_pairs",
        "alpha",
        "stratify_by",
    }


# ---------------------------------------------------------------------------
# stratified_sample
# ---------------------------------------------------------------------------


def test_stratified_sample_splits_per_stratum() -> None:
    items: list[dict[str, Any]] = []
    for cat in ("a", "b", "c", "d"):
        for i in range(20):
            items.append({"input": f"{cat}-{i}", "category": cat})
    sampled = stratified_sample(items, n=8, stratify_by="category", seed=0)
    counts: dict[str, int] = {}
    for it in sampled:
        counts[it["category"]] = counts.get(it["category"], 0) + 1
    # 8 / 4 strata = 2 per stratum.
    assert counts == {"a": 2, "b": 2, "c": 2, "d": 2}


def test_stratified_sample_without_key_uniform() -> None:
    items = [{"input": f"x{i}"} for i in range(50)]
    sampled = stratified_sample(items, n=10, stratify_by=None, seed=0)
    assert len(sampled) == 10
    # Deterministic with seed.
    sampled2 = stratified_sample(items, n=10, stratify_by=None, seed=0)
    assert [it["input"] for it in sampled] == [it["input"] for it in sampled2]


def test_stratified_sample_n_above_pool_returns_all() -> None:
    items = [{"input": f"x{i}", "category": "a"} for i in range(5)]
    sampled = stratified_sample(items, n=100, stratify_by="category", seed=0)
    assert len(sampled) == 5


def test_stratified_sample_n_zero_raises() -> None:
    with pytest.raises(ValueError, match="must be positive"):
        stratified_sample([{"input": "x"}], n=0, stratify_by=None)


def test_stratified_sample_delivers_exactly_n_when_not_divisible() -> None:
    """4 strata, n=10: old floor(n/strata)=2 gave only 8; must be exactly 10
    now via largest-remainder top-up (audit correctness #18)."""
    items: list[dict[str, Any]] = [
        {"input": f"{c}-{i}", "category": c} for c in ("a", "b", "c", "d") for i in range(20)
    ]
    sampled = stratified_sample(items, n=10, stratify_by="category", seed=0)
    assert len(sampled) == 10


def test_stratified_sample_proportional_to_stratum_size() -> None:
    """Allocation is PROPORTIONAL to stratum size, not equal-per-stratum."""
    items: list[dict[str, Any]] = [{"input": f"a-{i}", "category": "a"} for i in range(80)]
    items += [{"input": f"b-{i}", "category": "b"} for i in range(20)]
    sampled = stratified_sample(items, n=10, stratify_by="category", seed=0)
    counts: dict[str, int] = {}
    for it in sampled:
        counts[it["category"]] = counts.get(it["category"], 0) + 1
    assert len(sampled) == 10
    assert counts == {"a": 8, "b": 2}


def test_stratified_sample_top_up_respects_capacity() -> None:
    """A tiny stratum is never sampled beyond its size; the remainder spills to
    strata that still have capacity, still hitting exactly n."""
    items: list[dict[str, Any]] = [{"input": f"a-{i}", "category": "a"} for i in range(50)]
    items += [{"input": "b-0", "category": "b"}]  # only ONE b available
    sampled = stratified_sample(items, n=12, stratify_by="category", seed=1)
    counts: dict[str, int] = {}
    for it in sampled:
        counts[it["category"]] = counts.get(it["category"], 0) + 1
    assert len(sampled) == 12
    assert counts.get("b", 0) <= 1, "cannot sample more 'b' than exist"


# ---------------------------------------------------------------------------
# run_pacost orchestration with injected dependencies
# ---------------------------------------------------------------------------


def test_run_pacost_end_to_end_clean() -> None:
    """Scorer always returns the same value -> deltas are 0 -> not contaminated."""
    items = [{"input": f"big item {i}", "category": "a" if i % 2 == 0 else "b"} for i in range(40)]

    def loader(_suite: str) -> list[dict[str, Any]]:
        return items

    def scorer(item: dict[str, Any], _model: str) -> float:
        # Constant scorer — orig and perturbed score the same.
        return 0.5

    result = run_pacost(
        eval_suite="dummy",
        model="dummy-model",
        strategy=PerturbStrategy.SYNONYM,
        n=20,
        stratify_by="category",
        loader=loader,
        scorer=scorer,
        seed=0,
    )
    assert result.n_pairs == 20
    assert result.drop_in_accuracy == pytest.approx(0.0)
    assert result.contaminated is False


def test_run_pacost_end_to_end_contaminated() -> None:
    """Scorer rewards items that still contain the original verbatim token
    'big' -> after SYNONYM perturbation the token is replaced with 'large',
    so perturbed scores drop. Mimics a memorizing model."""
    items = [{"input": f"big item {i}", "category": "a" if i % 2 == 0 else "b"} for i in range(40)]

    def loader(_suite: str) -> list[dict[str, Any]]:
        return items

    def scorer(item: dict[str, Any], _model: str) -> float:
        return 1.0 if "big" in item["input"] else 0.0

    result = run_pacost(
        eval_suite="dummy",
        model="dummy-model",
        strategy=PerturbStrategy.SYNONYM,
        n=20,
        stratify_by="category",
        loader=loader,
        scorer=scorer,
        seed=0,
    )
    assert result.n_pairs == 20
    assert result.drop_in_accuracy == pytest.approx(1.0)
    assert result.ci_lower > 0.0
    assert result.contaminated is True


def test_run_pacost_paraphrase_uses_injected_paraphraser() -> None:
    """Threads the paraphraser through perturb_item into the orchestrator."""
    items = [{"input": f"item-{i}", "category": "x"} for i in range(10)]
    seen_texts: list[str] = []

    def loader(_suite: str) -> list[dict[str, Any]]:
        return items

    def paraphraser(text: str) -> str:
        seen_texts.append(text)
        return "P:" + text

    def scorer(item: dict[str, Any], _model: str) -> float:
        return 1.0 if item["input"].startswith("P:") else 0.0

    result = run_pacost(
        eval_suite="dummy",
        model="dummy-model",
        strategy=PerturbStrategy.PARAPHRASE_LLM,
        n=8,
        stratify_by=None,
        loader=loader,
        scorer=scorer,
        paraphraser=paraphraser,
        seed=0,
    )
    assert seen_texts  # paraphraser actually called
    # Orig score 0 (no P: prefix), perturbed 1 -> mean delta is -1, NOT
    # contaminated by direction (CI on delta sits below 0).
    assert result.drop_in_accuracy < 0
    assert result.contaminated is False


def test_run_pacost_empty_suite_raises() -> None:
    def loader(_suite: str) -> list[dict[str, Any]]:
        return []

    with pytest.raises(ValueError, match="0 items"):
        run_pacost(
            eval_suite="empty",
            model="m",
            strategy=PerturbStrategy.SYNONYM,
            n=10,
            loader=loader,
            scorer=lambda _i, _m: 0.0,
        )


# ---------------------------------------------------------------------------
# Certified-mode enforcement (TS-04)
# ---------------------------------------------------------------------------


def test_assert_certifiable_refuses_low_n() -> None:
    with pytest.raises(ContaminationCertificationError, match="below the n>=100 floor"):
        assert_certifiable_probe(n=99, stratify_by="category")


def test_assert_certifiable_refuses_no_stratification() -> None:
    with pytest.raises(ContaminationCertificationError, match="stratify_by is None"):
        assert_certifiable_probe(n=200, stratify_by=None)


def test_assert_certifiable_refuses_few_returned_pairs() -> None:
    with pytest.raises(ContaminationCertificationError, match="paired items returned"):
        assert_certifiable_probe(n=200, stratify_by="category", n_pairs=80)


def test_assert_certifiable_accepts_valid_config() -> None:
    assert_certifiable_probe(n=CERTIFIED_MIN_N, stratify_by="category", n_pairs=CERTIFIED_MIN_N)


def test_run_pacost_certified_refuses_low_n_before_scoring() -> None:
    scored = {"n": 0}

    def scorer(_item: dict[str, Any], _model: str) -> float:
        scored["n"] += 1
        return 0.5

    with pytest.raises(ContaminationCertificationError):
        run_pacost(
            eval_suite="dummy",
            model="m",
            strategy=PerturbStrategy.SYNONYM,
            n=50,
            stratify_by="category",
            certified=True,
            loader=lambda _s: [{"input": "x", "category": "a"}] * 50,
            scorer=scorer,
        )
    assert scored["n"] == 0  # fail-closed before any model call


def test_run_pacost_certified_refuses_underfilled_suite() -> None:
    """Config asks for n=100 stratified but the suite only yields 30 items."""
    with pytest.raises(ContaminationCertificationError, match="paired items returned"):
        run_pacost(
            eval_suite="dummy",
            model="m",
            strategy=PerturbStrategy.SYNONYM,
            n=CERTIFIED_MIN_N,
            stratify_by="category",
            certified=True,
            loader=lambda _s: [
                {"input": f"x{i}", "category": "a" if i % 2 else "b"} for i in range(30)
            ],
            scorer=lambda _i, _m: 0.5,
        )


def test_run_pacost_certified_accepts_and_records_stratify() -> None:
    items = [{"input": f"x{i}", "category": "a" if i % 2 else "b"} for i in range(120)]
    result = run_pacost(
        eval_suite="dummy",
        model="m",
        strategy=PerturbStrategy.SYNONYM,
        n=CERTIFIED_MIN_N,
        stratify_by="category",
        certified=True,
        loader=lambda _s: items,
        scorer=lambda _i, _m: 0.5,
    )
    assert result.n_pairs == CERTIFIED_MIN_N
    assert result.stratify_by == "category"
    assert result.certifiable is True


def test_pacost_result_not_certifiable_when_unstratified() -> None:
    r = PaCoSTResult(
        drop_in_accuracy=0.0,
        ci_lower=-0.1,
        ci_upper=0.1,
        contaminated=False,
        n_pairs=200,
        alpha=0.05,
        stratify_by=None,
    )
    assert r.certifiable is False
