---
doc_id: runbook-contamination-probe-methodology
title: 'Contamination probe: lab methodology for paired orig/perturbed eval'
zone: lab
kind: guide
status: active
owner: m
created: '2026-06-17'
last_updated: '2026-07-10'
last_verified: '2026-06-17'
tags:
- lab
- guide
- contamination
- adr-004
- pacost
- methodology
depends_on:
- kind: doc
  target: runbook-contamination-probe
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: f-018-tb2-gemma4-terminus2-1800s-not-viable
- kind: doc
  target: f-024-hard-n8-ft-confirms-h3-mem
- kind: doc
  target: f-026-exp-029-cloud-bakeoff-preliminary
---

# Contamination probe: lab methodology for paired orig/perturbed eval

> **Split-doc pair.** This is the *methodology* half. The *harness usage*
> half (`lab eval contam` commands, flags, outputs) is
> [contamination-probe.md](contamination-probe.md).

**Pattern (ADR-004 §F12 amendment).** Any FT or eval suite whose
contents may overlap a model's training mix MUST run a paired
orig/perturbed contamination probe at **n ≥ 100 stratified by
category**, with the per-suite probe outcome attached to the finding
before importance can exceed 5.

The probe is structurally PaCoST (Liu et al., EMNLP'24,
arXiv:2410.10880) adapted to the lab's `lab.eval` framework: each
benchmark item gets a semantics-preserving perturbation, the model
is scored on both versions, and a per-model "contamination delta" is
the lead diagnostic.

## Why the lab makes the choice

Three options for contamination defense:

1. **Trust the benchmark vendor.** Common — and where the field's
   reproducibility crisis sits. Vendor claims of "post-cutoff" or
   "held-out" routinely fail to survive paired probes (PaCoST,
   PhantomWiki, MMLU-CF). The lab assumes the failure mode is the
   default.
2. **Withhold the benchmark itself.** Effective in principle, but
   prohibits open replication and binds the lab to single-vendor
   eval custody. Cleared as too strong for a research lab.
3. **Paired orig/perturbed at n ≥ 100 per category.** Adopt as
   default. Pre-register the perturbation recipe, fix n ≥ 100, score
   both, and publish the delta alongside the original metric.

The lab picks option 3 because contamination is rarely a clean
binary; it's a *spectrum* (verbatim memorization at one end,
generalization at the other). A delta > 0 with statistical
significance is evidence of contamination; a delta ≤ 0 is evidence
of robustness. Either outcome is publishable; only the
unmeasured case is unethical.

## The lab's specific recipe

For each eval suite, the contamination probe pre-reg must specify:

1. **The pairing function** — what "semantically equivalent
   perturbation" means for this suite.
   - BFCL: re-name parameters in tool schemas (PaCoST §3.1).
   - SWE-Bench: re-name local variables in patched files
     (PhantomWiki §4).
   - Q&A / freeform: paraphrase via a separate small model under
     human review (`mistral-7b-instruct`, n samples spot-checked
     by m before commit).
2. **The stratification** — categories that must each get ≥ n/k
   pairs (k = category count). Avoids contamination hiding in a
   minority slice.
3. **The score function** — same scorer used for the headline
   metric; pass-fail on both halves of the pair.
4. **The decision rule** — `delta_thresh = 0.05` default. If
   `pass_rate(orig) - pass_rate(perturbed) > delta_thresh` with
   bootstrap CI excluding 0, suite is **flagged contaminated** for
   that model. Importance cap 5 applies until probe runs.

## How the lab implements it

- `lab.eval.builtin.paired_perturbation_check` evaluator (planned;
  not yet built — see §Status below).
- Probe runs are pre-registered the same way as the parent
  experiment: pre-reg doc + commit.
- Result lands in `eval_results` joined to a sidecar
  `contamination_probe_runs` table keyed by `(experiment_slug,
  model_id, category)`.
- `lab analyze contamination <SLUG>` (planned CLI) produces the
  per-model per-category delta table.

## Where the lab differs from published practice

PaCoST and PhantomWiki publish probes as one-off papers; MMLU-CF
ships a "clean-fork" of the benchmark. The lab's approach combines
both — probe is a **standing requirement** of any high-importance
finding, AND the probe results are themselves a finding (the delta
table is the data product).

Mortega et al.'s 2026 review of contamination practices in
agent-eval papers (`arXiv:2606.04127`) finds ~12% of agent papers
report any contamination probe at all, and < 3% report a stratified
probe at n ≥ 100. The lab's default is the > 97th percentile
practice.

## When NOT to use this rule

- **Synthetic benchmarks generated post-cutoff.** PhantomWiki-style
  benches whose items are generated after the model's training
  cutoff (the lab's own `phantom-arch-v1` is in this category) are
  contamination-immune by construction. A probe is welcome but not
  required.
- **Vendor-attested held-out splits with cryptographic proof.**
  Anthropic and OpenAI have published held-out eval splits with
  hash commitments; treat these as contamination-clear for the
  declared scope only. Out-of-scope use still requires a probe.
- **Pure latency / throughput suites.** The probe protects
  *accuracy* claims; if the deliverable is a tokens/s number, the
  probe adds nothing.

## Status (2026-06-17)

- **ADR-004 §F12 amendment** — landed (commit 28f72a7, n=100 floor
  + BH-FDR for multi-comparison probes).
- **Evaluator implementation** — not yet built. Tracked in
  2026-06-17 action list as item C7.
- **CLI subcommand** (`lab analyze contamination`) — not yet built.
  Tracked as item D4.
- **Probe-required findings backlog** — F-018, F-024, F-026 all
  hold importance ≥ 6 and were authored pre-amendment. Backlog
  re-probe is item F7.

## Publication potential

The combination of:

- Paired probe required at n ≥ 100 for every high-importance
  finding (this rule)
- Sidecar `contamination_probe_runs` table making probe results
  first-class lab data (ADR-004 §F12)
- The `lab analyze contamination` CLI making the delta the data
  product, not the byproduct

is a meaningfully stronger discipline than the dominant lab
practice. A short methods note titled *"Contamination as a
First-Class Eval Output"* paired with the authority-union runbook
([[runbook-authority-union-trust-pattern]]) would make a credible
SAE-2026 or RIGEL'26 short-paper submission.
