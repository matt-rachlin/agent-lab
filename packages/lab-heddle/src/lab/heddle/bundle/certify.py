"""Report-card ORCHESTRATION — run a Bundle's eval suite → mint + attach a Certificate.

This is the orchestration layer of the pre-deployment report card (ADR-079 Bundle +
ADR-009 scoreboard + ADR-008 trust). It was originally authored in ``lab.cli.report_card``;
it is re-homed here because it needs the heavy machinery the pure core
(:mod:`lab.heddle.bundle.report_card`) deliberately does not import —
:mod:`lab.analyze.scoreboard` (the row-id contract + tier gate) and
:mod:`lab.platform.certification` (the ladder-correct, evidence-validated trust promotion).
Both are now LEGAL downward imports (``lab-heddle`` depends on ``lab-sweep`` and
``lab-platform``; ADR-017 layer order puts both BELOW ``lab.heddle``), so the orchestration
lives inside heddle instead of one layer up — closing the W1 ADR-017 violation without
losing the adversarial-review fixes.

The flow (:func:`run_report_card`):

1. A :class:`SuiteRunner` runs the eval suite against the Bundle and returns a
   :class:`SuiteRunReport` (tier status, current run-trust rung, run id, mlflow link).
2. Mint the scoreboard row id via :func:`lab.analyze.scoreboard.mint_row_id`, keyed on the
   **evidence's own config hash** (``report.run_config_hash``) — the cell that actually
   produced the verdict — so ``scoreboard_row`` resolves back to a real ADR-009 row. (It
   is NOT keyed on the Bundle's manifest digest: that is a different namespace and would
   dangle. The certified digest is separately excluded — it does not exist until the
   certificate is attached below.)
3. If the tier passed and the run is below the target rung, attempt the ``verified``
   promotion through :func:`lab.platform.certification.promote`. ``verified`` is
   signature / ``is_human`` gated and ceiling-capped (a cloud-tier or non-pre-registered
   run cannot reach it) — a refusal is **surfaced** in ``axis_detail``, never raised
   opaquely, so a capable-but-unverifiable run still gets an honest certificate.
4. Build the :class:`~lab.heddle.bundle.SuiteOutcome`, mint the certificate, and attach it
   — which mints a NEW Bundle digest (the manifest is frozen + content-addressed).

The default live-DB runner (:class:`_ScoreboardSuiteRunner`) **scrapes** the verified
scoreboard and is deliberately fail-closed (see its docstring): the PROPER runner runs a
FRESH eval of the Bundle's exact body + model + config — producing a run with a known
``config_hash`` — rather than reusing pre-existing same-base-model scoreboard rows. That
fresh-eval runner is the follow-on; until a Bundle→config binding exists the scrape path
refuses on any ambiguity (TS-10) instead of blending configs of one base model.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, cast

from lab.heddle.bundle.manifest import AgentSystemBundle
from lab.heddle.bundle.report_card import (
    RunTrustRung,
    SuiteOutcome,
    TierStatus,
    attach_certificate,
    build_certificate,
)

from lab.analyze import scoreboard
from lab.platform import certification
from lab.platform.trust import TRUST_LEVELS


@dataclass(frozen=True)
class SuiteRunReport:
    """What a :class:`SuiteRunner` reports back from running one eval suite.

    ``run_trust`` is the run's CURRENT six-rung ADR-008 level (before any report-card
    promotion). ``run_id`` + ``run_config_hash`` are the promotion-evidence keys (the run's
    own config hash, distinct from the Bundle digest used for the scoreboard row).
    ``battery_verdict`` is the ADR-042 battery disposition (``holds`` is required to reach
    ``verified``). ``model`` + ``tier`` feed the scoreboard row id.
    """

    model: str
    tier: str
    tier_status: TierStatus
    run_trust: RunTrustRung
    run_id: str
    mlflow_run: str | None = None
    run_config_hash: str | None = None
    battery_verdict: str = "holds"
    axis_detail: tuple[str, ...] = field(default_factory=tuple)


class SuiteRunner(Protocol):
    """Runs one eval suite against a Bundle and reports the outcome.

    Implementations range from a live scoreboard/DB reader (the ``certify`` CLI default) to
    a pure stub (tests). ``run`` must be side-effect-free w.r.t. the Bundle.
    """

    def run(self, bundle: AgentSystemBundle, *, suite: str) -> SuiteRunReport: ...


def _rung_rank(rung: str) -> int:
    """Ordinal of a run-trust rung in the ADR-008 ladder; unknown floors to 0."""
    try:
        return TRUST_LEVELS.index(rung)
    except ValueError:
        return 0


def run_report_card(
    bundle: AgentSystemBundle,
    *,
    suite: str,
    runner: SuiteRunner,
    real_drive: str | None = None,
    signature: str | None = None,
    promote_trust_to: str = "verified",
) -> tuple[AgentSystemBundle, SuiteOutcome]:
    """Run the report card end-to-end: eval → row-id → (promote) → certificate → attach.

    Returns ``(certified_bundle, outcome)``. The certified Bundle carries a fresh digest;
    the original Bundle is unchanged (attaching is a copy). A trust-promotion refusal is
    recorded in ``outcome.axis_detail`` and leaves the run at its reported rung — the
    certificate is still minted (verdict reflects the un-promoted trust).
    """
    report = runner.run(bundle, suite=suite)

    # The scoreboard row id keys on the EVIDENCE's config hash — the (model, config_hash,
    # tier) cell that produced tier_status/run_trust/run_id — so the id resolves back to a
    # real ADR-009 row. Keying it on the Bundle manifest digest (a different namespace)
    # would dangle; that was the review's MEDIUM finding.
    if report.run_config_hash is None:
        raise ValueError(
            "SuiteRunReport.run_config_hash is required to mint a resolvable scoreboard row "
            "(the report card certifies a specific config, not a base model)"
        )

    row_id = scoreboard.mint_row_id(
        model=report.model, config_hash=report.run_config_hash, tier=report.tier
    )

    run_trust: RunTrustRung = report.run_trust
    axis_detail = list(report.axis_detail)

    if (
        promote_trust_to
        and report.tier_status == "pass"
        and _rung_rank(run_trust) < _rung_rank(promote_trust_to)
    ):
        try:
            written = certification.promote(
                certification.PromotionEvidence(
                    run_id=report.run_id,
                    suite_id=suite,
                    verdict=report.battery_verdict,
                    config_hash=report.run_config_hash,
                ),
                target_level=promote_trust_to,
                signature=signature,
            )
            if written:
                run_trust = cast(RunTrustRung, promote_trust_to)
        except (certification.PromotionRefused, ValueError) as exc:
            # verified is signature/is_human-gated + ceiling-capped: surface the reason,
            # do not fail the report card. The certificate reflects the un-promoted rung.
            axis_detail.append(f"trust promotion to {promote_trust_to!r} refused: {exc}")

    outcome = SuiteOutcome(
        eval_suite=suite,
        scoreboard_row=row_id,
        run_trust=run_trust,
        tier_status=report.tier_status,
        mlflow_run=report.mlflow_run,
        real_drive=real_drive,
        axis_detail=tuple(axis_detail),
    )
    cert = build_certificate(outcome)
    certified = attach_certificate(bundle, cert)
    return certified, outcome


def _bundle_config_hash(bundle: AgentSystemBundle) -> str | None:
    """The verified-scoreboard config identity this Bundle is bound to, or ``None``.

    The ASB manifest carries NO config hash today (``manifest.py`` is a frozen schema),
    so there is no way to bind a Bundle to a *specific* verified scoreboard cell — this
    returns ``None``, which makes :class:`_ScoreboardSuiteRunner` fail closed (it refuses
    rather than blend configs of one base model). The seam: when a Bundle→config binding
    lands (e.g. the fresh-eval runner stamps the run's ``config_hash`` into the manifest),
    resolve and return it here.
    """
    return None


class _ScoreboardSuiteRunner:
    """Live-DB **scrape** runner over the ADR-009 verified scoreboard — deliberately
    fail-closed.

    It reads the verified eval rows for the Bundle's base model, then requires the Bundle
    to map to a SINGLE verified ``(model, config_hash)`` cell (its own config identity,
    :func:`_bundle_config_hash`). If the Bundle cannot be uniquely mapped — which is the
    case for every Bundle today, since the manifest carries no config hash — it RAISES
    rather than cherry-pick "any passing config for the base model." Cherry-picking would
    re-introduce the fictional-deployable blend the scoreboard's TS-10 grain forbids (one
    entry per ``(model, config_hash)``): a Bundle could inherit a ``deployable`` verdict
    from an UNRELATED config of the same base model.

    The PROPER runner (follow-on) runs a FRESH eval of the Bundle's exact body + model +
    config, producing a run with a known ``config_hash`` that binds the evidence to the
    thing being deployed. This scrape path is a stopgap that stays honest by refusing on
    any ambiguity. Requires a live Postgres with a populated verified scoreboard.
    """

    def __init__(self, tier: str) -> None:
        self._tier = tier

    def run(self, bundle: AgentSystemBundle, *, suite: str) -> SuiteRunReport:
        model = bundle.model.default
        tier_cfg = next((t for t in scoreboard.TIERS if t.name == self._tier), None)
        if tier_cfg is None:
            raise ValueError(
                f"unknown tier {self._tier!r}; known: {[t.name for t in scoreboard.TIERS]}"
            )

        rows = scoreboard.query_verified_rows()
        entries = [e for e in scoreboard.build_entries(rows) if e.model == model]

        # Fail closed: require the Bundle's OWN config to map to exactly one verified cell.
        # Never pick "a passing config for the base model" — that blends configs (TS-10).
        bound = _bundle_config_hash(bundle)
        matches = [e for e in entries if bound is not None and e.config_hash == bound]
        if len(matches) != 1:
            raise ValueError(
                "cannot certify: Bundle config not uniquely identified in the verified "
                "scoreboard — report-card must not blend configs of one base model (TS-10). "
                "Run a fresh eval of the Bundle's exact body+model+config (a run with a "
                "known config_hash) instead of scraping same-base-model scoreboard rows."
            )
        chosen = matches[0]

        # entry_row pairs the shared row-id contract with the tier verdict for THIS cell —
        # the same id run_report_card mints from report.run_config_hash (resolvable).
        _row_id, chosen_verdict = scoreboard.entry_row(chosen, tier_cfg)
        run_id, run_trust = self._resolve_run(model, chosen.config_hash)
        axis_detail = tuple(f"{a.axis}: {a.status} ({a.detail})" for a in chosen_verdict.axes)
        return SuiteRunReport(
            model=model,
            tier=tier_cfg.name,
            tier_status=chosen_verdict.status,
            run_trust=run_trust,
            run_id=run_id,
            run_config_hash=chosen.config_hash,
            axis_detail=axis_detail,
        )

    def _resolve_run(self, model: str, config_hash: str) -> tuple[str, RunTrustRung]:
        """The ladder-highest-trust ``(run_id, trust_level)`` for the ``(model, config)`` cell."""
        import psycopg

        from lab.core.settings import get_settings

        # No SQL ORDER BY on trust_level: it is a TEXT column, so DESC is LEXICAL, not the
        # ADR-008 ladder ('finding' would sort LAST, 'validity_passed' above
        # 'reliability_confirmed'). Fetch all candidates and rank in Python (see
        # _pick_highest_trust_run).
        sql = (
            "SELECT r.run_id, r.trust_level FROM experiment_runs r "
            "JOIN models m ON m.model_id = r.model_id "
            "WHERE m.litellm_id = %s AND r.config_hash = %s"
        )
        with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
            cur.execute(sql, (model, config_hash))
            rows = cur.fetchall()
        if not rows:
            raise ValueError(f"no run row for model {model!r} config {config_hash[:10]!r}")
        return _pick_highest_trust_run([(str(a), str(b)) for a, b in rows])


def _pick_highest_trust_run(rows: list[tuple[str, str]]) -> tuple[str, RunTrustRung]:
    """Pick the ADR-008 ladder-highest ``(run_id, trust_level)`` from candidate rows.

    Ranks by :func:`_rung_rank` (the ``TRUST_LEVELS`` ladder index), NOT lexical text —
    ``ORDER BY trust_level DESC`` on the TEXT column mis-orders the ladder (``finding``
    sorts last; ``validity_passed`` above ``reliability_confirmed``), which would
    under-state the certificate by picking a lower-trust run. Ties keep the first row.
    """
    if not rows:
        raise ValueError("no candidate runs to rank")
    best = max(rows, key=lambda r: _rung_rank(r[1]))
    return str(best[0]), cast(RunTrustRung, str(best[1]))


__all__ = [
    "SuiteRunReport",
    "SuiteRunner",
    "run_report_card",
]
