"""Research-fanout body — N parallel researchers + merge + verifier.

Three logical stages, composed as a linear `pipeline` where the first
stage internally fans out:

  [parallel_researchers] → [merge] → [verifier]

The parallel stage runs each researcher concurrently via
``concurrent.futures.ThreadPoolExecutor``; the merge stage is pure-logic
aggregation (no LLM); the verifier stage uses the existing
:mod:`lab.bodies.verifier`.

Per-researcher provenance is preserved through merge so the verifier
can attribute its `quote()` checks back to "the researcher whose
tool_results contained this URL." The verifier's existing closure
factory only needs ONE flat tool_results list, so the merge stage
unions every researcher's tool_results into one list — the URL is the
join key, and we tag each entry with `source_researcher_id` for
attribution downstream.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any

from lab.bodies.synthesizer.synthesizer import synthesize
from lab.bodies.verifier.verifier import verify
from lab.platform.composition import PipelineResult, pipeline


@dataclass
class FanoutAnswer:
    """Output of `research_fanout.fanout_answer`."""

    answer: str
    citations: list[str]
    researcher_outputs: list[dict[str, Any]] = field(default_factory=list)
    verifier_output: dict[str, Any] | None = None
    inter_researcher_disagreement: list[dict[str, Any]] = field(default_factory=list)
    pipeline_ok: bool = True
    error: str | None = None
    error_stage: str | None = None
    n_researchers: int = 0


def _fanout_researchers(
    *,
    question: str,
    researcher_models: list[str],
    max_tool_calls: int,
    timeout: int,
    litellm_key: str | None,
    max_workers: int,
) -> dict[str, Any]:
    """Run N researchers concurrently; return ``{researchers: list[dict]}``.

    Each entry in ``researchers`` is the synthesizer return dict plus a
    ``source_researcher_id`` field of the form ``"r{idx}"`` (so verifier-
    side tool_results merge keeps provenance).

    Failures in individual researchers are recorded as
    ``{source_researcher_id, error}`` entries; the merge stage tolerates
    them as long as at least one researcher succeeded.
    """
    researchers: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_to_id = {}
        for idx, model in enumerate(researcher_models):
            rid = f"r{idx}"
            fut = pool.submit(
                synthesize,
                question=question,
                model=model,
                max_tool_calls=max_tool_calls,
                timeout=timeout,
                litellm_key=litellm_key,
            )
            future_to_id[fut] = (rid, model)
        for fut in as_completed(future_to_id):
            rid, model = future_to_id[fut]
            try:
                result = fut.result()
            except Exception as exc:
                researchers.append(
                    {
                        "source_researcher_id": rid,
                        "researcher_model": model,
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )
                continue
            if not isinstance(result, dict):
                researchers.append(
                    {
                        "source_researcher_id": rid,
                        "researcher_model": model,
                        "error": f"researcher returned {type(result).__name__}, expected dict",
                    }
                )
                continue
            entry = dict(result)
            entry["source_researcher_id"] = rid
            entry["researcher_model"] = model
            researchers.append(entry)
    return {"researchers": researchers}


def _merge_researchers(researchers_dict: dict[str, Any]) -> dict[str, Any]:
    """Merge stage (pure logic): union citations + tool_results, flag
    inter-researcher disagreement.

    Returns a dict with the verifier-input shape:

    - ``answer``: the longest single researcher answer (heuristic — the
      richest is usually the most useful starting point; the verifier
      gets the option to rewrite anyway).
    - ``citations``: deduped union of every researcher's grounded citations.
    - ``tool_results``: per-researcher tool_results concatenated; each
      entry tagged with ``source_researcher_id`` so the verifier closure
      can attribute its quote() back to a source researcher.
    - ``researchers``: the raw per-researcher list (for the
      :class:`FanoutAnswer` final return).
    - ``inter_researcher_disagreement``: list of `{url, source_researcher_ids}`
      pairs for citations that ONE researcher had but ANOTHER did not.

    Raises:
        :class:`RuntimeError` if every researcher failed.
    """
    researchers = list(researchers_dict.get("researchers") or [])
    successful = [r for r in researchers if "error" not in r]
    if not successful:
        first_error = next((r.get("error") for r in researchers if "error" in r), "unknown")
        raise RuntimeError(f"all {len(researchers)} researchers failed: {first_error}")

    # Longest answer wins.
    answer = max((r.get("answer") or "" for r in successful), key=len, default="")

    # Union citations.
    cites: list[str] = []
    seen_cites: set[str] = set()
    per_url_owners: dict[str, set[str]] = {}
    for r in successful:
        rid = r.get("source_researcher_id", "?")
        for url in r.get("citations") or []:
            if isinstance(url, str):
                per_url_owners.setdefault(url, set()).add(rid)
                if url not in seen_cites:
                    seen_cites.add(url)
                    cites.append(url)

    # Tag tool_results with source_researcher_id.
    tool_results: list[dict[str, Any]] = []
    for r in successful:
        rid = r.get("source_researcher_id", "?")
        for tr in r.get("tool_results") or []:
            if isinstance(tr, dict):
                entry = dict(tr)
                entry["source_researcher_id"] = rid
                tool_results.append(entry)

    # Disagreement: any URL where the owner set is a strict subset of
    # successful researchers.
    successful_ids = {r.get("source_researcher_id", "?") for r in successful}
    disagreement: list[dict[str, Any]] = []
    if len(successful_ids) > 1:
        for url, owners in per_url_owners.items():
            if owners != successful_ids:
                disagreement.append(
                    {
                        "url": url,
                        "cited_by": sorted(owners),
                        "missed_by": sorted(successful_ids - owners),
                    }
                )

    return {
        "answer": answer,
        "citations": cites,
        "tool_results": tool_results,
        "researchers": researchers,
        "inter_researcher_disagreement": disagreement,
    }


def _wrap_fanout(
    *,
    question: str,
    researcher_models: list[str],
    max_tool_calls: int,
    timeout: int,
    litellm_key: str | None,
    max_workers: int,
) -> Any:
    def stage(_: Any) -> dict[str, Any]:
        return _fanout_researchers(
            question=question,
            researcher_models=researcher_models,
            max_tool_calls=max_tool_calls,
            timeout=timeout,
            litellm_key=litellm_key,
            max_workers=max_workers,
        )

    return stage


def _wrap_merge() -> Any:
    def stage(researchers_dict: Any) -> dict[str, Any]:
        if not isinstance(researchers_dict, dict):
            raise TypeError(f"merge expected fanout dict; got {type(researchers_dict).__name__}")
        return _merge_researchers(researchers_dict)

    return stage


def _wrap_verifier(
    *,
    model: str,
    max_tool_calls: int,
    timeout: int,
    litellm_key: str | None,
) -> Any:
    def stage(merged: Any) -> dict[str, Any]:
        if not isinstance(merged, dict):
            raise TypeError(f"verifier expected merged dict; got {type(merged).__name__}")
        return verify(
            researcher_output=merged,
            model=model,
            max_tool_calls=max_tool_calls,
            timeout=timeout,
            litellm_key=litellm_key,
        )

    return stage


def fanout_answer(
    *,
    question: str,
    n_researchers: int = 3,
    researcher_models: list[str] | None = None,
    verifier_model: str = "qwen3-4b-ft-toolcall-q4-latest",
    researcher_max_tool_calls: int = 16,
    verifier_max_tool_calls: int = 8,
    researcher_timeout: int = 90,
    verifier_timeout: int = 60,
    max_workers: int = 3,
    litellm_key: str | None = None,
) -> FanoutAnswer:
    """Answer `question` by fanning out N researchers in parallel.

    If `researcher_models` is provided, it determines N (one researcher
    per model). Otherwise the default qwen3-4b-ft-toolcall-q4-latest
    model is cloned N times — different seeds in the LAR's call would
    give diversity, but for v0 we just use N identical-model researchers
    relying on the model's own sampling temperature.

    Returns :class:`FanoutAnswer`. Inspect ``inter_researcher_disagreement``
    to see which citations were unique to a subset of researchers.

    Tier per ADR-026: classified per stage; the runtime spend-checks each
    tier-1+ call.
    """
    if researcher_models is None:
        researcher_models = ["qwen3-4b-ft-toolcall-q4-latest"] * n_researchers
    n = len(researcher_models)
    stages = [
        (
            "parallel_researchers",
            _wrap_fanout(
                question=question,
                researcher_models=researcher_models,
                max_tool_calls=researcher_max_tool_calls,
                timeout=researcher_timeout,
                litellm_key=litellm_key,
                max_workers=max_workers,
            ),
        ),
        ("merge", _wrap_merge()),
        (
            "verifier",
            _wrap_verifier(
                model=verifier_model,
                max_tool_calls=verifier_max_tool_calls,
                timeout=verifier_timeout,
                litellm_key=litellm_key,
            ),
        ),
    ]
    pr: PipelineResult = pipeline(stages, initial_input=None)
    if not pr.ok:
        # Pull whatever was produced before the error for debugging.
        fanout_out = pr.stage_outputs[0] if pr.stage_outputs else {}
        researchers = fanout_out.get("researchers", []) if isinstance(fanout_out, dict) else []
        return FanoutAnswer(
            answer="",
            citations=[],
            researcher_outputs=researchers,
            pipeline_ok=False,
            error=pr.error,
            error_stage=pr.error_stage_name,
            n_researchers=n,
        )
    merged = pr.stage_outputs[1] if len(pr.stage_outputs) > 1 else {}
    verifier_out = pr.stage_outputs[2] if len(pr.stage_outputs) > 2 else None
    if not isinstance(verifier_out, dict):
        verifier_out = {}
    # Pick verified_answer when verifier had material to work with.
    final_answer = verifier_out.get("verified_answer") or merged.get("answer", "")
    final_citations = list(verifier_out.get("verified_citations") or merged.get("citations", []))
    return FanoutAnswer(
        answer=final_answer,
        citations=final_citations,
        researcher_outputs=list(merged.get("researchers") or []),
        verifier_output=verifier_out,
        inter_researcher_disagreement=list(merged.get("inter_researcher_disagreement") or []),
        pipeline_ok=True,
        n_researchers=n,
    )


__all__ = [
    "FanoutAnswer",
    "_fanout_researchers",
    "_merge_researchers",
    "fanout_answer",
]
