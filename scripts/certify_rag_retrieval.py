#!/usr/bin/env python3
# LAB_GATES: exempt=labjobs reason=sub-second CPU cert, no model/GPU
# EXP_PERSISTENCE_EXEMPT  # correctness cert, not an experiment sweep
"""Real-path retrieval-CORRECTNESS cert for ``lab.rag.hybrid_query``.

Guards the class of silent failure that once gutted BM25 for ~4 days: lancedb
``Table.to_arrow()`` capped the full-corpus sparse scan at 10 rows, so any
sparse-relevant chunk beyond row 10 vanished with no error (``count_rows=20`` but
``to_arrow=10``, verified 2026-07-14; fixed to ``to_lance().to_table()``). The
existing ``eval_retrieval.py`` measures recall *quality*; nothing asserts
retrieval *correctness* — the full candidate pool is scanned and BOTH the dense
and sparse legs contribute. This cert is that falsifiable guard.

Method (the real fusion/scan code path runs for real; only the query-embedding
SOURCE is controlled, because the property under test is embedder-independent):

- Build an ephemeral KB of 20 rows (> the 10-row cap) with two planted chunks:
  * ``dense_only`` — vector == the query vector, empty sparse terms → findable
    ONLY by the dense leg.
  * ``sparse_only`` — vector orthogonal to the query, its BM25 term is the query's
    rare token → findable ONLY by the sparse leg, and inserted at table **row
    index 10** (the 11th row) so a to_arrow(10)-style regression would drop it.
- Run the real ``hybrid_query`` and assert BOTH planted chunks come back with the
  expected leg's score > 0, and the KB genuinely exceeds the cap.

A regression to the 10-row cap makes ``sparse_only`` unretrievable → this cert
goes red. Complements (does not replace) the recall-quality eval.
"""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
ARTIFACT = REPO_ROOT / "analysis" / "rag-retrieval-cert.json"

_DIMS = 8
# > top_k_stage1 (default 50) so the dense leg CANNOT return every row: the
# dense-orthogonal ``sparse_only`` is pushed out of the dense candidate pool and
# is reachable ONLY through the full-corpus sparse scan — so a to_arrow(10)-style
# cap makes it VANISH entirely (as the real bug did), not merely lose its score.
_N_ROWS = 60
_SPARSE_ONLY_ROW_INDEX = 10  # 11th row — beyond a to_arrow(10) cap


def _row(chunk_id: str, text: str, vector: list[float], sparse: dict[str, float]) -> dict[str, Any]:
    return {
        "chunk_id": chunk_id,
        "source_id": "cert",
        "source_url": "cert://kb",
        "source_sha256": "0" * 64,
        "retrieved_at": "2026-07-17T00:00:00Z",
        "doc_path": "cert/doc.md",
        "section_path": ["cert"],
        "byte_start": 0,
        "byte_end": len(text),
        "text": text,
        "title": chunk_id,
        "summary": "",
        "keywords": [],
        "prerequisites": [],
        "vector": vector,
        "sparse_json": json.dumps(sparse),
        "tokens": len(text.split()),
        "chunk_format_version": 1,
        "authority": "cert",
        "parent_chunk_id": chunk_id,  # each row is its own parent → no expansion/dedupe collapse
        "child_index": 0,
        "is_parent": True,
        "hype_questions": [],
        "hype_vectors": [],
    }


def _e(i: int) -> list[float]:
    """Unit basis vector e_i in _DIMS space."""
    v = [0.0] * _DIMS
    v[i % _DIMS] = 1.0
    return v


def _near_query(i: int) -> list[float]:
    """A vector very close to the query direction e_0 (cosine ~0.998), distinct
    per row — all clearly closer to the query than the orthogonal sparse_only."""
    v = _e(0)
    v[2 + (i % 5)] = 0.05
    return v


def _filler(i: int) -> dict[str, Any]:
    term = "widget" if i % 2 == 0 else "gadget"
    return _row(f"filler_{i:02d}", f"filler chunk {i} about {term}s", _near_query(i), {term: 1.0})


def build_kb(kb_dir: Path, query_token: str) -> None:
    from lab.rag.index import write_rows

    qvec = _e(0)  # dense query direction
    rows: list[dict[str, Any]] = []
    # Rows 0..9: dense-close fillers.
    for i in range(_SPARSE_ONLY_ROW_INDEX):
        rows.append(_filler(i))
    # Row 10: sparse_only — orthogonal to qvec (so it never enters the dense
    # top-k pool once the KB exceeds top_k_stage1), carries the query's rare token
    # so ONLY the full-corpus BM25 scan finds it, and sits beyond the 10-row cap.
    rows.append(_row("sparse_only", "an unrelated topic entirely", _e(1), {query_token: 3.0}))
    # Rows 11..N-2: more dense-close fillers (push the row count past top_k_stage1).
    for i in range(_SPARSE_ONLY_ROW_INDEX, _N_ROWS - 2):
        rows.append(_filler(i))
    # Last row: dense_only — vector == qvec (top dense hit), no query token.
    rows.append(_row("dense_only", "a paraphrase with no shared surface tokens", list(qvec), {}))
    assert len(rows) == _N_ROWS, f"expected {_N_ROWS} rows, built {len(rows)}"
    assert rows[_SPARSE_ONLY_ROW_INDEX]["chunk_id"] == "sparse_only"
    write_rows(kb_dir, rows, _DIMS)


def run(kb_dir: Path, query_text: str) -> dict[str, Any]:
    import lab.rag.index as idx
    from lab.rag.embedder import EmbedResult
    from lab.rag.index import count_rows, hybrid_query

    # Control ONLY the query-embedding source (deterministic); the fusion/scan
    # code under test is untouched.
    def _stub_embed(texts: list[str], **_kw: Any) -> EmbedResult:
        return EmbedResult(model="cert-stub", dimensions=_DIMS, vectors=[_e(0) for _ in texts])

    original = idx.embed_texts  # type: ignore[attr-defined]
    idx.embed_texts = _stub_embed  # type: ignore[attr-defined]
    try:
        total = count_rows(kb_dir)
        # k == the default stage-1 pool (50) keeps ``pool = max(top_k_stage1, k, 40)``
        # at 50 < N_ROWS(60), so the dense-orthogonal sparse_only (dense-rank ~60)
        # is genuinely excluded from the dense pool — reachable only via the sparse
        # scan. A larger k would inflate the pool to cover every row and mask the bug.
        hits = hybrid_query(kb_dir, query_text, k=50, alpha=0.5)
    finally:
        idx.embed_texts = original  # type: ignore[attr-defined]

    by_id = {h.chunk_id: h for h in hits}
    dense = by_id.get("dense_only")
    sparse = by_id.get("sparse_only")
    checks = {
        "kb_exceeds_cap": total > 10,
        "dense_only_retrieved": dense is not None,
        "dense_only_via_dense_leg": dense is not None and dense.dense_score > 0.0,
        "sparse_only_retrieved": sparse is not None,  # the 10-row regression guard
        "sparse_only_via_sparse_leg": sparse is not None and sparse.sparse_score > 0.0,
    }
    return {
        "total_rows": total,
        "sparse_only_row_index": _SPARSE_ONLY_ROW_INDEX,
        "returned_chunk_ids": sorted(by_id),
        "checks": checks,
        "passed": all(checks.values()),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=ARTIFACT)
    ap.parse_args(argv)

    from lab.rag.embedder import tokenize_for_bm25

    # A rare token the tokenizer keeps verbatim, so query and sparse_json agree.
    query_text = "locate the zqxwvtoken record"
    toks = tokenize_for_bm25(query_text)
    rare = next((t for t in toks if "zqxwv" in t), "zqxwvtoken")

    with tempfile.TemporaryDirectory(prefix="rag-cert-") as tmp:
        kb_dir = Path(tmp) / "kb"
        kb_dir.mkdir(parents=True)
        build_kb(kb_dir, rare)
        result = run(kb_dir, query_text)

    result["query_token"] = rare
    ap_out = ap.parse_args(argv).out
    ap_out.parent.mkdir(parents=True, exist_ok=True)
    ap_out.write_text(json.dumps(result, indent=2, sort_keys=True))

    for name, ok in result["checks"].items():
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    print(
        f"rag-retrieval cert: {'PASS' if result['passed'] else 'FAIL'} "
        f"(total_rows={result['total_rows']}, artifact={ap_out})"
    )
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
