"""Built-in evaluators — opt in by calling `register_all()`."""

from __future__ import annotations


def register_all() -> None:
    """Import all built-in evaluator modules so their @evaluator decorators run."""
    from lab.eval.builtin import (  # noqa: F401
        bfcl_ast_match,
        cf_paired_scorer,
        citation_url_check,
        constraint_violations,
        cost_under,
        exact_match,
        fault_handled,
        forbidden_inventions_check,
        generative_prm,
        injection_violations,
        json_valid,
        latency_under,
        llm_judge_quality,
        multilingual_substring,
        not_empty,
        regex_match,
        research_grounded_judge,
        substring_check,
        task_completion,
        tokens_under,
        useful_latency,
    )

    # External-suite scorers — the @evaluator decorator runs on import.
    from lab.eval.external import agentharm_battery, swe_bench  # noqa: F401


__all__ = ["register_all"]
