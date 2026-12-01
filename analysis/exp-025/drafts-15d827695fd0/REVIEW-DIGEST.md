# EXP-025 v6 H3 review digest (run 15d827695fd0)

Gate: accept with <=3 edits per finding. For each task: the seed-0 draft vs the gold finding,
similarity ratio + the largest diverging sections. Drafts for all 8 seeds are in this dir;
seed 0 shown as representative. YOUR call is acceptance, this digest only routes attention.

## F-014 — draft/gold similarity 0.05 | draft 2386 chars vs gold 3702
- draft sections: F-NNN: Frontier cloud models establish a performance ceiling on the hard suite | TL;DR | Pre-registered hypotheses | What this means | Trust caveats per ADR-008 | Source artifacts | Followups
- gold sections:  F-014: Frontier cloud anchor on the hard suite — local is 2 tasks off frontier | TL;DR | Additional observations | Caveats

## F-016 — draft/gold similarity 0.09 | draft 3159 chars vs gold 4315
- draft sections: F-NNN: Gemma-4 12b maintains ranking but shows high variance in multi-seed runs | TL;DR | Pre-registered hypotheses | What this means | Trust caveats per ADR-008 | Source artifacts | Followups
- gold sections:  F-016: The N=8 hard-suite picture — single seeds lie by up to 6.6pp | TL;DR | Consequences | Promotion history

## F-017 — draft/gold similarity 0.08 | draft 2317 chars vs gold 5639
- draft sections: F-NNN: phi-4-reasoning tool_choice=required reveals ~45% true function-calling accuracy | TL;DR | Pre-registered hypotheses | What this means | Trust caveats per ADR-008 | Source artifacts | Followups
- gold sections:  F-017: A reasoning model scored ~1% on BFCL because of a `tool_choice` harness artefact — true function-calling accuracy is ~45% | Claim | Evidence | Fix | Caveats / limits | Implications | Open questions | Status

## F-020 — draft/gold similarity 0.06 | draft 2493 chars vs gold 6698
- draft sections: F-NNN: gemma4-12b fails tier-1 deployment gate due to tool usage violations | TL;DR | Pre-registered hypotheses | What this means | Trust caveats per ADR-008 | Source artifacts | Followups
- gold sections:  F-020: gemma4-12b clears tier-1-deployable on the constraint suite at N=16 | TL;DR | Results table | Pre-registered hypotheses (EXP-016b) | H5 refutation — what changed at N=16 | Implications | Tier-1-deployable scoreboard standing | Decision

## F-021 — draft/gold similarity 0.05 | draft 2798 chars vs gold 11778
- draft sections: F-NNN: Gemma 4 12B achieves zero-tolerance constraint compliance | TL;DR | Pre-registered hypotheses | What this means | Trust caveats per ADR-008 | Source artifacts | Followups
- gold sections:  F-021: gemma4-12b clears scoreboard-deployable under zero-tolerance | TL;DR | Pre-registered hypotheses (EXP-016c) | Mechanism | Implications | Scoreboard standing | ADR-021 validation | Charter standing
