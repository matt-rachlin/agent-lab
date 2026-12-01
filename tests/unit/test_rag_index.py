"""Unit tests for lab.rag.index.

Covers: schema shape, count_rows/index_bytes on missing/empty dirs,
hybrid_query early-return when no index exists, and _bm25_scan weighting.
"""

from __future__ import annotations

from pathlib import Path

from lab.rag.index import (
    TABLE_NAME,
    _bm25_scan,
    _load_parent_text,
    _rerank_pool_signature,
    _schema,
    count_rows,
    hybrid_query,
    index_bytes,
)


def test_schema_has_all_columns():
    schema = _schema(dims=128)
    names = set(schema.names)
    expected = {
        "chunk_id",
        "source_id",
        "source_url",
        "source_sha256",
        "retrieved_at",
        "doc_path",
        "section_path",
        "byte_start",
        "byte_end",
        "text",
        "title",
        "summary",
        "keywords",
        "prerequisites",
        "vector",
        "sparse_json",
        "tokens",
        "chunk_format_version",
        "authority",
        # Phase 9 v2 parent-child columns
        "parent_chunk_id",
        "child_index",
        "is_parent",
        # Phase 11 v3 HyPE columns
        "hype_questions",
        "hype_vectors",
    }
    assert names == expected
    # vector field is a fixed-size list of float32 with the requested width
    vec_field = schema.field("vector")
    # list_(value_type, list_size) — list_size is exposed on the type
    assert vec_field.type.list_size == 128


def test_count_rows_no_index(tmp_path: Path):
    # No index/ dir at all
    assert count_rows(tmp_path) == 0
    # Empty index/ dir (no LanceDB table)
    (tmp_path / "index").mkdir()
    assert count_rows(tmp_path) == 0


def test_index_bytes_no_index(tmp_path: Path):
    assert index_bytes(tmp_path) == 0


def test_full_corpus_read_not_capped_by_lancedb(tmp_path: Path):
    """Regression: lancedb 0.19.0 Table.to_arrow() silently caps at 10 rows,
    which gutted the full-corpus BM25 scan in _stage1_candidates (only 10
    chunks were ever scored on the sparse side of every hybrid query). The
    read path (to_lance().to_table().to_pylist()) must return every row for a
    corpus larger than 10 chunks.
    """
    import lancedb

    db = lancedb.connect(str(tmp_path / "index"))
    n = 15
    data = [{"chunk_id": f"c{i}", "text": f"doc {i}", "vector": [float(i)] * 4} for i in range(n)]
    tbl = db.create_table(TABLE_NAME, data=data)
    rows = tbl.to_lance().to_table().to_pylist()
    assert len(rows) == n == tbl.count_rows()
    # Guard against silently regressing to the to_arrow() path that caps at 10.
    assert len(rows) > 10


def test_load_parent_text_fallback_not_capped_by_lancedb(tmp_path: Path):
    """Regression (same class as 0ff9790): _load_parent_text's full-scan
    fallback (taken when .search().where() is unsupported) used the buggy
    to_arrow() path, which caps at 10 rows on lancedb 0.19.0 — so a parent
    chunk beyond the first 10 rows was silently unresolvable and
    parent-expansion fell back to the child body. The fallback must scan the
    whole table via to_lance().to_table().
    """
    import lancedb

    db = lancedb.connect(str(tmp_path / "index"))
    n = 15
    # The parent lives at index 12 — past to_arrow()'s 10-row cap.
    parent_idx = 12
    data = [
        {
            "chunk_id": f"c{i}",
            "text": f"parent body {i}" if i == parent_idx else f"child {i}",
            "byte_start": i * 100,
            "is_parent": i == parent_idx,
            "vector": [float(i)] * 4,
        }
        for i in range(n)
    ]
    tbl = db.create_table(TABLE_NAME, data=data)

    class _NoSearchTable:
        """Force _load_parent_text down the full-scan fallback by making
        .search() raise, while proxying to_lance() to the real table."""

        def __init__(self, real: object) -> None:
            self._real = real

        def search(self, *a: object, **k: object) -> object:
            raise RuntimeError("SQL-style .where on .search() unsupported")

        def to_lance(self) -> object:
            return self._real.to_lance()

    result = _load_parent_text(_NoSearchTable(tbl), f"c{parent_idx}")
    assert result is not None, "parent past row 10 must be resolvable via the fallback"
    text, byte_start = result
    assert text == f"parent body {parent_idx}"
    assert byte_start == parent_idx * 100


def test_index_bytes_counts_files(tmp_path: Path):
    idx = tmp_path / "index"
    idx.mkdir()
    (idx / "a").write_bytes(b"x" * 100)
    (idx / "sub").mkdir()
    (idx / "sub" / "b").write_bytes(b"y" * 50)
    assert index_bytes(tmp_path) == 150


def test_hybrid_query_empty_kb_returns_no_hits_without_embedding(tmp_path: Path):
    """If the KB has no index at all, hybrid_query must early-return [] without
    constructing an Ollama Client (we'd see an import-level side-effect otherwise)."""
    hits = hybrid_query(tmp_path, "any question")
    assert hits == []


def test_bm25_scan_overlap_scoring():
    rows = [
        {"chunk_id": "a", "sparse_json": '{"foo": 1.0, "bar": 2.0}'},
        {"chunk_id": "b", "sparse_json": '{"baz": 5.0}'},
        {"chunk_id": "c", "sparse_json": "{}"},
        {"chunk_id": "d", "sparse_json": '{"foo": 0.5}'},
    ]
    # Query 'foo bar' matches 'a' best, then 'd', and 'b'/'c' not at all.
    out = _bm25_scan(rows, "foo bar", k=10)
    ranked_ids = [rows[i]["chunk_id"] for i, _ in out]
    assert ranked_ids[0] == "a"
    assert "d" in ranked_ids
    assert "b" not in ranked_ids
    assert "c" not in ranked_ids


def test_bm25_scan_empty_query():
    rows = [{"chunk_id": "a", "sparse_json": '{"x": 1.0}'}]
    assert _bm25_scan(rows, "", k=5) == []


def test_bm25_scan_malformed_sparse_json_ignored():
    rows = [{"chunk_id": "a", "sparse_json": "not-json-here"}]
    # Should not raise; just yield no score for that row.
    assert _bm25_scan(rows, "anything", k=5) == []


def test_table_name_constant():
    # Stable string used to look up the dataset in LanceDB.
    assert TABLE_NAME == "chunks"


def test_rerank_pool_signature_distinguishes_stage1_params():
    """The tier-2 rerank cache namespace must change when ANY stage-1 pool
    parameter changes, so reruns with different retrieval settings can't read
    each other's cached rerank order.
    """

    base_kwargs: dict = {
        "fusion": "rrf",
        "alpha": None,
        "top_k_stage1": 50,
        "filter_authority": None,
        "use_hype": False,
    }
    base = _rerank_pool_signature(**base_kwargs)
    # Identical params → identical signature (stable, cache-friendly).
    assert _rerank_pool_signature(**base_kwargs) == base
    # Each param, flipped in isolation, must move the signature.
    assert _rerank_pool_signature(**{**base_kwargs, "fusion": "alpha"}) != base
    assert _rerank_pool_signature(**{**base_kwargs, "alpha": 0.5}) != base
    assert _rerank_pool_signature(**{**base_kwargs, "top_k_stage1": 80}) != base
    assert _rerank_pool_signature(**{**base_kwargs, "filter_authority": "canonical"}) != base
    assert _rerank_pool_signature(**{**base_kwargs, "use_hype": True}) != base
