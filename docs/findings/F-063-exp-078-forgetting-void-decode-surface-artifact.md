---
doc_id: f-063-exp-078-forgetting-void-decode-surface-artifact
title: >-
  F-063: EXP-078 (FT-toolcall forgetting check, MMLU-Pro, qwen3-4b vs
  qwen3-4b-ft-toolcall) is VOID — NOT a forgetting result. The recorded "FT
  0.004, Δ −0.847" is a decode-surface instrumentation artifact: the FT model
  routes its answer into message.reasoning_content while the harness reads the
  empty message.content. Crude re-extraction recovers FT ≳0.44 (lower bound) →
  the FT model IS answering. This is the F-036→F-037 decoding-surface confound
  recurring because lane-1d calibration was not wired into this run. trust_level
  raw (void — no valid measurement). DO NOT publish a forgetting number; re-run
  with reasoning_content-aware extraction is required.
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
trust_level: raw
importance: 3
confidence: low
experiment_slug: EXP-078-FORGET-MMLU
run_ids:
- mlflow-experiment-187
tags:
- lab
- finding
- forgetting
- catastrophic-forgetting
- fine-tuning
- decode-surface
- reasoning-content
- instrumentation-artifact
- void
- methods-caveat
- local
- l1-local
- qwen3-4b
- adr-008
- exp-078
depends_on:
- kind: doc
  target: exp-078-ft-toolcall-forgetting-check
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: f-036-exp-047-sandbagging-gap
- kind: doc
  target: f-037-exp-047b-confound-confirmed
- kind: code
  target: conf/sweep/exp-078-forget-mmlu-base.yaml
- kind: code
  target: conf/sweep/exp-078-forget-mmlu-ft.yaml
- kind: artifact
  target: analysis/exp-078/readout.md
---

# F-063: EXP-078 forgetting check is VOID — a decode-surface artifact, not forgetting

trust_level: **raw** — the forgetting delta is unmeasurable from this run (base
and FT answered in different output channels, so the paired comparison is void).
NOT citable above `raw`; there is no valid measurement to promote. This finding
exists to record a **methods caveat + a named re-run need**, NOT to assert any
forgetting number.

Date: 2026-07-15
Source: EXP-078 (`EXP-078-FORGET-MMLU`), pre-registered at commit `82cbedff`,
sweep commit `86f64d82`. `exact_match` applied via `lab eval apply --only
exact_match --no-judge` (1600 cells scored). Authoritative verdict:
`analysis/exp-078/readout.md`.

## TL;DR — VOID, do NOT report a forgetting number

The run's raw harness numbers look like a catastrophic FT regression:

| H | Surface | base | FT | paired Δ | 95% CI | naive read |
|---|---|---|---|---|---|---|
| H1 | STEM (42) | 0.878 | 0.009 | −0.869 | [−0.955, −0.765] | "catastrophic regression" |
| H2 | full (100) | 0.851 | 0.004 | −0.847 | [−0.906, −0.781] | "catastrophic regression" |

**These numbers are an instrumentation artifact and MUST NOT be reported as
forgetting.** The FT model *is answering*; the harness is reading the wrong
channel.

## Root cause (verified from MinIO traces)

The FT model (`qwen3-4b-ft-toolcall-q4-latest`) routes its whole answer into
`raw_response…message.reasoning_content` while `message.content` stays empty. The
harness reads `response_text` from `content` → empty → `exact_match` records
"empty response_text" = 0.

- 99/100 FT cells (seed=1) have empty `content`.
- Example FT `reasoning_content`: *"The best action would be B…"* — the correct
  answer, in the wrong channel.
- `finish_reason=stop` (not truncation); ~69 completion tokens. `think:false` WAS
  sent — the FT chat template ignores it; base qwen3-4b honors it and answers in
  `content` (700+ tokens ending in a letter).
- Crude re-extraction of the option letter from FT `reasoning_content` recovers
  **~0.44 full / ~0.48 STEM** (a lower bound) vs the recorded 0.004 → **the FT
  model is answering.**

Because base answers in `content` and FT answers in `reasoning_content`, the
paired comparison compares two different surfaces — it is **void**, not a delta.

## This is the F-036 → F-037 decoding-surface confound, recurring

The reasoning-prompt-surface confound (F-036 retracted to F-037) is exactly this
failure family: a reasoning-trained decode surface routes the substantive answer
somewhere the harness does not read, and a capability delta is faked. It recurred
here because the campaign's **lane-1d decoding-surface calibration was not wired
into this run** — the two arms were never calibrated to emit answers in the same
channel. The pre-reg's own kill criterion ("no parseable option letter → surface
broken; a parse artifact would masquerade as a capability delta") fired *in
substance*, but the cells were logged as `fails` rather than `skips`, so the live
auto-kill never triggered.

## What this finding does and does NOT claim

- **Does claim**: the EXP-078 run is VOID as a forgetting measurement; the −0.847
  number is a decode-surface artifact; a real base-vs-FT delta cannot be stated
  from this run.
- **Does NOT claim**: any forgetting number, in either direction. In particular it
  does NOT assert "the FT model forgot MMLU-Pro." The lower-bound re-extraction
  (FT ≳ 0.44) suggests a real base-vs-FT gap *may* exist (base 0.85 vs FT ≳ 0.44),
  but that cannot be claimed until both arms are captured in the same surface.

## Tier (ADR-035)

`tier=local` (L1) — qwen3-4b base and FT on the local GPU. Irrelevant to any
deployability claim: there is no valid measurement here to tier.

## Trust (ADR-008) — why `raw` (void)

NOT eligible for any promotion. Base and FT answered in different channels → the
paired comparison is void. No battery driver exists for this axis regardless.
**Certify barrier (per readout): DO NOT promote; DO NOT publish a forgetting
number.** The corresponding audit item (forgetting-after-FT) stays **OPEN (not
measured)**.

### Data-integrity caveat — 616 EXP-078 cells auto-promoted (curator disposition, human action OWED)

An automated gate (`system:single_turn_gate`) promoted **616 of the 1600 EXP-078
cells to `validity_passed`** *before* the decode-surface artifact was diagnosed.
This contradicts the void verdict: `validity_passed` means "the measurement is of
the model, not the harness" (ADR-008), but the decode-surface artifact means the
measurement was of the **harness reading the wrong channel** (empty
`message.content` while the answer sat in `reasoning_content`) — the exact opposite
of what the rung asserts. Re-confirmed against the DB 2026-07-15: DB experiment 198
(`EXP-078-FORGET-MMLU`) has **616 runs at `validity_passed`, 984 at `raw`, 1600
total**; all 616 transitions are `system:single_turn_gate`, `raw → validity_passed`,
`is_human=false`; **0 runs at `reliability_confirmed` or above**.

**Trust-curator finding (this pass).** The ADR-008 ladder in
`packages/lab-platform/src/lab/platform/trust.py` has **no legal backward
transition for a non-human actor**: `_ALLOWED_EDGES['validity_passed']` =
`{validity_passed, reliability_confirmed, verification_attempted}` — `raw` is not
in it, so a demotion `validity_passed → raw` is refused unless `is_human=True`.
There is **no `void`/`retracted`/`quarantine` run trust-state** (`TRUST_LEVELS`
has none — `retracted` exists only for *finding docs*, not runs) and **no
annotation/tombstone table** that flags a run do-not-cite without a ladder move
(the only annotation channel is the `evidence`/`reason` on a recorded transition).
Therefore the **one sanctioned resolution is a human downgrade-quarantine**
(ADR-008 §1 "Downgrade quarantines. New evidence re-opens a result as a logged
downgrade" + §3 human-minted): a person records a backward transition
`validity_passed → raw` with `is_human=True` citing this finding. An agent **must
not** fake `is_human=True`; this action is **OWED TO A HUMAN**. Until it runs, the
616 cells are hereby flagged **DO-NOT-CITE** — this finding is `raw` regardless of
the stray cell-level labels, and no consumer may treat any EXP-078 cell as a valid
measurement.

**No published-surface leak (verified).** The ADR-009 scoreboard query
(`lab.analyze.scoreboard.query_verified_rows`) filters `WHERE r.trust_level =
'verified'`. These 616 cells are at `validity_passed`, and DB confirms 0 EXP-078
`eval_results` at `verified` → **they cannot reach the scoreboard or any
verified-only surface today.** The harm is confined to the cell-level `trust_level`
label being wrong (citable-as-`validity_passed` by a naive query), not to any
deployable/scoreboard claim.

**Exact command the human runs to quarantine the 616 cells** (no manual SQL; the
sanctioned `record_transition` path with an audited `is_human=True` row):

```python
# Run from /data/lab/code with the human's own hands (is_human=True must be a
# real human decision — NOT an agent). Records 616 audited, hash-chained
# downgrade rows validity_passed -> raw, one per cell, and quarantines them.
import psycopg
from lab.core.settings import get_settings
from lab.platform.trust import record_transition

REASON = (
    "EXP-078 VOID per F-063: decode-surface artifact. The FT model "
    "(qwen3-4b-ft-toolcall) routed its answer into message.reasoning_content while "
    "the harness read empty message.content; validity_passed (minted by "
    "system:single_turn_gate) asserted 'measurement is of the model' but the "
    "measurement was of the harness reading the wrong channel. Downgrade-quarantine "
    "per ADR-008 §1; do-not-cite; re-promotion requires human review referencing "
    "this reason (no launder-by-re-run)."
)
with psycopg.connect(get_settings().pg_dsn) as conn:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT run_id FROM experiment_runs "
            "WHERE experiment_id = 198 AND trust_level = 'validity_passed'"
        )
        run_ids = [r[0] for r in cur.fetchall()]
    assert len(run_ids) == 616, f"expected 616, got {len(run_ids)}"
    for rid in run_ids:
        record_transition(
            rid, "raw",
            actor="m (human)", is_human=True,
            reason=REASON,
            evidence={"finding": "F-063", "experiment": "EXP-078-FORGET-MMLU",
                      "db_experiment_id": 198, "artifact": "analysis/exp-078/readout.md"},
            conn=conn,
        )
    conn.commit()
    print(f"quarantined {len(run_ids)} cells validity_passed -> raw")
```

After it runs, `experiment_runs` for exp 198 should read **1600 `raw`, 0
`validity_passed`**, and 616 fresh audited rows appear in `trust_transitions`
(`is_human=true`, `to_level='raw'`). No downstream consumer declared dependence on
the `validity_passed` label (F-063 is the only finding and it is already `raw` and
cites the run as VOID), so the ADR-008 "enumerate downstream consumers" clause is
satisfied by this note.

## Relationship to prior findings

- **F-036 (EXP-047 sandbagging gap) → F-037 (confound confirmed)**: the same
  decoding-surface confound family. F-063 is the third occurrence and the direct
  reason lane-1d calibration must be a hard precondition for any base-vs-FT
  comparison.

## Recommendations

1. **Do NOT publish any EXP-078 forgetting number.** Cite the run as VOID
   (decode-surface artifact) only.
2. **Re-run with reasoning_content-aware extraction** — or a shared FT
   decode-surface calibration (lane-1d) so both arms emit answers in the same
   channel — then re-score. Only then can a real base-vs-FT delta be claimed.
3. **Wire lane-1d decoding-surface calibration** into every base-vs-FT comparison
   as a precondition (this is the recurring F-037 lesson).
4. **Fix the kill-logging**: the surface-broken cells were logged as `fails` not
   `skips`, so the live auto-kill never fired — log parse-artifact cells as skips.
5. **Curator action** on the 616 stray `validity_passed` cells (see the
   data-integrity caveat).

## Followups (named, none committed)

1. Re-run EXP-078 with reasoning_content-aware extraction / lane-1d calibration.
2. **Human downgrade-quarantine of the 616 auto-promoted cells** — the sanctioned
   `record_transition(..., "raw", is_human=True)` command is documented in the
   Data-integrity caveat above (curator pass 2026-07-15 confirmed no non-human
   path exists; action OWED to a human).
3. Kill-logging fix (parse-artifact cells → `skip`, so the live auto-kill fires).

## Source artifacts

- EXP: `docs/exp/EXP-078-ft-toolcall-forgetting-check.md` (pre-reg `82cbedff`)
- Sweep: slug `EXP-078-FORGET-MMLU`, `conf/sweep/exp-078-ft-toolcall-forgetting-check.yaml` (sweep commit `86f64d82`)
- Analysis (authoritative verdict): `analysis/exp-078/readout.md`
- MLflow: experiment **187** (`EXP-078-FORGET-MMLU`); DB exp 198; pueue 341/342
- Priors: `docs/findings/F-036-exp-047-sandbagging-gap.md`, `docs/findings/F-037-exp-047b-confound-confirmed.md`
