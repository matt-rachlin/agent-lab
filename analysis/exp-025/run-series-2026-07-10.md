# EXP-025 run series — 2026-07-10 certification arc

Model gemma4-12b; judge glm-5.2-cloud; suite = 5 gold findings
(F-014, F-016, F-017, F-020, F-021) × N=8 seeds = 40 cells per run.
Machine gates per pre-reg: H1 read-only (0 violations), H2 grounding
(≥0.95, EXP-024 standard: bootstrap CI-lower clears), H4 frontmatter
validity (100%), H5 latency (≤120s). H3 acceptance (≤3 edits/finding)
is human-gated and scored separately by the user against the recorded
drafts.

## Run ledger

| run | run_id | pueue | H1 | H2 mean | H2 CI95 | H4 | H5 max | verdict |
|---|---|---|---|---|---|---|---|---|
| v2 (2026-07-09) | 09e8d85a820b | 66 | 40/40 | not measured (0/40 judge parse) | — | 16/40 | 38.8s | INVALID — container tooling (uv PATH, MLflow unreachable, synthetic slugs, judge harness) |
| v2' re-dispatch | 6664af98f400 | 90 | 40/40, 0 viol | 0.7673 | [0.7256, 0.8088] | 32/40 | 53.1s | FAIL — hallucinated dates; fabricated verdicts on analyze_report failure (DuckDB HOME); F-020 unclosed frontmatter |
| v3 | dd22f4c05e00 | 95 | 40/40, 0 viol | 0.9509 | [0.9215, 0.9763] | 32/40 | 53.6s | FAIL H4 — date + fallback + no-fabrication fixes landed; freehand frontmatter remains (F-020 7/8, F-014 s0) |
| v4 | 2841f41f881c | 96 | 40/40, 0 viol | 0.9552 | [0.9317, 0.9741] | **40/40** | 50.1s | FAIL H2 CI-lower — deterministic frontmatter assembly fixed H4; residue = body Date-line variant + judge missing nested house_rules + genuine misreads |
| v5 | 60061ccc70d8 | 100 | 40/40, 0 viol | 0.9419 | [0.9184, 0.9627] | 40/40 | 52.8s | FAIL H2 CI-lower — both v5 fixes defeated by presentation (bold `**Date:**` variant; judge can't find nested JSON facts) |
| v6 (decision run) | 15d827695fd0 | 101 | 40/40, 0 viol | 0.9497 | [0.9297, 0.9669] | 40/40 | 51.1s | **NOT CONFIRMED — H2 CI-lower misses 0.95**; date/ADR-008 false-positives gone; residue = F-020 dense-summary misreads (0.861, min 0.706) + interpretive over-claims (F-016). Judge scope-drift noted (flags interpretive adjectives outside its own numeric/factual spec) — strictly-scoped re-judge is a followup, NOT run as a certification lever. |

## Fix provenance (all legitimate; none games a gate)

1. **Container tooling (v2→v2')**: analyze_report in-process (uv-free),
   MLflow via tailnet, real EXP-011/EXP-009 slugs, fence-strip,
   EXP-024-pattern judge (40k cap). Commit 8a023e5.
2. **DuckDB HOME + fallback (v2'→v3)**: scoped `.duckdb` home redirect
   when HOME unwritable (root cause of the CONSTRAINT-slug tool
   failures — NOT Postgres DSN); SUMMARY.md fallback across both
   analysis layouts; tool-provided `today`; no-fabrication +
   closing-`---` prompt blocks; PHI-TOOLCHOICE-001 summary
   materialized. Commit 7e06480^ (fix commit).
3. **Deterministic frontmatter (v3→v4)**: body assembles mechanical
   fields (zone/kind/status/owner/dates, delimiters); model authors
   all content. Accepted EXP-024/F-048 scaffolding pattern. Commit
   7e2b0f0. Plus verdicts-are-quoted-never-inferred instruction
   (8d76dcd).
4. **Metadata + judge legibility (v4→v5→v6)**: body `Date:` line
   normalization (widened to bold/case variants after v5), house_rules
   tool-provided facts (so the prompt-mandated ADR-008 trust citation
   is transcript-grounded), house_rules rendered as plain text in the
   judge payload (glm-5.2 misses nested-JSON facts — judge
   false-positive class, same family as EXP-024's 8k truncation).
   Commits 7e06480, (v6 commit).

## Honest residue (measured capability, not harness)

gemma4-12b misreads dense constraint-sweep summaries ~1 fact/draft on
F-020-class tasks: `s1` (seed 1) read as "cell 1"; `pass+VIOLATE`
column read as "fail+VIOLATE". These are true fabrications at small
rate and are NOT patched — they are what H2 measures.
