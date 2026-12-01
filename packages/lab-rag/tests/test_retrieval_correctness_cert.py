"""CI regression guard: the real-path retrieval-correctness cert must stay green.

Runs ``scripts/certify_rag_retrieval.py``'s build + query against a real ephemeral
lancedb KB and asserts both planted chunks (dense-only + sparse-only) are retrieved
via the correct leg. A regression to the lancedb ``to_arrow()`` 10-row cap makes the
sparse-only chunk (planted beyond row 10) vanish → this test goes red.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_CERT_PATH = _REPO_ROOT / "scripts" / "certify_rag_retrieval.py"


def _load_cert() -> object:
    spec = importlib.util.spec_from_file_location("_rag_retrieval_cert", _CERT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_retrieval_correctness_cert_passes(tmp_path: Path) -> None:
    cert = _load_cert()
    from lab.rag.embedder import tokenize_for_bm25

    query_text = "locate the zqxwvtoken record"
    rare = next((t for t in tokenize_for_bm25(query_text) if "zqxwv" in t), "zqxwvtoken")

    kb_dir = tmp_path / "kb"
    kb_dir.mkdir()
    cert.build_kb(kb_dir, rare)  # type: ignore[attr-defined]
    result = cert.run(kb_dir, query_text)  # type: ignore[attr-defined]

    assert result["passed"], result["checks"]
    # The specific 10-row regression guard: the sparse-only chunk lives beyond row
    # 10 and is dense-excluded, so it is retrievable ONLY via the full-corpus scan.
    assert result["checks"]["sparse_only_retrieved"]
    assert result["checks"]["sparse_only_via_sparse_leg"]
    assert result["total_rows"] > 10


def test_cert_is_falsifiable_under_the_10_row_cap(tmp_path: Path) -> None:
    """Prove the cert is not vacuous: simulate the to_arrow(10) cap and confirm the
    sparse-only chunk vanishes and the cert fails."""
    cert = _load_cert()
    import lab.rag.index as idx
    from lab.rag.embedder import tokenize_for_bm25

    query_text = "locate the zqxwvtoken record"
    rare = next((t for t in tokenize_for_bm25(query_text) if "zqxwv" in t), "zqxwvtoken")

    original = idx._bm25_scan

    def _capped(rows: list[dict[str, object]], query_text: str, k: int) -> list[tuple[int, float]]:
        return original(rows[:10], query_text, k)  # the regression: only first 10 rows

    idx._bm25_scan = _capped
    try:
        kb_dir = tmp_path / "kb"
        kb_dir.mkdir()
        cert.build_kb(kb_dir, rare)  # type: ignore[attr-defined]
        result = cert.run(kb_dir, query_text)  # type: ignore[attr-defined]
    finally:
        idx._bm25_scan = original

    assert not result["checks"]["sparse_only_retrieved"], "sparse_only should vanish under the cap"
    assert not result["passed"], "cert must go red on the regression"
