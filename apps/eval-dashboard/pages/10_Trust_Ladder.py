"""ADR-008 Trust-Ladder Explorer.

A visual audit surface over the result-trust lifecycle: the level distribution
across ``experiment_runs``, a retrospective scan for illegal transitions under
the ADR-008 edge policy, signature coverage of the integrity-critical
(``verified``/``finding``) promotions, and per-run promotion timelines.

This is the visual counterpart of ``lab audit trust``. The legality verdicts
and signature checks are computed with the *live* ``lab.platform.trust`` policy
(imported lazily) so the page can never disagree with what is enforced on new
writes. Everything here is read-only.
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import streamlit as st

# Make `lib` importable when streamlit launches us from any cwd.
_APP_DIR = Path(__file__).resolve().parent.parent
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

from lib import db, trust_view  # noqa: E402

st.set_page_config(page_title="Trust Ladder", layout="wide")
st.title("ADR-008 Trust-Ladder Explorer")
st.caption(
    "Result-trust lifecycle audit: level distribution, illegal-edge scan, signature "
    "coverage, and per-run promotion timelines. Read-only; the visual counterpart of "
    "`lab audit trust`. Ladder: raw -> validity_passed -> reliability_confirmed -> "
    "verification_attempted -> verified -> finding."
)

if not db.pg_healthy():
    st.error(
        "Postgres is not reachable (LAB_PG_DSN). The trust ladder reads "
        "`experiment_runs` + `trust_transitions` directly — cannot render."
    )
    st.stop()

if not trust_view.trust_engine_available():
    st.warning(
        "`lab.platform.trust` is not importable in this environment, so the ADR-008 "
        "**edge policy** and **signature verification** are unavailable — the level "
        "distribution below is still exact, but illegal-edge and signature panels are "
        "degraded. Launch the dashboard via `uv run` from the lab repo to enable them."
    )


def _fmt_ts(ts: datetime | None) -> str:
    return ts.strftime("%Y-%m-%d %H:%M") if ts is not None else "-"


# ---------------------------------------------------------------------------
# Caches — short TTL; this is an audit surface, freshness matters more than speed
# ---------------------------------------------------------------------------


@st.cache_data(ttl=30)
def _dist() -> list[trust_view.LevelBar]:
    return trust_view.ordered_distribution()


@st.cache_data(ttl=30)
def _illegal() -> trust_view.IllegalEdgeScan:
    return trust_view.scan_illegal_edges()


@st.cache_data(ttl=30)
def _sig() -> trust_view.SignatureStatus:
    return trust_view.signature_status()


@st.cache_data(ttl=30)
def _runs() -> list[trust_view.RunOption]:
    return trust_view.runs_with_transitions()


# ===========================================================================
# 1. Level distribution — the ladder funnel
# ===========================================================================

st.header("Trust-level distribution")
bars = _dist()
by_level = {b.level: b.count for b in bars}
total_runs = sum(b.count for b in bars)

# The raw -> validity_passed -> verified -> finding funnel with retention deltas.
funnel_levels = ["raw", "validity_passed", "verified", "finding"]
cols = st.columns(len(funnel_levels))
prev: int | None = None
for col, lvl in zip(cols, funnel_levels, strict=True):
    n = by_level.get(lvl, 0)
    delta = None
    if prev is not None and prev > 0:
        delta = f"{n / prev * 100:.0f}% of prior rung"
    col.metric(lvl, f"{n:,}", delta=delta, delta_color="off")
    prev = n
st.caption(f"{total_runs:,} experiment runs total. Retention is share of the previous rung.")

st.bar_chart(
    {"level": [b.level for b in bars], "runs": [b.count for b in bars]},
    x="level",
    y="runs",
    height=260,
)

off_ladder = [b for b in bars if not b.in_ladder]
if off_ladder:
    st.warning(
        "Off-ladder trust level(s) present (not part of the ADR-008 ladder): "
        + ", ".join(f"`{b.level}` ({b.count:,})" for b in off_ladder)
    )

st.divider()

# ===========================================================================
# 2. Illegal-edge alert panel — the integrity surface
# ===========================================================================

st.header("Illegal-edge scan")
scan = _illegal()

if not scan.available:
    st.info(scan.error or "Edge-policy engine unavailable; illegal-edge scan skipped.")
elif scan.total_illegal == 0:
    st.success(
        f"No illegal transitions. All {scan.scanned:,} recorded transitions satisfy the "
        "ADR-008 edge policy (`_edge_allowed`). Human overrides are legal by design and "
        "are audited in-row."
    )
else:
    st.error(
        f"{scan.total_illegal:,} ILLEGAL transition(s) found among {scan.scanned:,} scanned. "
        "These edges violate the ADR-008 ladder (e.g. a skipped rung, an auto-downgrade, or "
        "a non-human promotion that should require review). Edge enforcement gates new writes "
        "only — anything here predates enforcement or bypassed it at the DB layer. Investigate."
    )
    illegal_rows = [
        {
            "id": e.id,
            "run_id": e.run_id,
            "from": e.from_level if e.from_level is not None else "(none)",
            "to": e.to_level,
            "actor": e.actor,
            "human?": "yes" if e.is_human else "no",
            "when": _fmt_ts(e.created_at),
        }
        for e in scan.edges
    ]
    st.dataframe(illegal_rows, hide_index=True, use_container_width=True)
    if scan.total_illegal > len(scan.edges):
        st.caption(f"Showing first {len(scan.edges):,} of {scan.total_illegal:,}.")

st.divider()

# ===========================================================================
# 3. Signature coverage — verified/finding promotions
# ===========================================================================

st.header("Signature coverage")
sig = _sig()
st.caption(
    "ADR-008 signature/human-gates the `finding` rung specifically: a promotion to `finding` "
    "requires an audited human decision or a valid authorized signature. `verified` is the rung "
    "findings are promoted from and is not signature-gated. Coverage below spans both rungs; the "
    "hard violation is scoped to unattested findings."
)

m1, m2, m3, m4 = st.columns(4)
m1.metric("verified/finding promotions", f"{sig.total_promotions:,}")
cov = (sig.signed / sig.total_promotions * 100) if sig.total_promotions else 0.0
m2.metric("carry a signature", f"{sig.signed:,}", delta=f"{cov:.0f}% coverage", delta_color="off")
if sig.keyring_configured and sig.valid is not None:
    m3.metric("signature VERIFIES", f"{sig.valid:,}", help="Valid against an authorized key.")
else:
    m3.metric("signature VERIFIES", "n/a", help="No keyring configured — cannot verify.")
m4.metric("finding promotions", f"{sig.findings_total:,}")

# Hard ADR-008 violation: a `finding` recorded with neither a signature nor a
# human decision. This is the truly prominent integrity failure.
if sig.findings_unattested > 0:
    st.error(
        f"{sig.findings_unattested:,} `finding` promotion(s) are UNATTESTED — recorded with "
        "neither a signature nor a human decision. ADR-008 requires `is_human=True` or a valid "
        "authorized signature to reach `finding`. These must be investigated."
    )
elif sig.findings_total > 0:
    st.success(
        f"All {sig.findings_total:,} `finding` promotion(s) are attested (signed and/or human)."
    )
else:
    st.info("No `finding` promotions recorded yet.")

# Keyring / verification state.
if not sig.engine_available:
    st.info("Policy engine unavailable — signature verification skipped.")
elif not sig.keyring_configured:
    st.warning(
        "No keyring configured (`LAB_TRUST_SIGNING_KEYS` unset). Any signatures are recorded but "
        "**unverified** — keyless interim operation. Set a keyring to enforce and verify."
    )
elif sig.valid is not None and sig.valid < sig.signed:
    st.error(
        f"{sig.signed - sig.valid:,} signed promotion(s) do NOT verify against any authorized "
        f"key ({sig.keyring_size} key(s) loaded). This is an integrity failure — a signature "
        "that does not validate must not be trusted."
    )
else:
    st.success(
        f"Keyring configured ({sig.keyring_size} key(s)); all {sig.signed:,} signed promotions "
        "verify."
    )

if sig.unsigned > 0:
    st.caption(
        f"{sig.unsigned:,} of {sig.total_promotions:,} verified/finding promotions carry no "
        "signature. Expected for `verified` (not signature-gated); only unattested `finding` "
        "promotions (above) are a violation."
    )

st.divider()

# ===========================================================================
# 4. Per-run promotion timeline
# ===========================================================================

st.header("Run promotion timeline")
runs = _runs()
if not runs:
    st.info("No runs have recorded transitions yet.")
    st.stop()

labels = {
    f"{r.run_id}  —  {r.n_transitions} step(s), now: {r.current_level or '?'}": r.run_id
    for r in runs
}
picked_label = st.selectbox("Select a run", list(labels.keys()))
picked_run = labels[picked_label]

timeline = trust_view.run_timeline(picked_run)
if not timeline:
    st.info("No transitions for the selected run.")
    st.stop()

st.caption(f"`{picked_run}` — {len(timeline)} transition(s), chronological.")
for step in timeline:
    frm = step.from_level if step.from_level is not None else "(genesis)"
    badges: list[str] = []
    if step.legal is False:
        badges.append(":red[**ILLEGAL EDGE**]")
    if step.is_human:
        badges.append(":orange[human override]")
    if step.to_level in trust_view.PROMOTION_LEVELS:
        badges.append(":green[signed]" if step.signed else ":red[**UNSIGNED**]")
    badge_str = "  ·  ".join(badges)
    header = f"**{frm} -> {step.to_level}**  ·  `{step.actor}`  ·  {_fmt_ts(step.created_at)}"
    if badge_str:
        header += f"  ·  {badge_str}"
    st.markdown(header)
    if step.reason:
        st.caption(f"reason: {step.reason}")
    st.markdown("---")
