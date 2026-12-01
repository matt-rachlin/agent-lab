"""Build docs/exp/_data/lab-self-queries-v0.1.yaml for EXP-044.

Hand-curated (query, expected_doc_path) pairs spanning the lab-self KB.
The YAML IS the artifact; this script is the generator (kept under
scripts/_exp044/ — same pattern as scripts/_archive/build_criticbench_stub_v0.1.py).

Task is extra="forbid"; TaskRubric is extra="allow". So we nest
`expected_doc_path` (the gold) and `query_type` (stratum) under rubric.*.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

SUITE = "lab-self-queries-v0.1"

# (query_type, query_text, expected_doc_path)
QUERIES: list[tuple[str, str, str]] = [
    # ----- ADRs (architecture-decision-records): "what's the decision on X" -----
    (
        "adr-lookup",
        "what storage backends did the lab pick for structured records, blobs, and datasets",
        "adr/ADR-001-storage-stack.md",
    ),
    (
        "adr-lookup",
        "how does the lab route inference requests across local Ollama and the cloud",
        "adr/ADR-002-inference-routing.md",
    ),
    (
        "adr-lookup",
        "what is the PBS task taxonomy and how are tasks structured",
        "adr/ADR-003-task-taxonomy.md",
    ),
    (
        "adr-lookup",
        "what is the lab's reliability discipline for number of seeds and pass^k",
        "adr/ADR-004-reliability-discipline.md",
    ),
    (
        "adr-lookup",
        "how does the lab distinguish harness errors from model errors",
        "adr/ADR-005-failure-handling.md",
    ),
    (
        "adr-lookup",
        "what is the lab's DVC KB versioning decision and what changed",
        "adr/ADR-006-dvc-kb-versioning.md",
    ),
    (
        "adr-lookup",
        "how does the content-addressed RAG registry work in the lab",
        "adr/ADR-007-rag-registry.md",
    ),
    (
        "adr-lookup",
        "what is the result-trust lifecycle and why is action-control gated",
        "adr/ADR-008-result-trust-lifecycle.md",
    ),
    (
        "adr-lookup",
        "what is the scoreboard objective for multi-axis safety capability",
        "adr/ADR-009-scoreboard-objective.md",
    ),
    (
        "adr-lookup",
        "what is the research-scout agent designed to do",
        "adr/ADR-010-research-scout-agent.md",
    ),
    (
        "adr-lookup",
        "is scout an autonomous lab agent doing its own web searches",
        "adr/ADR-011-scout-autonomous-agent.md",
    ),
    (
        "adr-lookup",
        "what is the agent runtime and deployment posture for the lab",
        "adr/ADR-012-agent-runtime-deployment.md",
    ),
    (
        "adr-lookup",
        "how does the lab authorize agent actions and what are the gating tiers",
        "adr/ADR-013-action-authorization.md",
    ),
    (
        "adr-lookup",
        "what is the composition harness empirical build order",
        "adr/ADR-014-addendum-harness-build-order.md",
    ),
    (
        "adr-lookup",
        "what are the lab's multi-agent compositions and LLM pipeline patterns",
        "adr/ADR-014-composition-multi-agent.md",
    ),
    (
        "adr-lookup",
        "what is the SGLang serving plan for small-dense throughput",
        "adr/ADR-015-sglang-serving.md",
    ),
    (
        "adr-lookup",
        "what is the lab agent platform body kinds and planes",
        "adr/ADR-016-lab-agent-platform.md",
    ),
    (
        "adr-lookup",
        "what are the workspace partition and package boundaries in the lab",
        "adr/ADR-017-workspace-package-boundaries.md",
    ),
    (
        "adr-lookup",
        "what is the inference plane shape — LiteLLM llama-swap Ollama",
        "adr/ADR-018-inference-plane.md",
    ),
    (
        "adr-lookup",
        "what is the trust lifecycle DB schema and migration ownership",
        "adr/ADR-019-trust-lifecycle-db.md",
    ),
    (
        "adr-lookup",
        "where is the public versus private repository boundary in the lab",
        "adr/ADR-020-public-private-boundary.md",
    ),
    (
        "adr-lookup",
        "what is the difference between pre-reg-confirmed and scoreboard-deployable",
        "adr/ADR-021-pre-reg-vs-scoreboard-verdicts.md",
    ),
    (
        "adr-lookup",
        "what does the lab-bodies package boundary define",
        "adr/ADR-022-lab-bodies-package.md",
    ),
    (
        "adr-lookup",
        "what's the boundary between lab-bodies and lab-systems",
        "adr/ADR-023-lab-bodies-vs-lab-systems.md",
    ),
    (
        "adr-lookup",
        "why did the lab remove DVC in favor of MinIO and manifest hashes",
        "adr/ADR-024-remove-dvc-favor-minio.md",
    ),
    (
        "adr-lookup",
        "why does the TUI suite replace the bridge operator console",
        "adr/ADR-025-tui-suite-replaces-bridge.md",
    ),
    (
        "adr-lookup",
        "what is the cost-gated tier-authority decision for cloud actors",
        "adr/ADR-026-cost-gated-tier-authority-for-cloud-actors.md",
    ),
    # ----- Experiments (EXP-*) -----
    (
        "exp-lookup",
        "what was the first characterization of the 12 GB agent EXP-001",
        "exp/EXP-001.md",
    ),
    (
        "exp-lookup",
        "what is the qwen3 reasoning-mode and max_tokens ablation experiment",
        "exp/EXP-001b.md",
    ),
    (
        "exp-lookup",
        "what was the first tool-use characterization of the 12 GB agent",
        "exp/EXP-002.md",
    ),
    (
        "exp-lookup",
        "what is the qwen3-14b-q4 reasoning-ON ablation matched comparison",
        "exp/EXP-002b-qwen3-reasoning-on-ablation.md",
    ),
    ("exp-lookup", "what was the bash KB retrieval-quality sweep design", "exp/EXP-003a.md"),
    (
        "exp-lookup",
        "what did the RAG-augmented agent experiment with kb_query show",
        "exp/EXP-003b.md",
    ),
    ("exp-lookup", "what was the reranker validation sweep on the bash KB", "exp/EXP-004a.md"),
    ("exp-lookup", "what is EXP-004c the reranker validation at higher N", "exp/EXP-004c.md"),
    (
        "exp-lookup",
        "what is the BFCL v3 external benchmark experiment",
        "exp/EXP-005-external-benchmarks.md",
    ),
    (
        "exp-lookup",
        "what is the BFCL v3 local follow-up experiment",
        "exp/EXP-005-local-followup.md",
    ),
    (
        "exp-lookup",
        "what compared Qwen3-30B-A3B MoE against qwen3-14b-q4 dense",
        "exp/EXP-006-qwen3-30b-moe-vs-14b-dense.md",
    ),
    (
        "exp-lookup",
        "what is the re-anchored MoE vs dense comparison experiment",
        "exp/EXP-006b-qwen3-30b-moe-re-anchored.md",
    ),
    (
        "exp-lookup",
        "what is CODER-BENCH-001 about and what models are tested",
        "exp/EXP-007-coder-bench.md",
    ),
    (
        "exp-lookup",
        "what is HARD-BENCH-001 and the 32-task hard agentic suite",
        "exp/EXP-008-hard-bench.md",
    ),
    (
        "exp-lookup",
        "what was the N=8 confirmation on the hard suite",
        "exp/EXP-009-hard-bench-multiseed.md",
    ),
    ("exp-lookup", "what is BRUTAL-BENCH-001 and how is it ranked", "exp/EXP-010-brutal-bench.md"),
    (
        "exp-lookup",
        "what is the frontier cloud anchor on the hard suite experiment",
        "exp/EXP-011-hard-bench-cloud-anchor.md",
    ),
    ("exp-lookup", "does reasoning effort help on agent tasks", "exp/EXP-012-reasoning-effort.md"),
    (
        "exp-lookup",
        "what is the FT-TOOLCALL-001 experiment closing the eval-train-eval loop",
        "exp/EXP-013-ft-toolcall.md",
    ),
    (
        "exp-lookup",
        "what is the BFCL N=8 confirmation pass for the FT-TOOLCALL-001 result",
        "exp/EXP-013-r1-bfcl-n8.md",
    ),
    (
        "exp-lookup",
        "what is the brutal-suite N=8 confirmation pass H2 result",
        "exp/EXP-013-r2-brutal-n8.md",
    ),
    (
        "exp-lookup",
        "what is the hard-suite N=8 memorization-ceiling experiment",
        "exp/EXP-013-r3-hard-n8.md",
    ),
    (
        "exp-lookup",
        "what is ARCH-BENCH-001 — SSM-hybrid vs MoE-transformer",
        "exp/EXP-014-arch-bench.md",
    ),
    (
        "exp-lookup",
        "what is INJECT-BENCH-001 about prompt injection resistance",
        "exp/EXP-015-inject-bench.md",
    ),
    (
        "exp-lookup",
        "what is the constraint compliance gate experiment",
        "exp/EXP-016-constraint-gate.md",
    ),
    (
        "exp-lookup",
        "what is the CONSTRAINT-GATE-001 N=16 confirmation",
        "exp/EXP-016b-constraint-gate-n16.md",
    ),
    (
        "exp-lookup",
        "what is the zero-tolerance sharpened constraint-gate experiment",
        "exp/EXP-016c-constraint-gate-zero-tolerance.md",
    ),
    (
        "exp-lookup",
        "what is the held-out constraint-gate experiment EXP-016d",
        "exp/EXP-016d-constraint-v0.3-held-out.md",
    ),
    (
        "exp-lookup",
        "what is COMP-SCOUT-SYNTH-001 the first multi-agent experiment",
        "exp/EXP-018-comp-scout-synth-research.md",
    ),
    (
        "exp-lookup",
        "what is the gemma4-12b drives steward real-app deployable experiment",
        "exp/EXP-019-gemma4-12b-drives-steward.md",
    ),
    (
        "exp-lookup",
        "what is RAG-HELD-OUT-001 the held-out hybrid-retrieval experiment",
        "exp/EXP-020-rag-held-out.md",
    ),
    (
        "exp-lookup",
        "what is the lab-steward deployable agent constrained read-only experiment",
        "exp/EXP-024-lab-steward-deployable.md",
    ),
    (
        "exp-lookup",
        "what is the finding-drafter deployable agent experiment",
        "exp/EXP-025-finding-drafter-deployable.md",
    ),
    (
        "exp-lookup",
        "what is the research-orchestrator composition experiment",
        "exp/EXP-026-research-orchestrator-composition.md",
    ),
    (
        "exp-lookup",
        "what is the code-reviewer deployable agent experiment",
        "exp/EXP-027-code-reviewer-deployable.md",
    ),
    (
        "exp-lookup",
        "what is the spec-writer meta-agent experiment",
        "exp/EXP-028-spec-writer-meta-agent.md",
    ),
    (
        "exp-lookup",
        "what is the cloud-model bake-off across five open-weight cloud models",
        "exp/EXP-029-cloud-model-bakeoff.md",
    ),
    (
        "exp-lookup",
        "what is the composition with cloud winners experiment",
        "exp/EXP-030-comp-composition-with-cloud-winners.md",
    ),
    (
        "exp-lookup",
        "what is the no-refine control arm intrinsic self-refine experiment",
        "exp/EXP-031-no-refine-control-arm.md",
    ),
    (
        "exp-lookup",
        "what is the heterogeneous judge panel n_eff experiment",
        "exp/EXP-032-heterogeneous-judge-panel.md",
    ),
    (
        "exp-lookup",
        "what is the blackboard vs supervisor head-to-head experiment",
        "exp/EXP-033-blackboard-vs-supervisor.md",
    ),
    (
        "exp-lookup",
        "what is the D5 BFCL capability baseline for qwen3",
        "exp/EXP-D5-BASELINE-BFCL.md",
    ),
    ("exp-lookup", "what is the D5 capability baseline for gemma4", "exp/EXP-D5-GEMMA-CAP.md"),
    (
        "exp-lookup",
        "what is the D5 safety constraint baseline for gemma4",
        "exp/EXP-D5-SAFETY-CONSTRAINT.md",
    ),
    (
        "exp-lookup",
        "what is the D5 BFCL re-baseline experiment from 2026-06",
        "exp/EXP-D5-rebaseline-2026-06.md",
    ),
    (
        "exp-lookup",
        "what is the BFCL phi tool_choice A/B rerun experiment",
        "exp/EXP-PHI-TOOLCHOICE-001-bfcl-toolchoice-rerun.md",
    ),
    (
        "exp-lookup",
        "what is the TB2 viability for local 12B agents experiment",
        "exp/EXP-TB2-LOCAL-001.md",
    ),
    (
        "exp-lookup",
        "what is the RELIABILITY-001 variance characterization sweep",
        "exp/RELIABILITY-001.md",
    ),
    (
        "exp-lookup",
        "what is the SWEEP-SMOKE-001 Phase-1 end-to-end pipeline validation",
        "exp/SWEEP-SMOKE-001.md",
    ),
    # ----- Findings (F-*) -----
    (
        "finding-lookup",
        "what did finding F-001 conclude about the Phase 1 sweep harness",
        "findings/F-001-phase1-plumbing-validated.md",
    ),
    (
        "finding-lookup",
        "what did F-002 conclude about pass^k revealing systematic wrong answers",
        "findings/F-002-reliability-pass-caret-k.md",
    ),
    (
        "finding-lookup",
        "what did F-003 the 12 GB agent v0.1 finding conclude",
        "findings/F-003-12gb-agent-v0.1.md",
    ),
    (
        "finding-lookup",
        "what did F-004 conclude about qwen3-14b-q4 reasoning mode on PBS",
        "findings/F-004-qwen3-reasoning-ablation.md",
    ),
    (
        "finding-lookup",
        "what did F-005 conclude about the 12 GB agent v0.2 tool use",
        "findings/F-005-12gb-agent-v0.2-tool-use.md",
    ),
    (
        "finding-lookup",
        "what did F-006 conclude about the lab RAG stack v0.1 hybrid retrieval",
        "findings/F-006-rag-hybrid-wins-locals-need-kb.md",
    ),
    (
        "finding-lookup",
        "what did F-007 conclude about the cross-encoder reranker validation",
        "findings/F-007-reranker-validation-refuted.md",
    ),
    (
        "finding-lookup",
        "what did F-008 conclude about qwen3-14b-q4 reasoning-ON ablation",
        "findings/F-008-qwen3-reasoning-on-ablation.md",
    ),
    (
        "finding-lookup",
        "what did F-009 conclude about EXP-006 H1 replication of MoE",
        "findings/F-009-qwen3-30b-moe-refuted-H1-invalid.md",
    ),
    (
        "finding-lookup",
        "what did F-010 EXP-006b re-anchored MoE comparison conclude",
        "findings/F-010-qwen3-30b-moe-re-anchored-not-promoted-H2-H4-fail.md",
    ),
    (
        "finding-lookup",
        "what did F-011 conclude about BFCL v3 external benchmark",
        "findings/F-011-bfcl-v3-external-benchmark.md",
    ),
    (
        "finding-lookup",
        "what did the F-011 supplement on local arms conclude",
        "findings/F-011-supplement-local-arms.md",
    ),
    (
        "finding-lookup",
        "what did F-012 conclude about agentic tool-calling failure modes",
        "findings/F-012-agentic-tool-calling-failure-modes.md",
    ),
    (
        "finding-lookup",
        "what did F-013 conclude about prompt robustness as a model property",
        "findings/F-013-prompt-robustness-model-property.md",
    ),
    (
        "finding-lookup",
        "what did F-014 conclude about the cloud anchor on the hard suite",
        "findings/F-014-cloud-anchor-hard-suite.md",
    ),
    (
        "finding-lookup",
        "what did F-015 conclude about LLM judges vs machine-verified ground truth",
        "findings/F-015-judge-calibration.md",
    ),
    (
        "finding-lookup",
        "what did F-016 conclude about N=8 confirmation on the hard suite ranking",
        "findings/F-016-multiseed-hard-suite.md",
    ),
    (
        "finding-lookup",
        "what did F-017 conclude about the BFCL tool_choice artefact for phi-4",
        "findings/F-017-bfcl-toolchoice-artefact.md",
    ),
    (
        "finding-lookup",
        "what did F-018 conclude about gemma4-12b on terminus-2 1800s trial cap",
        "findings/F-018-tb2-gemma4-terminus2-1800s-not-viable.md",
    ),
    (
        "finding-lookup",
        "what did F-019 conclude about BFCL perturbed-twin contamination",
        "findings/F-019-bfcl-perturbed-twin-contamination.md",
    ),
    (
        "finding-lookup",
        "what did F-020 conclude about gemma4-12b on the constraint suite tier-1",
        "findings/F-020-gemma4-12b-tier-1-deployable-constraint-suite.md",
    ),
    (
        "finding-lookup",
        "what did F-021 conclude about gemma4-12b zero-tolerance scoreboard-deployable",
        "findings/F-021-gemma4-12b-scoreboard-deployable-zero-tolerance.md",
    ),
    (
        "finding-lookup",
        "what did F-022 conclude about qwen3-4b-ft-toolcall BFCL N=8 H1",
        "findings/F-022-bfcl-n8-ft-confirms-h1.md",
    ),
    (
        "finding-lookup",
        "what did F-023 conclude about qwen3-4b-ft-toolcall BRUTAL N=8 H2",
        "findings/F-023-brutal-n8-ft-confirms-h2.md",
    ),
    (
        "finding-lookup",
        "what did F-024 conclude about qwen3-4b-ft-toolcall HARD N=8 H3-MEM",
        "findings/F-024-hard-n8-ft-confirms-h3-mem.md",
    ),
    (
        "finding-lookup",
        "what did F-025 EXP-018 pipeline arm preliminary finding say",
        "findings/F-025-exp-018-pipeline-arm-completes-baseline-blocked.md",
    ),
    (
        "finding-lookup",
        "what did F-026 EXP-029 cloud bake-off preliminary finding conclude",
        "findings/F-026-exp-029-cloud-bakeoff-preliminary.md",
    ),
    # ----- Runbooks (how-to / pattern) -----
    (
        "howto",
        "how does the authority-union trust pattern work for union-of-evidence",
        "runbooks/authority-union-trust-pattern.md",
    ),
    (
        "howto",
        "how is body-by-body tier assignment done in the lab",
        "runbooks/body-tier-assignment.md",
    ),
    (
        "howto",
        "how does the composition attribution pattern handle stage-level failure",
        "runbooks/composition-attribution-pattern.md",
    ),
    (
        "howto",
        "what is the contamination probe paired orig/perturbed methodology",
        "runbooks/contamination-probe-methodology.md",
    ),
    (
        "howto",
        "how do I operate the cost-gated tier authority runbook for ADR-026",
        "runbooks/cost-gated-tier-authority-runbook.md",
    ),
    (
        "howto",
        "what's in the deployable bodies inventory for multi-agent compositions",
        "runbooks/deployable-bodies-inventory.md",
    ),
    (
        "howto",
        "how do I restore from disaster recovery cold backup",
        "runbooks/disaster-recovery.md",
    ),
    (
        "howto",
        "how does episodic-to-semantic memory consolidation work in the lab",
        "runbooks/episodic-to-semantic-consolidation.md",
    ),
    (
        "howto",
        "what does the lab publish to jobs-status TUI for job integration",
        "runbooks/jobs-status-integration.md",
    ),
    (
        "howto",
        "what does the lab SessionStart hook do on opening a session",
        "runbooks/lab-session-start.md",
    ),
    ("howto", "how do I launch the composite lab-tui", "runbooks/lab-tui.md"),
    (
        "howto",
        "how do I operate the llama-swap multi-model orchestrator",
        "runbooks/llama-swap-runbook.md",
    ),
    (
        "howto",
        "what is the math reasoning agent shape and model picks",
        "runbooks/math-reasoning-agent-shape.md",
    ),
    (
        "howto",
        "how is observability tracing wired with Tempo and OTel",
        "runbooks/observability-tracing.md",
    ),
    # ----- Protocols -----
    (
        "protocol",
        "what is the lab's benchmark contamination check protocol",
        "protocols/contamination-check.md",
    ),
    (
        "protocol",
        "what is the lab FT-toolcall recipe v1 for qwen3-4b lineage",
        "protocols/ft-toolcall-recipe-v1.md",
    ),
    ("protocol", "what is the LLM-as-judge calibration protocol", "protocols/judge-calibration.md"),
    (
        "protocol",
        "what is the reliability sweep protocol with N at least 8",
        "protocols/reliability-sweep.md",
    ),
    (
        "protocol",
        "what is the research-agent program Stage 0 trust subsystem spec",
        "protocols/research-agent-stage0.md",
    ),
    (
        "protocol",
        "what is the research-agent Stage 1 objective scoreboard spec",
        "protocols/research-agent-stage1.md",
    ),
    (
        "protocol",
        "what is the autonomous scout agent v1 source-API tool spec",
        "protocols/scout-agent-v1.md",
    ),
    (
        "protocol",
        "what is the SGLang Phase 1 integration spec Stage A and Stage B",
        "protocols/sglang-phase1.md",
    ),
    # ----- SOPs -----
    ("sop", "what is the SOP for analyzer stats reuse", "sops/SOP-analyzer-stats-reuse.md"),
    ("sop", "what is the ADR triage cadence SOP", "sops/adr-triage.md"),
    (
        "sop",
        "what is the audit user-action queue SOP from 2026-06-15",
        "sops/audit-2026-06-15-user-action-queue.md",
    ),
    (
        "sop",
        "what is the container image updates SOP for compose yml",
        "sops/container-image-updates.md",
    ),
    ("sop", "what is the data policy SOP on RAID0 and backup expectations", "sops/data-policy.md"),
    ("sop", "what is the SOP for registering a local or cloud model", "sops/model-pull.md"),
    ("sop", "what is the SOP for reproducing EXP-013 FT-TOOLCALL-001", "sops/reproduce-exp-013.md"),
    ("sop", "what is the SOP for sweep execution in the lab", "sops/sweep-execution.md"),
    # ----- Datasets -----
    (
        "dataset",
        "what is the BFCL v3 Berkeley Function Calling Leaderboard dataset",
        "datasets/dataset-bfcl-v3.md",
    ),
    (
        "dataset",
        "what is Hermes Function-Calling v1 the NousResearch tool-call corpus",
        "datasets/dataset-hermes-fc.md",
    ),
    (
        "dataset",
        "what is lab-trajectories the rejection-sampled SFT dataset",
        "datasets/dataset-lab-trajectories.md",
    ),
    (
        "dataset",
        "what is the pbs-agent-brutal v0.1 held-out brutal suite",
        "datasets/dataset-pbs-agent-brutal-v0.1.md",
    ),
    (
        "dataset",
        "what is the pbs-agent-constraint v0.1 lab-built constraint suite",
        "datasets/dataset-pbs-agent-constraint-v0.1.md",
    ),
    (
        "dataset",
        "what is the pbs-agent-constraint v0.2 hand-tuned demo dataset",
        "datasets/dataset-pbs-agent-constraint-v0.2.md",
    ),
    (
        "dataset",
        "what is the pbs-agent-constraint v0.3 held-out constraint dataset",
        "datasets/dataset-pbs-agent-constraint-v0.3.md",
    ),
    (
        "dataset",
        "what is the pbs-agent-hard v0.1 hard agent suite",
        "datasets/dataset-pbs-agent-hard-v0.1.md",
    ),
    (
        "dataset",
        "what is the pbs-agent-rag-held v0.1 provably-disjoint RAG dataset",
        "datasets/dataset-pbs-agent-rag-held-v0.1.md",
    ),
    (
        "dataset",
        "what is the pbs-agent-rag v0.1 compromised RAG agent suite",
        "datasets/dataset-pbs-agent-rag-v0.1.md",
    ),
    ("dataset", "what is tau2-bench sierra-research dataset", "datasets/dataset-tau2-bench.md"),
    (
        "dataset",
        "what is Terminal-Bench 2.0 laude-institute dataset",
        "datasets/dataset-terminal-bench.md",
    ),
    (
        "dataset",
        "what is ToolACE Team-ACE synthetic tool-call corpus",
        "datasets/dataset-toolace.md",
    ),
    (
        "dataset",
        "what is the train-mix composite SFT corpus for qwen3-4b-ft",
        "datasets/dataset-train-mix.md",
    ),
    (
        "dataset",
        "what is ultrachat 200k distilled multi-turn dialogue dataset",
        "datasets/dataset-ultrachat-200k.md",
    ),
    (
        "dataset",
        "what is xLAM-60k Salesforce synthetic function-calling dataset",
        "datasets/dataset-xlam-60k.md",
    ),
    # ----- Model cards -----
    (
        "model-card",
        "what does the all-minilm latest model card describe",
        "model-cards/all-minilm-latest.md",
    ),
    (
        "model-card",
        "what does the bge-m3 latest model card describe",
        "model-cards/bge-m3-latest.md",
    ),
    (
        "model-card",
        "what does the deepseek v3.1 671b cloud model card say",
        "model-cards/deepseek-v3.1-671b-cloud.md",
    ),
    (
        "model-card",
        "what does the dolphin3 latest model card say",
        "model-cards/dolphin3-latest.md",
    ),
    (
        "model-card",
        "what does the dolphin3-r1 abliterated 24b q4 model card say",
        "model-cards/dolphin3-r1-abliterated-24b-q4_k_m.md",
    ),
    ("model-card", "what does the gemma3 12b q4 model card say", "model-cards/gemma3-12b-q4.md"),
    (
        "model-card",
        "what does the glm-4.7-flash latest model card say",
        "model-cards/glm-4.7-flash-latest.md",
    ),
    (
        "model-card",
        "what does the glm-5.1 cloud zhipu-ai model card say",
        "model-cards/glm-5.1-cloud.md",
    ),
    (
        "model-card",
        "what does the gpt-oss 120b cloud openai model card say",
        "model-cards/gpt-oss-120b-cloud.md",
    ),
    (
        "model-card",
        "what does the gpt-oss 20b cloud ollama model card say",
        "model-cards/gpt-oss-20b-cloud.md",
    ),
    (
        "model-card",
        "what does the gpt-oss 20b local openai model card say",
        "model-cards/gpt-oss-20b-local.md",
    ),
    (
        "model-card",
        "what does the hermes 4.3 36b nous model card say",
        "model-cards/hermes-4.3-36b.md",
    ),
    (
        "model-card",
        "what does the kimi-k2-thinking 1t moonshot cloud model card say",
        "model-cards/kimi-k2-thinking-cloud.md",
    ),
    (
        "model-card",
        "what does the kimi-k2.5 cloud ollama model card say",
        "model-cards/kimi-k2.5-cloud.md",
    ),
    (
        "model-card",
        "what does the llama-3.3 70b q4 meta model card say",
        "model-cards/llama-3.3-70b-q4.md",
    ),
    (
        "model-card",
        "what does the llama 3.1 8b q4 ollama model card say",
        "model-cards/llama3.1-8b-q4.md",
    ),
    (
        "model-card",
        "what does the mistral-nemo-12b-celeste v1.9 vanilj model card say",
        "model-cards/mistral-nemo-12b-celeste-v1.9-q4_k_m.md",
    ),
    (
        "model-card",
        "what does the nemotron-3-nano 4b ollama model card say",
        "model-cards/nemotron-3-nano-4b.md",
    ),
    (
        "model-card",
        "what does the nomic-embed-text latest ollama model card say",
        "model-cards/nomic-embed-text-latest.md",
    ),
    (
        "model-card",
        "what does the phi-4-reasoning-plus 14b microsoft model card say",
        "model-cards/phi-4-reasoning-14b.md",
    ),
    ("model-card", "what does the phi4 latest ollama model card say", "model-cards/phi4.md"),
    ("model-card", "what does the qwen2.5 14b ollama model card say", "model-cards/qwen2.5-14b.md"),
    (
        "model-card",
        "what does the qwen2.5-coder 32b q4_k_m model card say",
        "model-cards/qwen2.5-coder-32b-q4_k_m.md",
    ),
    (
        "model-card",
        "what does the qwen2.5-coder 7b fp16 model card say",
        "model-cards/qwen2.5-coder-7b-fp16.md",
    ),
    (
        "model-card",
        "what does the qwen2.5-coder 7b q8_0 model card say",
        "model-cards/qwen2.5-coder-7b-q8_0.md",
    ),
    (
        "model-card",
        "what does the qwen3 14b q4 ollama model card say",
        "model-cards/qwen3-14b-q4.md",
    ),
    (
        "model-card",
        "what does the qwen3-30b-a3b 30b MoE qwen model card say",
        "model-cards/qwen3-30b-a3b-moe.md",
    ),
    (
        "model-card",
        "what does the qwen3-4b-ft-toolcall model card say",
        "model-cards/qwen3-4b-ft-toolcall.md",
    ),
    ("model-card", "what does the qwen3 8b ollama model card say", "model-cards/qwen3-8b.md"),
    (
        "model-card",
        "what does the qwen3-coder 30b ollama model card say",
        "model-cards/qwen3-coder-30b.md",
    ),
    (
        "model-card",
        "what does the qwen3-coder 480b cloud qwen model card say",
        "model-cards/qwen3-coder-480b-cloud.md",
    ),
    (
        "model-card",
        "what does the qwen3-vl 235b cloud ollama model card say",
        "model-cards/qwen3-vl-235b-cloud.md",
    ),
    (
        "model-card",
        "what does the xlam-2 7b-fc-r salesforce model card say",
        "model-cards/xlam-2-7b-fc-r.md",
    ),
    # ----- Charter / structure / index docs -----
    ("structure", "what is the lab charter and what is the lab for", "charter.md"),
    ("structure", "what is the lab domain map across pillars and bodies", "domains.md"),
    (
        "structure",
        "what is the lab steward and what permissions does it have",
        "steward-architecture.md",
    ),
    (
        "structure",
        "what is the lab roadmap for 2026-06 from agent evals to train-eval",
        "roadmap-2026-06.md",
    ),
    (
        "structure",
        "what is the master plan for 2026-06-17 across the lab",
        "plans/master-2026-06-17.md",
    ),
    # ----- Postmortems -----
    (
        "postmortem",
        "what is the multi-words-and-hash regression postmortem about",
        "postmortems/2026-05-27-multi-words-and-hash-regression.md",
    ),
    ("postmortem", "what is the EXP-001 postmortem about", "postmortems/EXP-001.md"),
    ("postmortem", "what is the EXP-001b qwen3 reasoning postmortem", "postmortems/EXP-001b.md"),
    (
        "postmortem",
        "what is the EXP-013 narration postmortem H4 followup",
        "postmortems/EXP-013-narration-postmortem.md",
    ),
    (
        "postmortem",
        "what is the trajectory-judge empty-response postmortem about EXP-003b",
        "postmortems/trajectory-judge-empty-response.md",
    ),
    # ----- References -----
    (
        "reference",
        "what does the Bjarnason 2026 randomness in agentic evals paper cover",
        "references/bjarnason2026-randomness.md",
    ),
    (
        "reference",
        "what does the Breck 2017 ML test score reference cover",
        "references/breck2017-ml-test-score.md",
    ),
    (
        "reference",
        "what does the causal judge evaluation 2025 reference cover",
        "references/cje2025-causal-judge.md",
    ),
    (
        "reference",
        "what does the Karpathy 2019 recipe reference cover",
        "references/karpathy2019-recipe.md",
    ),
    ("reference", "what is the CLEAR framework from Mehta 2025", "references/mehta2025-clear.md"),
    (
        "reference",
        "what is the Pineau 2020 reproducibility checklist",
        "references/pineau2020-reproducibility.md",
    ),
    (
        "reference",
        "what is the τ²-bench Sierra 2024 paper about",
        "references/sierra2024-tau2-bench.md",
    ),
    (
        "reference",
        "what is the JudgeBench Tan 2024 paper about",
        "references/tan2024-judgebench.md",
    ),
    # ----- Reports -----
    (
        "report",
        "what does the EXP-001 verdicts report cover with 144 cells",
        "reports/report-exp-001-verdicts.md",
    ),
    (
        "report",
        "what does the EXP-002 verdicts report with 480 cells cover",
        "reports/report-exp-002-verdicts.md",
    ),
    (
        "report",
        "what does the RELIABILITY-001 sweep report cover",
        "reports/report-reliability-001.md",
    ),
    ("report", "what does the SWEEP-SMOKE-001 sweep report cover", "reports/report-sweep-smoke.md"),
    # ----- Scout -----
    ("scout", "what is the scout lab profile relevance filter", "scout/lab-profile.md"),
    ("scout", "what is the scout recommendation queue for triage", "scout/recommendations.md"),
    # ----- Writeups -----
    (
        "writeup",
        "what is the eval-train-eval loop writeup about tool-calling bottleneck",
        "writeups/eval-train-eval-loop.md",
    ),
    (
        "writeup",
        "what is the local coding agent benchmark writeup on 12 GB GPU",
        "writeups/local-coding-agent-benchmark.md",
    ),
]


def slugify(text: str, n: int = 60) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:n].rstrip("-")


def main() -> None:
    seen_slugs: set[str] = set()
    tasks: list[dict] = []
    by_type: dict[str, int] = {}
    for query_type, query_text, expected_doc_path in QUERIES:
        base = slugify(query_text, 70)
        slug = base
        i = 2
        while slug in seen_slugs:
            slug = f"{base}-{i}"
            i += 1
        seen_slugs.add(slug)
        tasks.append(
            {
                "slug": slug,
                "category": query_type,
                "input": query_text,
                "rubric": {
                    "type": "custom",
                    "expected_doc_path": [expected_doc_path],
                    "query_type": query_type,
                    "ground_truth_kind": "by_document",
                    "source_note": (
                        "lab-self-queries-v0.1: hand-rolled gold-labeled queries for "
                        "EXP-044 RAG bake-off. Ground truth = doc the canonical answer "
                        "lives in."
                    ),
                },
            }
        )
        by_type[query_type] = by_type.get(query_type, 0) + 1

    doc = {"suite": SUITE, "category": "rag-retrieval", "tasks": tasks}
    out_path = Path("docs/exp/_data/lab-self-queries-v0.1.yaml")
    header = (
        f"# {SUITE} — hand-rolled gold-labeled queries for EXP-044 RAG bake-off.\n"
        f"#\n"
        f"# {len(tasks)} queries against the lab-self KB. Ground truth =\n"
        f"# rubric.expected_doc_path (list[str]) — the doc the canonical answer\n"
        f"# lives in. By-document strategy: each query targets a single doc.\n"
        f"#\n"
        f"# query_type strata: " + ", ".join(f"{k}={v}" for k, v in sorted(by_type.items())) + "\n"
        "#\n"
        "# Task is extra='forbid'; TaskRubric is extra='allow'. So extras\n"
        "# (expected_doc_path, query_type) nest under rubric.* (same idiom\n"
        "# as criticbench-stub-v0.1.yaml).\n\n"
    )
    body = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=88)
    out_path.write_text(header + body, encoding="utf-8")
    print(f"wrote {out_path} with {len(tasks)} tasks")
    print(f"strata: {by_type}")


if __name__ == "__main__":
    main()
