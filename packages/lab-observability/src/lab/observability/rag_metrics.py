"""Prometheus renderer for persisted RAG retrieval metrics (Codex EXPANSIONS skip.py:179).

The rerank-skip and low-confidence counters in ``lab.rag.skip`` are incremented
in-process by every retrieval, and (best-effort) mirrored to Valkey hashes so the
counts survive short-lived agent exits. This module reads those hashes and renders
them as Prometheus exposition text, partitioned by skip *reason* and by *KB*.

Wire it into the existing gpu_exporter HTTP surface (or scrape standalone via
:func:`render_rag_metrics`). Reads only — no side effects, safe when Valkey is down
(emits a comment line instead of failing).
"""

from __future__ import annotations


def _emit(name: str, help_text: str, samples: list[tuple[dict[str, str], int]]) -> str:
    lines = [f"# HELP {name} {help_text}", f"# TYPE {name} counter"]
    for labels, value in sorted(samples, key=lambda s: sorted(s[0].items())):
        label_str = ",".join(f'{k}="{v}"' for k, v in labels.items())
        lines.append(f"{name}{{{label_str}}} {value}")
    return "\n".join(lines) + "\n"


def render_rag_metrics() -> str:
    """Render the persisted RAG skip / low-confidence counters as Prometheus text."""
    from lab.rag.skip import (
        get_persistent_low_confidence_counters,
        get_persistent_skip_counters,
    )

    skip = get_persistent_skip_counters()
    low_conf = get_persistent_low_confidence_counters()
    if not skip and not low_conf:
        return "# no persisted RAG metrics (Valkey empty or unreachable)\n"

    out: list[str] = []
    if skip:
        out.append(
            _emit(
                "lab_rag_rerank_skip_total",
                "Rerank stage-2 skips by reason",
                [({"reason": reason}, n) for reason, n in skip.items()],
            )
        )
    if low_conf:
        out.append(
            _emit(
                "lab_rag_low_confidence_total",
                "Low-confidence retrievals by KB",
                [({"kb": kb}, n) for kb, n in low_conf.items()],
            )
        )
    return "".join(out)
