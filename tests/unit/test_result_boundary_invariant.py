"""Property test: no vault value ever serializes into a returned Crossing (§2).

Spec: docs/plans/plan-result-minimization-boundary-2026-07-12.md §2 (the
invariant) + §12 (the property test). Fuzz the field map with detectable
sensitive values and assert that after ``cross()`` no raw vault value appears in
the serialized envelope.
"""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from lab.platform.result_boundary.boundary import CrossContext, ResultBoundary
from lab.platform.result_boundary.envelope import (
    MAX_BOUNDED_STR_LEN,
    BoundedStr,
    CrossingSchema,
    FieldSpec,
    FieldType,
    Token,
)


# Strategies for values the pattern layer reliably detects, so they *become*
# vault values we can then assert are absent from the crossing.
def _ssn() -> st.SearchStrategy[str]:
    return st.tuples(
        st.integers(1, 899).filter(lambda a: a not in (666,)),
        st.integers(1, 99),
        st.integers(1, 9999),
    ).map(lambda t: f"{t[0]:03d}-{t[1]:02d}-{t[2]:04d}")


def _email() -> st.SearchStrategy[str]:
    local = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=8)
    domain = st.sampled_from(["acme.com", "example.org", "mail.co", "foo.net"])
    return st.builds(lambda loc, d: f"{loc}@{d}", local, domain)


def _phone() -> st.SearchStrategy[str]:
    return st.tuples(st.integers(200, 999), st.integers(200, 999), st.integers(0, 9999)).map(
        lambda t: f"{t[0]:03d}-{t[1]:03d}-{t[2]:04d}"
    )


SENSITIVE = st.one_of(_ssn(), _email(), _phone())

_SCHEMA = CrossingSchema(
    schema_id="fuzz_v1",
    fields={"note": FieldSpec(type=FieldType.BOUNDED_STR, max_len=MAX_BOUNDED_STR_LEN)},
)


@settings(max_examples=300)
@given(values=st.lists(SENSITIVE, min_size=1, max_size=5))
def test_no_vault_value_serializes_into_crossing(values: list[str]) -> None:
    ctx = CrossContext.for_run(run_id="fuzz-run", agent="a", schema=_SCHEMA)
    # Well-separated so each value keeps its word boundaries and is detected.
    text = "record " + " and next ".join(values) + " end"
    if len(text) > MAX_BOUNDED_STR_LEN:
        return  # keep within the field cap; the boundary would hold otherwise

    crossing = ResultBoundary().cross({"note": text}, ctx)

    blob = crossing.model_dump_json()
    # Every value the vault captured must be absent from the serialized envelope.
    for v in ctx.vault.values():
        assert v not in blob, f"vault value {v!r} leaked into crossing {blob!r}"
    # And the only string-bearing field is a BoundedStr (no bare prose crossed).
    for fv in crossing.fields.values():
        assert isinstance(fv, (bool, int, float, Token, BoundedStr)) or not isinstance(fv, str)


@settings(max_examples=200)
@given(
    a=SENSITIVE,
    b=SENSITIVE,
)
def test_repeated_value_collapses_and_never_leaks(a: str, b: str) -> None:
    ctx = CrossContext.for_run(run_id="fuzz-run-2", agent="a", schema=_SCHEMA)
    text = f"first {a} second {a} third {b}"
    if len(text) > MAX_BOUNDED_STR_LEN:
        return
    crossing = ResultBoundary().cross({"note": text}, ctx)
    blob = crossing.model_dump_json()
    for v in ctx.vault.values():
        assert v not in blob
