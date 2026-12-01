# Campaign disposition table (live)

Every row ends as: fixed | measured | deferred(reason) | killed | decision-recorded.
ID scheme: audit Part-4 = P0-1..P2-20; per-section = <section>-N; campaign lanes = plan §3 ids.
Seeded @ b9d78b89 (post step-zero). 1a re-seed refreshes verdicts vs live HEAD.

| id | item | disposition | evidence |
|---|---|---|---|
| P0-1 | red gate | fixed (pre-campaign) | 31861ec9 + 4b1357c5 |
| P0-2 | litellm 4000 + canary + exp072 fixtures | PARTIAL → lanes 1b | settings/env done (4b1357c5, session-3); 4 scripts + 4 fallbacks + 5 runbooks remain |
| P0-3 | push unpushed commits | fixed (pre-campaign) | origin in sync as of tonight |
| P0-4 | RAG fallout re-verify + _load_parent_text | OPEN → 1b + C3 re-runs | index.py:500 still buggy |
| P0-5 (a-g,i) | doc-truth pass | OPEN → 1c | delta-verify 2026-07-14 |
| P0-6 | EXP-014 | legacy readout LANDED (H1 supported +80pp; H2 contradicted; H3 proxy strong) → confirmatory-run decision (new slug ARCH-BENCH-002 + 4 fixes vs errored-cells-only) at post-2b checkpoint | analysis/exp-014-legacy/readout.md |
| P1-7 | diff_reviewer fixes + re-run | OPEN → 2b.3 + 2c.1 | |
| P1-8 | DEP-05 binding | fixed (pre-campaign; re-verify run → 2c.2) | 8 bodies reference ft-toolcall |
| P1-9 | verifier_stage 22 bodies | batch A+ → 2b.2; batches B/C → C3 | |
| P1-10 | mint one verified finding | → 2c.4-7 + 2e | BFCL + constraint battery path |
| P1-11 | SWE unblock (parser, run_tests, EXP-067) | → 2b.5/2b.6 + 2c.9 | |
| P1-12 | honest-measurement backlog (EXP-033/060/SGLang/BFCL-rerun) | EXP-033 → 2c.8; SGLang → 2c.11; BFCL cloud → 2c-cloud; EXP-060 → C3 (18-46h) | |
| P1-13 | pre-reg gate strengthening + stub lint | → 1d | |
| P1-14 | DR restore drill | → 1e (isolated targets) | |
| P2-15 | training track | → C3, gated D2; forgetting check ungated → 2c.2 | RM trainer needs NEW EXP identity (not EXP-036) |
| P2-16 | tau2 + MemoryBench + episodic + EXP-050b + ABC | tau2/MemoryBench/episodic/050b → C3 (050b gated D5); ABC audit → 2b.13 | |
| P2-17 | RAG track (EXP-051 chain, F-006/7 v2) | → C3 | EXP-057 explicit row |
| P2-18 | EXP-074 finish | diagnosis → 2b.10; grid → 2c.10 conditional | |
| P2-19 | paper-triage cadence + clusters | → C3 | |
| P2-20 | ops hardening (crew watch, sentinel, pueue hygiene, ratchet, gpu_lease) | sentinel+pueue → 1b; ratchet+gpu_lease+crew watch → C3 | |
| — | one-pager E router → gold | → 2a/2d + 2c.3/2c.12 | gated EXP-072 verdict |
| — | one-pager G scoreboard → gold | → 2b.1 + 2c.4-7 + 2e | inject/fault board-invisibility named |
| — | EXP-048 guardrail live eval | deferred C3 (trigger: diff_reviewer deploys) | safety-3 |
| — | EXP-075/075f | deferred C3 (trigger: research_assistant driver tier) | rag-8 |
| — | EXP-046/046b | decision-recorded (user parked 2026-06-29) | |
| — | EXP-058 held L1 arm | superseded by new local BFCL pre-reg (2b.11) | |
| — | F-021/EXP-016d (db exp 131) row transitions | superseded by fresh v0.1 path; optional C3 | |
| — | inject/fault battery drivers | deferred C3 (trigger: constraint driver proves pattern) | |
| — | RMoA/Agora | deferred (trigger: EXP-033 verdict) | mas-5 |
| — | EXP-015 GUI injection sweep | C3 candidate (admission-gated) | |
| — | EXP-053f | gated D4 | |
| — | ADR-032 stays parked; interp steering flag-not-fix | decision-recorded | safety-6, interp-5 |
| — | backup.sh: minio lab-corpora bucket uncovered (DR-drill flag 2026-07-14) | OPEN → campaign-1 quick fix or C3 | dr-drill-2026-07-14.md |
| — | audit_dataset_revisions.py self-excludes by Path(__file__) → false-fails from worktrees (1c flag) | OPEN → campaign-1 one-liner or 2b | lane-1c report |
| — | SECURITY: lab_container_run passes LAB_AGENT_RUNTIME_PG_PASSWORD via argv (plaintext in pueue status) — move to env-file injection + rotate the scoped pw | OPEN → 2b lane (small) | pueue status observation 2026-07-14 |
| P1-11b | qwen3-coder Ollama parser 500 (serving/ops, not codex) — upgrade Ollama or JSON-tool Modelfile; PREREQ to EXP-067 coder arm | OPEN → sysadmin/ml-engineer lane | analysis/exp-067-coder-parser/verdict.md |
| — | EXP-078 injection_violations evaluator crash (NoneType.__dict__ on all 160 cells) | OPEN → fix before any inject scoreboard number | analysis/exp-077/readout.md |
| — | EXP-078 forgetting VOID (decode-surface: FT reasoning_content) → re-run with lane-1d calibration wired | OPEN → re-run | analysis/exp-078/readout.md |
| — | BFCL battery PROMOTION driver for EXP-076/qwen3-8b (cand_battery_promote hardwired to wrong subjects + qwen3-8b-as-anchor circularity) | building (codex 2c-bfcl-driver) → then dispatch for verified row | dispatcher report |
| — | verify_candidate single-hop ladder bug (validity_passed->verified illegal; needs two-hop via verification_attempted) — shared latent bug, blocks ANY validity_passed run's battery promotion | fixing in driver (2e) + disposition note on verifier.py | pueue 345 crash |
