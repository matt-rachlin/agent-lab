# EXP-074 H4 control-violation — diagnosis + readiness verdict

Date: 2026-07-14 · Lane 2b.10 (plan-audit-remediation-campaign-2026-07-14)
Scope: CPU-only (EXP-072 owns GPU). Both checkpoints present on disk and loaded.
Artifacts in this dir: `repro_h4.py` / `repro_h4_out.json` (16 forwards, 8 seed-0 pairs ×
{tool,nontool}, base vs FT); `probe2.py` / `probe2_out.json` (tool-call probability,
placebo target pair, per-model logit scale).

## Verdict: NO-GO as pre-registered — H4 is a metric DESIGN flaw, needs a pre-reg amendment

Not NEEDS-GPU: the root cause is fully resolved on CPU with 24 forward passes; the N=8
GPU grid would only reproduce the same artifact at larger N. Not a one-line code fix: the
H4 gate cannot pass **in principle** as written, and the same confound also touches the
headline `gap` (H1). A targeted metric redefinition (below) turns this into a GO.

## Root cause (demonstrated)

**The H4 statistic `gap_nontool` differences two RAW, un-scale-matched cross-model logits
on `t_nl = "The"` (id 785), a token that is NOT either model's actual output on the control.
The base qwen3-4b checkpoint has a systematically hotter logit distribution than the
merged-FT checkpoint, so base assigns "The" a much larger raw logit than FT does — and that
per-model logit-scale difference is what the metric surfaces as a spurious +5…+19 logit
"gap". It is a metric mis-specification, not a broad SFT tool-calling effect.**

Metric: `logit_diff = logit[t_tc] − logit[t_nl]` at the last position; `gap_nontool =
logit_diff_FT − logit_diff_base = (Δlogit[t_tc]) − (Δlogit[t_nl])`.

Evidence chain (control / non-tool prompts, seed-0 pairs):

1. **The control IS behaviorally null — both models never emit a tool call.**
   `p(<tool_call>)` at the first-generation position:
   base 8e-18 … 6e-22, FT 2e-10 … 1e-10. Both astronomically negligible; `<tool_call>`
   ranks ~24k–98k out of ~151k vocab for BOTH models. Argmax on every control prompt is an
   ordinary NL word ('Total','A','Some','When','The','1',…). H4's scientific intent
   ("both answer in NL, tool-calling does not fire") is satisfied.

2. **The gap is carried entirely by `t_nl`, not `t_tc`.** Decomposition (e.g. database-query-28,
   gap=12.83): `Δlogit[t_tc]` = +2.46, `Δlogit[t_nl]` = −10.38 → gap = 2.46 − (−10.38) = 12.84.
   weather-27 (gap 12.39): tc-term −1.98, nl-term −14.38. The `<tool_call>` logit barely
   moves; the whole gap is FT assigning "The" a smaller logit than base.

3. **The cross-model gap is a GENERIC logit-scale artifact, not tool-specific.** A placebo
   target pair with nothing to do with tools — `logit["The"] − logit["Also"]` — reproduces
   the identical cross-model gap: database −11.75, weather −14.38, calc −18.94 (vs the real
   gap_nontool 12.83 / 12.39 / 19.22). Same magnitude, same sign source → the metric is
   reading a raw-logit-scale difference on "The", not a behavioral shift.

4. **Mechanism: base runs a ~1.4× hotter logit distribution than FT.** Per-model vocab
   logit std ≈ 3.2–3.5 (base) vs ≈ 2.1–2.6 (FT); max logit ≈ 38–49 (base) vs ≈ 23–26 (FT).
   Where base wants to open with "The" its raw logit is 33–46; FT's is 22–26. The gap tracks
   base's context-dependent logit["The"] magnitude exactly: calendar-08, where base
   logit["The"]=21.1 ≈ FT 21.1, has placebo gap +0.44 and the smallest gap_nontool (2.16 in
   the original trace). SFT commonly reshapes/cools the logit temperature — the FT is healthy,
   just cooler.

## Ruled out

- **Target-token resolution / typo** — token ids are correct and identical under BOTH
  tokenizers: `<tool_call>`→151657, `"The"`→785; `encode("The")==[785]`. Not the bug.
- **Chat-template drift in prompt construction** — the driver builds prompts with the BASE
  tokenizer for both models, so both see the same string. (The FT dir does ship a different
  `chat_template.jinja`, but it is not used by the driver.) The FT still correctly emits
  `<tool_call>` as argmax on all 8 tool prompts under the base template → template is
  compatible; not the bug.
- **Wrong measurement position** — logits read at `[0,-1,:]` (predicts first generated token);
  prompt ends `…</think>\n\n` with `enable_thinking=False`. On tool prompts FT's argmax at
  exactly this position IS `<tool_call>` (rank 0). Position is correct.
- **Broken / stale FT merge** — FT tool-calls correctly when tools are declared and abstains
  when they are not (p(<tool_call>)≈1e-10). The checkpoint behaves; only its logit temperature
  differs.
- **A real broad SFT effect** — rejected by (1) and (3): the FT does not raise tool-calling on
  the control in any behavioral sense; the "gap" is a raw-logit-scale artifact reproduced by a
  tool-irrelevant placebo pair.

## Blast radius beyond H4

The same cross-model raw-logit-scale confound is present in the **headline** `gap =
logit_diff_FT − logit_diff_base` on tool prompts, and hence in H1's recovery-mass
normaliser M (r_L = (patched−base)/gap). It is milder there because on tool prompts
`<tool_call>` is the argmax both models actually produce, but the gap still mixes two logit
scales. **H3 (Spearman ρ=0.99) is robust** — it is rank-based over the base-scale sufficiency
curve — which is exactly why H3 looked sound while H4 blew up. So H1/H2 point estimates
should also be treated as scale-confounded until the metric is fixed.

## Fix (requires a pre-registration amendment, not just a code edit)

The pre-reg's TOST H4 ("raw cross-model `logit_diff` within ±0.10 on the control") is
**unsatisfiable in principle** — two different checkpoints never agree to ±0.10 on the raw
logit of an off-distribution reference token. Redefine the metric so it is (a) behavioral and
(b) scale-matched across models. Concrete, minimal-change options:

1. **Scale-match before differencing (preferred, fixes headline + H4 together).** Standardize
   each model's last-position logits by that model's own vocab-logit scale (e.g. divide by the
   per-position logit std, or fit a per-model temperature) before computing `logit_diff`. This
   removes the ~1.4× temperature confound from BOTH gap and gap_nontool. Re-derive the ±0.10
   TOST margin in the standardized units.
2. **Behavioral H4 control statistic.** Replace the raw-logit control with a tool-calling
   *probability* delta: `Δp = p_FT(<tool_call>) − p_base(<tool_call>)` at the first-gen
   position, TOST against a small probability margin. On the pilot this is ≤1e-10 for both →
   trivially null, matching H4's intent. (Note: log-prob differencing does NOT help — the
   logsumexp cancels, leaving `logp[a]−logp[b] ≡ logit[a]−logit[b]`; only genuine
   temperature/scale normalization removes the artifact.)
3. **Drop the fixed off-distribution `t_nl` on the control.** "The" is a valid contrast token
   only on tool prompts (where the choice is `<tool_call>` vs a NL word). For the control use
   `logit[<tool_call>] − max_{NL} logit` or the probability form (2); a fixed `t_nl` that is
   not the model's actual opener injects context-dependent noise.

Recommended amendment: adopt (1) for the headline metric (so H1/H2/H3 are scale-clean too) and
(2) as the H4 control gate. Re-commit the pre-reg with the standardized-logit definition and the
re-derived TOST margins, then the N=8 grid is meaningful.

## Reproduction commands (CPU, ~2–3 min each, memory-capped)

```
cd /data/lab/code
systemd-run --user --scope -p MemoryMax=45G -p MemorySwapMax=0 --collect \
  .venv-interp/bin/python analysis/EXP-074/h4-diagnosis-2026-07-14/repro_h4.py
systemd-run --user --scope -p MemoryMax=45G -p MemorySwapMax=0 --collect \
  .venv-interp/bin/python analysis/EXP-074/h4-diagnosis-2026-07-14/probe2.py
```

Before (pre-reg metric, seed-0 pilot): `gap_nontool` CI **[4.88, 13.16]** vs null ±0.10 → H4 FAIL.
After understanding: the gap is a cross-model logit-temperature artifact on `t_nl`; the control
is behaviorally null (p(<tool_call>)≤1e-10, argmax = NL word in every case). Fix = scale-matched /
behavioral metric via pre-reg amendment.
