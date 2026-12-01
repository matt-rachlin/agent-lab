"""Centralized promotion API — evidence bar + ladder correctness (TS-05, TS-08).

The pure evidence-bar and ladder-path logic is DB-free; the atomic two-hop is
proven against a REAL migrated Postgres in a rolled-back transaction (no chain
pollution) — see ``test_promote_two_hop_atomic_real_db``.
"""

from __future__ import annotations

import os
import uuid

import psycopg
import pytest

from lab.platform.certification import (
    ContaminationDisposition,
    PromotionEvidence,
    PromotionRefused,
    VerificationDisposition,
    _ladder_path,
    promote,
    refusal_reasons,
)

# --------------------------------------------------------------------------- #
# Pure evidence-bar logic (no DB)
# --------------------------------------------------------------------------- #


def _holds(**kw: object) -> PromotionEvidence:
    return PromotionEvidence(run_id="r1", suite_id="bfcl-v3-ast", verdict="holds", **kw)  # type: ignore[arg-type]


def test_contamination_floor_in_sync_with_eval_module() -> None:
    """The locally-mirrored floor (ADR-017 DAG avoidance) must equal the eval one."""
    from lab.eval.contamination import CERTIFIED_MIN_N as eval_floor
    from lab.platform.certification import CERTIFIED_MIN_N as platform_floor

    assert platform_floor == eval_floor


def test_non_holds_verdict_cannot_reach_verified() -> None:
    ev = PromotionEvidence(run_id="r1", suite_id="s", verdict="artefact-suspected")
    reasons = refusal_reasons(ev, target_level="verified")
    assert any("verdict" in r for r in reasons)


def test_holds_non_ft_not_applicable_verification_ok() -> None:
    ev = _holds()  # non-FT, not_applicable verification
    assert refusal_reasons(ev, target_level="verified") == []


def test_refuted_verification_is_non_deployable() -> None:
    ev = _holds(verification=VerificationDisposition(outcome="refuted"))
    reasons = refusal_reasons(ev, target_level="verified")
    assert any("refuted" in r for r in reasons)


def test_abstained_verification_is_non_deployable() -> None:
    ev = _holds(verification=VerificationDisposition(outcome="abstained"))
    reasons = refusal_reasons(ev, target_level="finding")
    assert any("abstained" in r for r in reasons)


def test_supported_without_evidence_refused() -> None:
    ev = _holds(verification=VerificationDisposition(outcome="supported", cited_evidence=False))
    assert any("cites no evidence" in r for r in refusal_reasons(ev, target_level="verified"))


def test_supported_with_evidence_ok() -> None:
    ev = _holds(verification=VerificationDisposition(outcome="supported", cited_evidence=True))
    assert refusal_reasons(ev, target_level="verified") == []


def test_ft_adjacent_without_probe_refused() -> None:
    ev = _holds(contamination=ContaminationDisposition(ft_adjacent=True))
    assert any("no contamination probe" in r for r in refusal_reasons(ev, target_level="verified"))


def test_ft_adjacent_underpowered_probe_refused() -> None:
    ev = _holds(
        contamination=ContaminationDisposition(
            ft_adjacent=True, n_pairs=40, stratified=True, contaminated=False
        )
    )
    assert any("underpowered" in r for r in refusal_reasons(ev, target_level="verified"))


def test_ft_adjacent_unstratified_probe_refused() -> None:
    ev = _holds(
        contamination=ContaminationDisposition(
            ft_adjacent=True, n_pairs=200, stratified=False, contaminated=False
        )
    )
    assert any("not stratified" in r for r in refusal_reasons(ev, target_level="verified"))


def test_ft_adjacent_contaminated_probe_refused() -> None:
    ev = _holds(
        contamination=ContaminationDisposition(
            ft_adjacent=True, n_pairs=200, stratified=True, contaminated=True
        )
    )
    assert any("contaminated" in r for r in refusal_reasons(ev, target_level="verified"))


def test_ft_adjacent_clean_certifiable_probe_ok() -> None:
    ev = _holds(
        contamination=ContaminationDisposition(
            ft_adjacent=True, n_pairs=120, stratified=True, contaminated=False
        )
    )
    assert refusal_reasons(ev, target_level="verified") == []


def test_lower_target_has_no_deployable_bar() -> None:
    ev = PromotionEvidence(run_id="r1", suite_id="s", verdict="inconclusive")
    assert refusal_reasons(ev, target_level="verification_attempted") == []


# --------------------------------------------------------------------------- #
# Ladder path (TS-08 — the illegal single-hop bug)
# --------------------------------------------------------------------------- #


def test_ladder_two_hop_from_validity_passed() -> None:
    assert _ladder_path("validity_passed", "verified") == ["reliability_confirmed", "verified"]


def test_ladder_single_hop_from_reliability_confirmed() -> None:
    assert _ladder_path("reliability_confirmed", "verified") == ["verified"]
    assert _ladder_path("verification_attempted", "verified") == ["verified"]


def test_ladder_noop_when_already_at_target() -> None:
    assert _ladder_path("verified", "verified") == []


# --------------------------------------------------------------------------- #
# promote() refuses BEFORE any write
# --------------------------------------------------------------------------- #


def test_promote_refuses_bad_evidence_before_write() -> None:
    ev = _holds(verification=VerificationDisposition(outcome="refuted"))
    with pytest.raises(PromotionRefused):
        # conn=None would connect, but the evidence check runs first and raises.
        promote(ev, target_level="verified")


# --------------------------------------------------------------------------- #
# REAL Postgres: atomic two-hop, rolled back (no chain pollution)
# --------------------------------------------------------------------------- #


def _pg_dsn() -> str | None:
    try:
        from lab.core.settings import get_settings

        return get_settings().pg_dsn
    except Exception:
        return None


@pytest.mark.skipif(os.environ.get("LAB_SKIP_DB_TESTS") == "1", reason="DB tests disabled")
def test_promote_two_hop_atomic_real_db() -> None:
    """A validity_passed run promotes to verified via the LEGAL two-hop path,
    atomically, on a real migrated schema. Everything is rolled back."""
    dsn = _pg_dsn()
    if not dsn:
        pytest.skip("no pg_dsn configured")
    tag = uuid.uuid4().hex[:12]
    try:
        conn = psycopg.connect(dsn)
    except psycopg.OperationalError as exc:
        pytest.skip(f"Postgres unreachable: {exc}")
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO experiments (slug, title, plan_path, plan_git_sha, status) "
                "VALUES (%s,%s,%s,%s,'planned') RETURNING experiment_id",
                (f"TEST-CERT-{tag}", "cert test", "docs/exp/none.md", "deadbeef"),
            )
            exp_id = cur.fetchone()[0]
            cur.execute(
                "INSERT INTO models (publisher, name, backend, litellm_id) "
                "VALUES ('test', %s, 'local', %s) RETURNING model_id",
                (f"local/qwen3-8b-{tag}", f"qwen3-8b-{tag}"),
            )
            model_id = cur.fetchone()[0]
            cur.execute(
                "INSERT INTO tasks (suite, slug, payload) VALUES ('bfcl-v3-ast', %s, '{}') "
                "RETURNING task_id",
                (f"t-{tag}",),
            )
            task_id = cur.fetchone()[0]
            run_id = f"run-cert-{tag}"
            cur.execute(
                "INSERT INTO experiment_runs "
                "(run_id, experiment_id, model_id, task_id, config_hash, config, seed, "
                " status, trust_level, pre_registered) "
                "VALUES (%s,%s,%s,%s,%s,'{}',0,'done','validity_passed',true)",
                (run_id, exp_id, model_id, task_id, f"cfg-{tag}"),
            )

        ev = PromotionEvidence(
            run_id=run_id,
            suite_id="bfcl-v3-ast",
            verdict="holds",
            config_hash=f"cfg-{tag}",
            verification=VerificationDisposition(outcome="supported", cited_evidence=True),
        )
        # is_human=True bypasses the signing gate so this proves the ladder walk
        # in isolation; the signing gate is proven separately (test_trust_hardening).
        written = promote(ev, target_level="verified", is_human=True, conn=conn)
        assert written == ["reliability_confirmed", "verified"]

        with conn.cursor() as cur:
            cur.execute("SELECT trust_level FROM experiment_runs WHERE run_id=%s", (run_id,))
            assert cur.fetchone()[0] == "verified"
            cur.execute(
                "SELECT to_level FROM trust_transitions WHERE run_id=%s ORDER BY id", (run_id,)
            )
            assert [r[0] for r in cur.fetchall()] == ["reliability_confirmed", "verified"]
    finally:
        conn.rollback()  # discard the whole synthetic graph + transitions
        conn.close()
