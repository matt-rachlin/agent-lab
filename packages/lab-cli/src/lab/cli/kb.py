"""`lab kb` — vendored kb-builder (Phase 6h-a)."""

from __future__ import annotations

from pathlib import Path

import typer
from rich.table import Table

from lab.cli._common import console

# ---------------------------------------------------------------------------
# kb — vendored kb-builder (Phase 6h-a). Query/inspect; building stays out of
# 6h-a scope (the bash KB is built externally and consumed read-only here).
# ---------------------------------------------------------------------------

kb_app = typer.Typer(help="RAG knowledge bases (lab.rag)")


def _kb_root_path() -> Path:
    from lab.core.settings import get_settings

    return Path(get_settings().kb_root).expanduser()


def _kb_dir(name: str) -> Path:
    return _kb_root_path() / name


@kb_app.command("list")
def kb_list() -> None:
    """List KBs under LAB_KB_ROOT (reads each manifest.yaml)."""
    from lab.rag.manifest import load_manifest

    root = _kb_root_path()
    if not root.exists():
        console.print(f"[yellow]no KB root at[/] {root}")
        return
    rows: list[tuple[str, str, str, int]] = []
    for child in sorted(root.iterdir()):
        if not child.is_dir():
            continue
        mf = child / "manifest.yaml"
        if not mf.exists():
            continue
        try:
            m = load_manifest(mf)
        except Exception as e:
            rows.append((child.name, f"[red]load-failed[/] {e}", "-", 0))
            continue
        rows.append((m.name, m.status, m.models.embedding.name, len(m.sources)))
    table = Table("Name", "Status", "Embed model", "Sources")
    for name, status, model, n_sources in rows:
        table.add_row(name, status, model, str(n_sources))
    console.print(table)


@kb_app.command("show")
def kb_show(name: str = typer.Argument(..., help="KB name")) -> None:
    """Print a manifest summary for KB <name>."""
    from lab.rag.index import count_rows, index_bytes
    from lab.rag.manifest import load_manifest

    kb_dir = _kb_dir(name)
    mf = kb_dir / "manifest.yaml"
    if not mf.exists():
        console.print(f"[red]no manifest at[/] {mf}")
        raise typer.Exit(code=2)
    m = load_manifest(mf)
    n_rows = count_rows(kb_dir)
    idx_bytes = index_bytes(kb_dir)
    table = Table("Field", "Value")
    table.add_row("name", m.name)
    table.add_row("status", m.status)
    table.add_row("description", (m.description or "").strip()[:200])
    table.add_row("kb_format_version", str(m.kb_format_version))
    table.add_row("chunk_format_version", str(m.chunk_format_version))
    table.add_row("created_at", m.created_at)
    table.add_row("last_refreshed_at", m.last_refreshed_at or "-")
    table.add_row("embedding.model", m.models.embedding.name)
    table.add_row("embedding.dims", str(m.models.embedding.dimensions))
    table.add_row("chunker", f"{m.models.chunker.name} v{m.models.chunker.version}")
    table.add_row("sources", str(len(m.sources)))
    table.add_row("stats.chunks", str(m.stats.chunk_count))
    table.add_row("stats.embedded_tokens", str(m.stats.embedded_token_count))
    table.add_row("index rows", str(n_rows))
    table.add_row("index bytes", str(idx_bytes))
    table.add_row("eval.retrieval@1", f"{m.eval.retrieval_at_1:.3f}")
    table.add_row("eval.retrieval@5", f"{m.eval.retrieval_at_5:.3f}")
    console.print(table)


@kb_app.command("query")
def kb_query(
    name: str = typer.Argument(..., help="KB name"),
    question: str = typer.Argument(..., help="Free-text query"),
    k: int = typer.Option(5, "--k", help="Top-k hits"),
    alpha: float = typer.Option(
        0.5, "--alpha", help="Dense weight (1.0=pure dense, 0.0=pure sparse)"
    ),
    authority: str = typer.Option(
        "", "--authority", help="Optional authority filter (e.g. official, manpage)"
    ),
) -> None:
    """Hybrid dense+sparse query against KB <name>."""
    from lab.rag.index import count_rows, hybrid_query

    kb_dir = _kb_dir(name)
    if not (kb_dir / "manifest.yaml").exists():
        console.print(f"[red]no KB at[/] {kb_dir}")
        raise typer.Exit(code=2)
    if count_rows(kb_dir) == 0:
        console.print(
            f"[yellow]KB {name!r} has no indexed chunks yet[/] "
            f"(status likely enrichment_pending/embedding_pending). "
            f"Skipping query — no Ollama call made."
        )
        return
    hits = hybrid_query(
        kb_dir,
        question,
        k=k,
        alpha=alpha,
        filter_authority=authority or None,
    )
    if not hits:
        console.print("[yellow]no hits[/]")
        return
    table = Table("#", "Score", "Dense", "Sparse", "Section", "Title", "Source")
    for i, h in enumerate(hits, 1):
        section = " / ".join(h.section_path) if h.section_path else "-"
        table.add_row(
            str(i),
            f"{h.score:.3f}",
            f"{h.dense_score:.3f}",
            f"{h.sparse_score:.3f}",
            section[:60],
            (h.title or "-")[:40],
            (h.source_url or "-")[:50],
        )
    console.print(table)


@kb_app.command("explain")
def kb_explain(
    name: str = typer.Argument(..., help="KB name"),
    question: str = typer.Argument(..., help="Free-text query"),
    k: int = typer.Option(5, "--k", help="Top-k hits"),
    alpha: float = typer.Option(0.5, "--alpha", help="Dense weight (1.0=dense, 0.0=sparse)"),
    rerank: bool = typer.Option(True, "--rerank/--no-rerank", help="Run the cross-encoder stage."),
    top_k_stage1: int = typer.Option(50, "--stage1", help="Stage-1 candidate pool size."),
) -> None:
    """Explain a retrieval: per-candidate provenance, fusion, rerank + skip state.

    Beyond `kb query` (final ranked hits), this surfaces WHY each candidate ranks
    where it does — dense vs sparse contribution, stage-1 rank, cross-encoder
    rerank score, parent-expansion, and authority — plus the rerank skip decision
    (why the cross-encoder ran or was skipped) and the process-local cache
    snapshot. Read-only; makes one embed call (and one rerank pass unless skipped).
    """
    from lab.rag.index import count_rows, hybrid_query
    from lab.rag.skip import compute_skip_decision, get_low_confidence_counters, get_skip_counters

    kb_dir = _kb_dir(name)
    if not (kb_dir / "manifest.yaml").exists():
        console.print(f"[red]no KB at[/] {kb_dir}")
        raise typer.Exit(code=2)
    n_chunks = count_rows(kb_dir)
    if n_chunks == 0:
        console.print(f"[yellow]KB {name!r} has no indexed chunks yet[/] — nothing to explain.")
        return

    hits = hybrid_query(
        kb_dir,
        question,
        k=k,
        alpha=alpha,
        rerank=rerank,
        top_k_stage1=top_k_stage1,
    )
    if not hits:
        console.print("[yellow]no hits[/]")
        return

    # Reconstruct the skip decision on the returned hits as a candidate proxy
    # (the live pipeline decides on the full stage-1 pool; this mirrors the same
    # rule on what we can see here).
    candidates = [{"score": h.score} for h in hits]
    decision = compute_skip_decision(
        candidates=candidates,
        total_kb_rows=n_chunks,
        rerank_requested=rerank,
    )
    reranked = any(h.rerank_score is not None for h in hits)
    console.print(
        f"[bold]KB[/] {name} ({n_chunks} chunks) — alpha={alpha} stage1={top_k_stage1} -> k={k}"
    )
    console.print(
        f"[bold]rerank[/]: requested={rerank} ran={reranked} "
        f"decision={decision.reason!r} (use_reranker={decision.use_reranker})"
    )

    table = Table("#", "Fused", "Dense", "Sparse", "Rerank", "S1", "Exp", "Auth", "Section")
    for i, h in enumerate(hits, 1):
        section = " / ".join(h.section_path) if h.section_path else "-"
        table.add_row(
            str(i),
            f"{h.score:.3f}",
            f"{h.dense_score:.3f}",
            f"{h.sparse_score:.3f}",
            "-" if h.rerank_score is None else f"{h.rerank_score:.3f}",
            "-" if h.stage1_rank is None else str(h.stage1_rank),
            "P" if h.expanded_to_parent else "-",
            (h.authority or "-")[:8],
            section[:40],
        )
    console.print(table)
    console.print(
        "[dim]columns: Fused=post-fusion score · Dense/Sparse=per-retriever · "
        "Rerank=cross-encoder · S1=stage-1 rank · Exp=P when expanded to parent · "
        "Auth=authority tier[/]"
    )

    skips = get_skip_counters()
    low_conf = get_low_confidence_counters()
    if skips or low_conf:
        console.print(
            f"[dim]process counters — skips={dict(skips) or '{}'} "
            f"low_confidence={dict(low_conf) or '{}'}[/]"
        )


@kb_app.command("metrics")
def kb_metrics() -> None:
    """Dump persisted RAG retrieval metrics (Prometheus text) from Valkey.

    The rerank-skip and low-confidence counters are best-effort mirrored to Valkey
    so they survive short-lived agent exits. This prints the same exposition text
    the gpu_exporter serves at ``/rag-metrics``. Empty if Valkey is unreachable or
    no retrieval has run since the counters were last reset.
    """
    from lab.observability.rag_metrics import render_rag_metrics

    console.print(render_rag_metrics().rstrip() or "[dim](no persisted RAG metrics)[/]")


@kb_app.command("eval")
def kb_eval(
    name: str = typer.Argument(..., help="KB name"),
    n: int = typer.Option(30, "--n", help="Number of synthetic queries"),
    k: int = typer.Option(5, "--k", help="Top-k for hit@k"),
    model: str | None = typer.Option(None, "--model", help="Eval model (default qwen3:14b-q4_K_M)"),
) -> None:
    """Run the synthetic-query retrieval eval. Gated on the shared GPU lease.

    Refuses to run if `lab:gpu:lease:0` is held (e.g. by an active sweep). Wait
    for the sweep to finish, then retry.
    """
    import redis

    from lab.core.settings import get_settings
    from lab.rag.eval_retrieval import DEFAULT_EVAL_MODEL, run_eval

    settings = get_settings()
    try:
        client = redis.from_url(settings.redis_url)
        lease_holder = client.get("lab:gpu:lease:0")
    except Exception as e:
        console.print(
            f"[yellow]could not reach Valkey[/] ({e}); refusing to run eval to avoid "
            f"clashing with a sweep we can't see. Re-run when Valkey is reachable."
        )
        raise typer.Exit(code=2) from None
    if lease_holder:
        holder = lease_holder.decode() if isinstance(lease_holder, bytes) else str(lease_holder)
        console.print(
            f"[red]GPU lease held[/] by {holder!r} — refusing to run eval. "
            f"Wait for the running sweep to finish, then retry."
        )
        raise typer.Exit(code=2)

    kb_dir = _kb_dir(name)
    if not (kb_dir / "manifest.yaml").exists():
        console.print(f"[red]no KB at[/] {kb_dir}")
        raise typer.Exit(code=2)
    summary = run_eval(kb_dir, n=n, k=k, model=model or DEFAULT_EVAL_MODEL)
    console.print(summary)


@kb_app.command("cache-stats")
def kb_cache_stats() -> None:
    """Print Phase 8 RAG cache hit/miss counters (process-local snapshot).

    Counters live in-process; this command spins up a :class:`RagCache` so the
    Valkey connection is exercised and the snapshot reflects whatever the
    current process has accumulated. For long-running services use the
    Prometheus exporter instead.
    """
    from lab.rag.cache import RagCache

    cache = RagCache()
    snap = cache.stats_snapshot()
    table = Table("counter", "value")
    for k, v in sorted(snap.items()):
        table.add_row(k, str(v))
    console.print(table)
