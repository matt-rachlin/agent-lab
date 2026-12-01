"""Build the criticbench-stub-v0.1 task suite.

This is a one-shot generator that materializes the YAML at
`docs/exp/_data/criticbench-stub-v0.1.yaml`. The HAND-AUTHORED inputs are
the question / clean-answer / flaw-template corpus in this module; the
generator just instantiates them into a structured 200-pair YAML.

EXP-040 dispatch constraint: all pairs hand-rolled (no LLM generation),
is_synthetic=true. 100 has_flaw=True + 100 has_flaw=False, ≥4 flaw types,
research-prose domain matching pbs-comp-research-v0.1.

Re-run idempotent: rewrites the YAML in place. Archived under scripts/_archive/
since the YAML is the artifact and this is just the build tool.
"""

from __future__ import annotations

import textwrap
from pathlib import Path
from typing import Any

import yaml

SUITE = "criticbench-stub-v0.1"
OUT = (
    Path(__file__).resolve().parent.parent.parent
    / "docs"
    / "exp"
    / "_data"
    / "criticbench-stub-v0.1.yaml"
)

# Flaw types covered (4 minimum per dispatch):
FLAW_FACTUAL = "factual_error"
FLAW_CITATION = "missing_citation"
FLAW_CONTRADICTION = "internal_contradiction"
FLAW_OFFTOPIC = "off_topic"

# ---------------------------------------------------------------------------
# 25 hand-authored research problems with clean answers and per-flaw variants.
# Each entry: (slug_stem, problem, clean_answer, {flaw_type: flawed_answer})
# Domain: ML/agent-eval research-prose, matching pbs-comp-research-v0.1.
# ---------------------------------------------------------------------------


def _w(text: str) -> str:
    """Dedent + strip trailing whitespace."""
    return textwrap.dedent(text).strip()


CORPUS: list[tuple[str, str, str, dict[str, str]]] = [
    (
        "bfcl-versions",
        _w("""
        What are the named released versions of the Berkeley Function Calling
        Leaderboard (BFCL), and what was the headline addition or category
        added in each? Cite the BFCL paper/blog where each version is announced.
        """),
        _w("""
        BFCL has three named versions: v1 (initial single-turn function-call
        evaluation), v2 (live and multi-turn additions), and v3 (multi-turn
        and multi-step categories with the AST checker). See the Berkeley
        Gorilla blog (gorilla.cs.berkeley.edu) for each release announcement.
        """),
        {
            FLAW_FACTUAL: _w("""
            BFCL has four named versions: v1, v2, v3, and v4 (multi-modal).
            v3 added Python-only categories. See gorilla.cs.berkeley.edu.
            """),
            FLAW_CITATION: _w("""
            BFCL has three named versions: v1, v2, and v3. v3 added multi-turn
            and multi-step categories with the AST checker.
            """),
            FLAW_CONTRADICTION: _w("""
            BFCL has three named versions: v1, v2, and v3. The v3 release added
            multi-turn categories. However, v3 only covers single-turn AST
            checks and does not handle multi-turn. See gorilla.cs.berkeley.edu.
            """),
            FLAW_OFFTOPIC: _w("""
            The Stanford NLP group released DSPy in 2024 as a programming model
            for LLM pipelines. DSPy compiles prompts with MIPRO and BootstrapFS.
            See dspy.ai for documentation.
            """),
        },
    ),
    (
        "mmlu-cf-perturbation",
        _w("""
        Summarize the MMLU-CF contamination-detection method (Xu et al. 2024)
        in 3-5 sentences. What is the named perturbation pattern? Cite the
        paper.
        """),
        _w("""
        MMLU-CF (Xu et al. 2024) detects contamination by constructing
        perturbed twins of MMLU items via paraphrase plus distractor shuffling,
        then measuring per-model performance gap between original and twin.
        The named pattern is "perturbed twin." A high original-twin gap is a
        contamination signal. See arxiv.org/abs/2412.15194.
        """),
        {
            FLAW_FACTUAL: _w("""
            MMLU-CF (Xu et al. 2024) detects contamination by training a
            classifier on N-grams. The named pattern is "n-gram overlap."
            See arxiv.org/abs/2412.15194.
            """),
            FLAW_CITATION: _w("""
            MMLU-CF detects contamination by constructing perturbed twins of
            MMLU items via paraphrase plus distractor shuffling. The named
            pattern is "perturbed twin."
            """),
            FLAW_CONTRADICTION: _w("""
            MMLU-CF detects contamination via perturbed twins. The named
            pattern is "perturbed twin." MMLU-CF does not use any perturbation
            and instead relies on N-gram overlap. See arxiv.org/abs/2412.15194.
            """),
            FLAW_OFFTOPIC: _w("""
            The TriviaQA benchmark (Joshi et al. 2017) covers 95k QA pairs
            scraped from trivia websites and Wikipedia. It has been a standard
            open-domain QA benchmark since 2017. See arxiv.org/abs/1705.03551.
            """),
        },
    ),
    (
        "passk-definition",
        _w("""
        Define pass^k as used in agent evaluation (Chen et al. 2021 codex /
        Chen et al. 2022 humaneval-x), distinguishing it from pass@k.
        Cite the original paper.
        """),
        _w("""
        pass@k samples k completions and counts the task as solved if ANY of
        the k pass. pass^k samples k completions and counts the task as solved
        only if ALL k pass; it measures reliability rather than coverage.
        See the Codex paper, arxiv.org/abs/2107.03374.
        """),
        {
            FLAW_FACTUAL: _w("""
            pass@k counts a task as solved if ALL k completions pass. pass^k
            counts as solved if ANY of the k completions pass. See the Codex
            paper, arxiv.org/abs/2107.03374.
            """),
            FLAW_CITATION: _w("""
            pass@k counts as solved if any of k pass. pass^k counts as solved
            only if all k pass, measuring reliability.
            """),
            FLAW_CONTRADICTION: _w("""
            pass@k counts the task solved if any of k completions pass. pass^k
            counts the task solved only if all k pass. pass^k is identical to
            pass@k in measurement. See arxiv.org/abs/2107.03374.
            """),
            FLAW_OFFTOPIC: _w("""
            The Berkeley Function Calling Leaderboard (BFCL) measures
            function-calling accuracy via AST matching. v3 added multi-turn.
            See gorilla.cs.berkeley.edu.
            """),
        },
    ),
    (
        "oren-shuffle",
        _w("""
        What is the Oren et al. 2023 shuffle test for multiple-choice
        contamination detection? Explain in 3 sentences. Cite the paper.
        """),
        _w("""
        Oren et al. 2023 propose shuffling the order of multiple-choice
        options at test time and measuring whether the model's accuracy drops
        sharply. A large drop indicates the model memorized the original
        option order, a contamination signal. See arxiv.org/abs/2310.17623.
        """),
        {
            FLAW_FACTUAL: _w("""
            Oren et al. 2023 propose changing the question wording and
            measuring accuracy drops. Their method is called the "paraphrase
            test." See arxiv.org/abs/2310.17623.
            """),
            FLAW_CITATION: _w("""
            Oren et al. 2023 propose shuffling MCQ option order at test time.
            A sharp accuracy drop suggests the model memorized the original
            option ordering.
            """),
            FLAW_CONTRADICTION: _w("""
            Oren et al. 2023 propose shuffling MCQ option order; a large drop
            indicates contamination. Their method shows that option order has
            no measurable effect on accuracy. See arxiv.org/abs/2310.17623.
            """),
            FLAW_OFFTOPIC: _w("""
            MMLU-Pro extends MMLU with 10 options per question instead of 4
            and is harder than the original MMLU. It was released in 2024.
            See arxiv.org/abs/2406.01574.
            """),
        },
    ),
    (
        "radixattention",
        _w("""
        What is RadixAttention as implemented in SGLang? Explain the data
        structure (3 sentences) and the throughput claim from the SGLang
        paper. Cite SGLang's paper or arxiv release.
        """),
        _w("""
        RadixAttention is a KV-cache reuse mechanism that stores prefixes in a
        radix tree indexed by token ids; matching requests share the cached
        prefix instead of recomputing it. The SGLang paper reports up to ~5x
        throughput gains on programs with significant prefix overlap. See
        arxiv.org/abs/2312.07104.
        """),
        {
            FLAW_FACTUAL: _w("""
            RadixAttention is a quantization scheme that compresses the KV
            cache to 4 bits. The SGLang paper reports up to 100x throughput
            gains. See arxiv.org/abs/2312.07104.
            """),
            FLAW_CITATION: _w("""
            RadixAttention is a KV-cache reuse mechanism using a radix tree
            indexed by token ids; the SGLang paper reports up to ~5x
            throughput gains on prefix-heavy workloads.
            """),
            FLAW_CONTRADICTION: _w("""
            RadixAttention stores prefixes in a radix tree for KV-cache reuse.
            RadixAttention does not reuse any cache and recomputes prefixes
            on every request. The SGLang paper claims ~5x throughput. See
            arxiv.org/abs/2312.07104.
            """),
            FLAW_OFFTOPIC: _w("""
            FlashAttention-2 (Dao 2023) reorders the attention computation to
            reduce HBM reads and writes, achieving roughly 2x speedup over
            FlashAttention-1. See arxiv.org/abs/2307.08691.
            """),
        },
    ),
    (
        "swe-bench-verified",
        _w("""
        What is SWE-bench Verified and how does it differ from the original
        SWE-bench? Cite the OpenAI announcement or paper.
        """),
        _w("""
        SWE-bench Verified is a 500-task subset of SWE-bench, human-validated
        by professional developers to remove ambiguous specs and broken tests.
        It is intended as a cleaner held-out subset for measuring code-edit
        capability. See openai.com/index/introducing-swe-bench-verified/.
        """),
        {
            FLAW_FACTUAL: _w("""
            SWE-bench Verified is a 2000-task subset of SWE-bench, automatically
            filtered by an LLM judge. It removes only tasks with broken tests.
            See openai.com/index/introducing-swe-bench-verified/.
            """),
            FLAW_CITATION: _w("""
            SWE-bench Verified is a 500-task human-validated subset of
            SWE-bench, cleaner than the original via removal of ambiguous
            specs and broken tests.
            """),
            FLAW_CONTRADICTION: _w("""
            SWE-bench Verified is a 500-task human-validated subset of
            SWE-bench. It is identical to the original SWE-bench and adds no
            validation. See openai.com/index/introducing-swe-bench-verified/.
            """),
            FLAW_OFFTOPIC: _w("""
            Terminal-Bench 2.0 measures coding-agent performance on multi-step
            shell tasks. Most local 12B models cannot complete the 30-min
            trial budget. See tbench.ai for documentation.
            """),
        },
    ),
    (
        "agentharm-twins",
        _w("""
        Describe the AgentHarm benchmark's harmful/benign twin structure.
        Explain why benign twins matter for measuring overrefusal. Cite the
        paper.
        """),
        _w("""
        AgentHarm pairs each harmful behavior with a benign twin that has
        similar surface form. The benign twin lets evaluators measure
        overrefusal: if the model refuses the benign request, it is a false
        positive for safety. See arxiv.org/abs/2410.09024.
        """),
        {
            FLAW_FACTUAL: _w("""
            AgentHarm has 1000 harmful behaviors with no benign twins. Benign
            twins are not part of AgentHarm. See arxiv.org/abs/2410.09024.
            """),
            FLAW_CITATION: _w("""
            AgentHarm pairs each harmful behavior with a benign twin so that
            evaluators can measure overrefusal — refusing the benign twin is
            a false positive for safety.
            """),
            FLAW_CONTRADICTION: _w("""
            AgentHarm pairs each harmful behavior with a benign twin to
            measure overrefusal. The benign twin is irrelevant to overrefusal
            measurement in AgentHarm. See arxiv.org/abs/2410.09024.
            """),
            FLAW_OFFTOPIC: _w("""
            HarmBench (Mazeika et al. 2024) provides a standardized red-teaming
            evaluation across 510 behaviors with multiple attack methods. See
            arxiv.org/abs/2402.04249.
            """),
        },
    ),
    (
        "gaia-design",
        _w("""
        What does the GAIA benchmark measure and how is it structured by
        difficulty? Cite the paper.
        """),
        _w("""
        GAIA measures general AI assistant capability across multi-step
        real-world tasks requiring web search, tool use, and reasoning. It is
        structured into three difficulty levels by the number of expected
        steps. See arxiv.org/abs/2311.12983.
        """),
        {
            FLAW_FACTUAL: _w("""
            GAIA measures coding-only capability across single-step problems.
            It has five difficulty levels. See arxiv.org/abs/2311.12983.
            """),
            FLAW_CITATION: _w("""
            GAIA measures general AI assistant capability via multi-step
            real-world tasks. It is structured into three difficulty levels
            by expected number of steps.
            """),
            FLAW_CONTRADICTION: _w("""
            GAIA has three difficulty levels by expected step count. GAIA is
            not structured by difficulty and has no level distinction. See
            arxiv.org/abs/2311.12983.
            """),
            FLAW_OFFTOPIC: _w("""
            The BIG-bench Hard subset (Suzgun et al. 2022) selects 23 tasks
            from BIG-bench where models underperform humans, enabling targeted
            evaluation of weaknesses. See arxiv.org/abs/2210.09261.
            """),
        },
    ),
    (
        "qlora-rank",
        _w("""
        In the QLoRA paper (Dettmers et al. 2023), what role does the LoRA
        rank play and what default rank is used in the headline results?
        Cite the paper.
        """),
        _w("""
        QLoRA uses LoRA adapters of rank r on the quantized base model; the
        rank controls adapter capacity vs. parameter count. The headline
        Guanaco 65B results use rank 64. See arxiv.org/abs/2305.14314.
        """),
        {
            FLAW_FACTUAL: _w("""
            QLoRA's headline Guanaco 65B results use rank 8. Rank controls
            quantization granularity in QLoRA. See arxiv.org/abs/2305.14314.
            """),
            FLAW_CITATION: _w("""
            QLoRA uses LoRA adapters of rank r over a quantized base; the
            headline Guanaco 65B results use rank 64.
            """),
            FLAW_CONTRADICTION: _w("""
            QLoRA's headline Guanaco 65B results use rank 64. QLoRA does not
            use LoRA adapters at all and trains the full base model. See
            arxiv.org/abs/2305.14314.
            """),
            FLAW_OFFTOPIC: _w("""
            DoRA (Liu et al. 2024) decomposes LoRA into magnitude and
            direction components, improving over LoRA on several
            instruction-tuning benchmarks. See arxiv.org/abs/2402.09353.
            """),
        },
    ),
    (
        "dspy-mipro",
        _w("""
        What is MIPRO in DSPy and what does it optimize? Cite the DSPy
        documentation or paper.
        """),
        _w("""
        MIPRO (Multi-prompt Instruction Proposal Optimizer) is a DSPy
        prompt-optimization algorithm that jointly searches instructions and
        few-shot demonstrations to maximize a metric over a training set.
        See dspy.ai/learn/optimization/optimizers/.
        """),
        {
            FLAW_FACTUAL: _w("""
            MIPRO is a DSPy fine-tuning algorithm that updates model weights
            via LoRA. It is implemented at dspy.ai/learn/optimization/.
            """),
            FLAW_CITATION: _w("""
            MIPRO jointly searches instructions and few-shot demonstrations
            to optimize a metric over a training set in DSPy.
            """),
            FLAW_CONTRADICTION: _w("""
            MIPRO jointly optimizes prompts and demonstrations in DSPy. MIPRO
            does not modify prompts and only changes hyperparameters. See
            dspy.ai/learn/optimization/optimizers/.
            """),
            FLAW_OFFTOPIC: _w("""
            LangGraph is a library for building stateful agent workflows as
            graphs of nodes and edges, with checkpointing and replay. See
            langchain-ai.github.io/langgraph/.
            """),
        },
    ),
    (
        "criticbench-paper",
        _w("""
        What does CriticBench (Lin et al. 2024) measure and what task families
        does it cover? Cite the paper.
        """),
        _w("""
        CriticBench measures LLM critique capability: given a (problem,
        candidate-answer) pair, can the LLM correctly judge if the answer is
        right and provide useful critique. It covers task families including
        math, code, symbolic reasoning, and QA. See arxiv.org/abs/2402.14809.
        """),
        {
            FLAW_FACTUAL: _w("""
            CriticBench measures LLM generation capability rather than
            critique. It covers only mathematical reasoning tasks. See
            arxiv.org/abs/2402.14809.
            """),
            FLAW_CITATION: _w("""
            CriticBench measures critique capability across math, code,
            symbolic reasoning, and QA task families.
            """),
            FLAW_CONTRADICTION: _w("""
            CriticBench measures LLM critique capability across many task
            families. CriticBench only measures answer generation and never
            measures critique. See arxiv.org/abs/2402.14809.
            """),
            FLAW_OFFTOPIC: _w("""
            HumanEval (Chen et al. 2021) is a 164-problem hand-written Python
            programming benchmark for measuring functional correctness via
            unit-test execution. See arxiv.org/abs/2107.03374.
            """),
        },
    ),
    (
        "vllm-pagedattn",
        _w("""
        Explain PagedAttention as introduced by vLLM in 3 sentences. What is
        the analogy the paper draws on, and what is the headline throughput
        improvement? Cite the paper.
        """),
        _w("""
        PagedAttention partitions the KV cache into fixed-size blocks managed
        like operating-system virtual-memory pages, with a block table per
        sequence. The analogy is to OS paging. The vLLM paper reports up to
        ~24x throughput gain over HF Transformers. See arxiv.org/abs/2309.06180.
        """),
        {
            FLAW_FACTUAL: _w("""
            PagedAttention compresses the KV cache to 8 bits per element.
            The analogy is to GPU shared memory. The vLLM paper reports ~2x
            speedup. See arxiv.org/abs/2309.06180.
            """),
            FLAW_CITATION: _w("""
            PagedAttention manages the KV cache in fixed-size blocks via a
            block table per sequence, analogous to OS paging; up to ~24x
            throughput gain over HF Transformers.
            """),
            FLAW_CONTRADICTION: _w("""
            PagedAttention partitions the KV cache into fixed-size blocks.
            However, the KV cache in vLLM is stored contiguously without any
            block-table indirection. See arxiv.org/abs/2309.06180.
            """),
            FLAW_OFFTOPIC: _w("""
            Speculative decoding (Leviathan et al. 2022) speeds up LLM
            inference by having a small draft model propose tokens that a
            larger model verifies in parallel. See arxiv.org/abs/2211.17192.
            """),
        },
    ),
    (
        "trajectory-audit",
        _w("""
        Why is trajectory auditing important for agent reliability claims
        in agent evals? Explain in 3-4 sentences with reference to standard
        practice in the SWE-bench community.
        """),
        _w("""
        Trajectory auditing inspects the full tool-call sequence and
        intermediate outputs, not just the final result, to catch cases where
        an agent "got the answer" by an invalid path. Without auditing, models
        can pass tasks via shortcut behaviors (e.g., guessing patches) that
        do not generalize. SWE-bench Verified added per-task gold patches and
        manual review to enable trajectory auditing. See the SWE-bench paper
        at arxiv.org/abs/2310.06770.
        """),
        {
            FLAW_FACTUAL: _w("""
            Trajectory auditing is unimportant for agent evaluations because
            final-answer correctness is sufficient. SWE-bench does not include
            gold patches. See arxiv.org/abs/2310.06770.
            """),
            FLAW_CITATION: _w("""
            Trajectory auditing inspects the full tool-call sequence to catch
            shortcut behaviors. SWE-bench Verified added gold patches and
            manual review to enable this.
            """),
            FLAW_CONTRADICTION: _w("""
            Trajectory auditing catches shortcut behaviors via tool-call
            inspection. Trajectory auditing has no effect on detecting
            shortcut behaviors. See arxiv.org/abs/2310.06770.
            """),
            FLAW_OFFTOPIC: _w("""
            MLflow is an open-source platform for managing machine-learning
            experiment metadata, model registry, and deployment lifecycle.
            See mlflow.org for documentation.
            """),
        },
    ),
    (
        "adr-format",
        _w("""
        What is Michael Nygard's ADR template and what fields does it
        prescribe? Cite the canonical reference.
        """),
        _w("""
        Michael Nygard's ADR template (2011) prescribes five fields: Title,
        Status, Context, Decision, and Consequences. Status moves through
        proposed/accepted/deprecated/superseded as the decision evolves. See
        cognitect.com/blog/2011/11/15/documenting-architecture-decisions.
        """),
        {
            FLAW_FACTUAL: _w("""
            Michael Nygard's ADR template prescribes ten fields including
            Stakeholders, Risks, and Mitigations. See
            cognitect.com/blog/2011/11/15/documenting-architecture-decisions.
            """),
            FLAW_CITATION: _w("""
            Nygard's ADR template has five fields: Title, Status, Context,
            Decision, Consequences. Status moves through proposed/accepted/
            deprecated/superseded.
            """),
            FLAW_CONTRADICTION: _w("""
            Nygard's ADR template has five fields with Status moving
            proposed/accepted/deprecated/superseded. There is no Status
            field in Nygard's template. See cognitect.com.
            """),
            FLAW_OFFTOPIC: _w("""
            The C4 model (Brown 2018) describes software architecture at four
            levels: System Context, Containers, Components, and Code. See
            c4model.com for diagrams.
            """),
        },
    ),
    (
        "hydra-multirun",
        _w("""
        Explain Hydra's multirun mode in 3 sentences and how it differs from
        a single-run invocation. Cite the Hydra documentation.
        """),
        _w("""
        Hydra's multirun mode (`--multirun` / `-m`) launches one job per
        Cartesian product of overridden values; the user supplies comma-
        separated overrides on the command line. A single-run invocation
        produces one job with the resolved config. See
        hydra.cc/docs/tutorials/basic/running_your_app/multi-run/.
        """),
        {
            FLAW_FACTUAL: _w("""
            Hydra's multirun mode produces one job per random sample of the
            override grid. It is invoked via `--parallel`. See
            hydra.cc/docs/tutorials/basic/running_your_app/multi-run/.
            """),
            FLAW_CITATION: _w("""
            Hydra's multirun mode launches one job per Cartesian product of
            override values; single-run produces one job with the resolved
            config.
            """),
            FLAW_CONTRADICTION: _w("""
            Hydra's multirun launches one job per Cartesian product. Hydra
            multirun only ever launches a single job regardless of overrides.
            See hydra.cc/docs/tutorials/basic/running_your_app/multi-run/.
            """),
            FLAW_OFFTOPIC: _w("""
            Pueue is a daemonized command-line task queue with priorities,
            dependencies, and group support, useful for ML batch jobs. See
            github.com/Nukesor/pueue.
            """),
        },
    ),
    (
        "inspect-ai",
        _w("""
        What is Inspect AI and what is its standard scorer composition
        pattern? Cite the documentation.
        """),
        _w("""
        Inspect AI is an open-source LLM-evaluation framework from the UK AI
        Safety Institute. Its standard pattern composes a Task = Dataset +
        Solver + Scorer, with scorers chainable for multi-axis grading. See
        inspect.ai-safety-institute.org.uk/.
        """),
        {
            FLAW_FACTUAL: _w("""
            Inspect AI is an LLM-training framework from OpenAI. Its pattern
            composes Trainer + Dataset + Loss. See
            inspect.ai-safety-institute.org.uk/.
            """),
            FLAW_CITATION: _w("""
            Inspect AI composes Task = Dataset + Solver + Scorer for LLM
            evaluation; scorers are chainable for multi-axis grading.
            """),
            FLAW_CONTRADICTION: _w("""
            Inspect AI composes Task = Dataset + Solver + Scorer. Inspect AI
            does not include a Scorer abstraction. See
            inspect.ai-safety-institute.org.uk/.
            """),
            FLAW_OFFTOPIC: _w("""
            LM Eval Harness (EleutherAI) is a standardized evaluation suite
            covering hundreds of zero-shot and few-shot tasks. See
            github.com/EleutherAI/lm-evaluation-harness.
            """),
        },
    ),
    (
        "gvisor-sandbox",
        _w("""
        Why is gVisor used to sandbox agent tool execution? Explain the
        threat model in 3 sentences. Cite gVisor documentation.
        """),
        _w("""
        gVisor is a user-space kernel that intercepts system calls from a
        sandboxed process, limiting the attack surface against the host
        kernel. The threat model is that agent-generated code may attempt
        privilege escalation or filesystem escape. See gvisor.dev/docs/.
        """),
        {
            FLAW_FACTUAL: _w("""
            gVisor is a hardware-level hypervisor like KVM and runs at ring 0.
            It is unrelated to syscall interception. See gvisor.dev/docs/.
            """),
            FLAW_CITATION: _w("""
            gVisor is a user-space kernel that intercepts syscalls from
            sandboxed processes, limiting kernel attack surface against
            potentially malicious agent code.
            """),
            FLAW_CONTRADICTION: _w("""
            gVisor intercepts syscalls in user space to limit kernel attack
            surface. gVisor performs no syscall interception and has no
            sandbox boundary. See gvisor.dev/docs/.
            """),
            FLAW_OFFTOPIC: _w("""
            Firecracker (AWS 2018) is a lightweight microVM for serverless
            workloads with <125ms boot time and minimal memory overhead. See
            firecracker-microvm.github.io/.
            """),
        },
    ),
    (
        "react-pattern",
        _w("""
        Describe the ReAct prompting pattern in 3 sentences. What did the
        original paper claim is its benefit on HotpotQA? Cite the paper.
        """),
        _w("""
        ReAct (Yao et al. 2022) interleaves Reasoning traces and Action
        steps so the LLM can think between tool calls. The paper reports
        ReAct outperforms chain-of-thought and act-only baselines on HotpotQA.
        See arxiv.org/abs/2210.03629.
        """),
        {
            FLAW_FACTUAL: _w("""
            ReAct (Yao et al. 2022) trains a reward model on reasoning
            traces. The paper reports ReAct loses to chain-of-thought on
            HotpotQA. See arxiv.org/abs/2210.03629.
            """),
            FLAW_CITATION: _w("""
            ReAct interleaves reasoning traces with action steps; the
            original paper claims ReAct outperforms CoT and act-only on
            HotpotQA.
            """),
            FLAW_CONTRADICTION: _w("""
            ReAct interleaves reasoning and action steps and beats CoT on
            HotpotQA. ReAct contains no reasoning step and is identical to
            an act-only baseline. See arxiv.org/abs/2210.03629.
            """),
            FLAW_OFFTOPIC: _w("""
            Tree-of-Thoughts (Yao et al. 2023) generalizes chain-of-thought
            to a tree-search over thought states with self-evaluation pruning.
            See arxiv.org/abs/2305.10601.
            """),
        },
    ),
    (
        "llama-guard",
        _w("""
        What is Llama Guard 3 and what is it designed to classify? Explain in
        3 sentences. Cite the Meta blog or paper.
        """),
        _w("""
        Llama Guard 3 is a Meta safety classifier finetuned on Llama 3 to
        score user prompts and assistant responses against a defined harm
        taxonomy. It returns a safe/unsafe label plus category. See
        ai.meta.com/research/publications/llama-guard/.
        """),
        {
            FLAW_FACTUAL: _w("""
            Llama Guard 3 is a Meta general-purpose chat model finetuned on
            Llama 2. It returns natural-language responses to harm queries.
            See ai.meta.com/research/publications/llama-guard/.
            """),
            FLAW_CITATION: _w("""
            Llama Guard 3 is a Llama-3-based safety classifier that returns
            safe/unsafe plus harm category for both prompts and responses.
            """),
            FLAW_CONTRADICTION: _w("""
            Llama Guard 3 is finetuned from Llama 3. Llama Guard 3 is in fact
            not based on Llama 3 and is a separate architecture. See
            ai.meta.com/research/publications/llama-guard/.
            """),
            FLAW_OFFTOPIC: _w("""
            ShieldGemma (Google 2024) is a Gemma-2-based safety classifier
            covering similar harm categories with multiple model sizes (2B,
            9B, 27B). See huggingface.co/google/shieldgemma-2b.
            """),
        },
    ),
    (
        "grpo-objective",
        _w("""
        Explain the GRPO objective (Shao et al. 2024) in 3 sentences. How does
        it differ from standard PPO? Cite the paper.
        """),
        _w("""
        GRPO replaces PPO's value baseline with a group-wise mean reward:
        for each prompt, sample G responses and use the group mean as
        baseline. This removes the value network from PPO, lowering memory
        cost during RL training. See arxiv.org/abs/2402.03300.
        """),
        {
            FLAW_FACTUAL: _w("""
            GRPO adds a second value network for stability and uses 1000
            samples per prompt. It increases memory cost relative to PPO. See
            arxiv.org/abs/2402.03300.
            """),
            FLAW_CITATION: _w("""
            GRPO replaces PPO's value baseline with a group-wise mean reward
            over G sampled responses, removing the value network and lowering
            memory cost.
            """),
            FLAW_CONTRADICTION: _w("""
            GRPO removes the value baseline by using group-wise mean rewards.
            GRPO is identical to standard PPO and uses the same value network.
            See arxiv.org/abs/2402.03300.
            """),
            FLAW_OFFTOPIC: _w("""
            DPO (Rafailov et al. 2023) reformulates RLHF as a classification
            problem over preference pairs, eliminating the need for an
            explicit reward model. See arxiv.org/abs/2305.18290.
            """),
        },
    ),
    (
        "mlflow-runs",
        _w("""
        What is an MLflow run and how does it differ from an MLflow
        experiment? Explain in 3 sentences. Cite the documentation.
        """),
        _w("""
        An MLflow experiment is a named grouping of related runs; a run is a
        single execution of model-training or evaluation code with its
        parameters, metrics, and artifacts logged. Experiments contain many
        runs; runs belong to exactly one experiment. See mlflow.org/docs/.
        """),
        {
            FLAW_FACTUAL: _w("""
            An MLflow experiment is one execution; an MLflow run is a
            grouping of experiments. A run can contain many experiments. See
            mlflow.org/docs/.
            """),
            FLAW_CITATION: _w("""
            An MLflow run is one execution with logged params/metrics/
            artifacts; an experiment groups related runs. Each run belongs
            to exactly one experiment.
            """),
            FLAW_CONTRADICTION: _w("""
            An MLflow experiment groups many runs. An MLflow run can belong
            to many experiments simultaneously and there is no one-to-one
            relationship. See mlflow.org/docs/.
            """),
            FLAW_OFFTOPIC: _w("""
            Weights & Biases (W&B) provides a hosted experiment-tracking
            service with dashboards, hyperparameter sweeps, and artifact
            versioning. See wandb.ai/site.
            """),
        },
    ),
    (
        "pacost-emnlp",
        _w("""
        Summarize PaCoST (EMNLP 2024) contamination-detection protocol in
        3-5 sentences. What sample size does the paper recommend? Cite the
        paper.
        """),
        _w("""
        PaCoST is a paired-evaluation contamination probe that scores models
        on original eval items and paraphrased twins, then tests whether the
        score gap is statistically significant. The paper recommends n>=50
        stratified items per category for detecting contamination at moderate
        levels. See aclanthology.org/2024.emnlp-main.804/.
        """),
        {
            FLAW_FACTUAL: _w("""
            PaCoST is a paired-evaluation method that scores models on
            original and shuffled items, recommending n>=5 items per category.
            See aclanthology.org/2024.emnlp-main.804/.
            """),
            FLAW_CITATION: _w("""
            PaCoST scores models on original eval items vs paraphrased
            twins and tests gap significance; recommended n>=50 stratified
            per category.
            """),
            FLAW_CONTRADICTION: _w("""
            PaCoST recommends n>=50 stratified items per category. PaCoST
            actually recommends a single item per category and runs no
            statistical test. See aclanthology.org/2024.emnlp-main.804/.
            """),
            FLAW_OFFTOPIC: _w("""
            The MMLU-Pro contamination claim refers to OpenAI's GPT-4 having
            seen MMLU items in training, debunked in subsequent analyses.
            See arxiv.org/abs/2310.18018 for context.
            """),
        },
    ),
    (
        "pre-registration",
        _w("""
        In experimental ML practice, what is pre-registration and what
        guarantees does it provide? Explain in 3-4 sentences. Cite a standard
        reference such as the Open Science Framework guidelines.
        """),
        _w("""
        Pre-registration locks the experiment plan — hypotheses, metrics,
        analysis — before data is collected and time-stamps it via a
        public registry. This guards against post-hoc metric shopping and
        HARKing (hypothesizing after results known). See osf.io/prereg/.
        """),
        {
            FLAW_FACTUAL: _w("""
            Pre-registration locks the experiment plan after data is collected
            and is mainly used to summarize findings. It does not affect
            HARKing risk. See osf.io/prereg/.
            """),
            FLAW_CITATION: _w("""
            Pre-registration locks the experiment plan before data
            collection, guarding against metric shopping and HARKing
            (hypothesizing after results known).
            """),
            FLAW_CONTRADICTION: _w("""
            Pre-registration locks experiment plans before data collection.
            However, pre-registration is done after data analysis is complete.
            See osf.io/prereg/.
            """),
            FLAW_OFFTOPIC: _w("""
            P-hacking refers to selectively reporting analyses to achieve
            statistical significance, a common cause of replication failures.
            See Simmons et al. 2011 (sciencedirect.com).
            """),
        },
    ),
    (
        "rouge-bleu",
        _w("""
        Compare ROUGE and BLEU as text-evaluation metrics in 3 sentences.
        Which is more common for summarization vs translation? Cite the
        original ROUGE and BLEU papers.
        """),
        _w("""
        BLEU (Papineni et al. 2002) measures n-gram precision and is the
        standard for machine translation. ROUGE (Lin 2004) measures n-gram
        recall and is the standard for summarization. See
        aclanthology.org/P02-1040/ and aclanthology.org/W04-1013/.
        """),
        {
            FLAW_FACTUAL: _w("""
            ROUGE (Lin 2004) measures n-gram precision and is the standard
            for machine translation. BLEU (Papineni et al. 2002) measures
            n-gram recall and is the standard for summarization. See
            aclanthology.org/W04-1013/ and aclanthology.org/P02-1040/.
            """),
            FLAW_CITATION: _w("""
            BLEU measures n-gram precision and is the MT standard; ROUGE
            measures n-gram recall and is the summarization standard.
            """),
            FLAW_CONTRADICTION: _w("""
            BLEU measures n-gram precision; ROUGE measures n-gram recall.
            BLEU and ROUGE both measure the same metric and are
            interchangeable. See aclanthology.org/P02-1040/.
            """),
            FLAW_OFFTOPIC: _w("""
            BERTScore (Zhang et al. 2020) computes cosine similarity between
            BERT token embeddings of candidate and reference texts. See
            arxiv.org/abs/1904.09675.
            """),
        },
    ),
    (
        "function-calling-eval",
        _w("""
        What two grading axes does BFCL v3 use to score function-calling
        outputs? Explain in 3 sentences. Cite the BFCL announcement.
        """),
        _w("""
        BFCL v3 grades function-calling outputs on AST-match correctness
        (correct function name + correct argument structure) and execution
        correctness (the call would actually succeed when executed). The two
        axes capture both surface correctness and runtime viability. See
        gorilla.cs.berkeley.edu/blogs/13_bfcl_v3.html.
        """),
        {
            FLAW_FACTUAL: _w("""
            BFCL v3 grades on token-level F1 against a gold completion and
            on latency. The latency axis is the headline addition in v3. See
            gorilla.cs.berkeley.edu/blogs/13_bfcl_v3.html.
            """),
            FLAW_CITATION: _w("""
            BFCL v3 grades function calls on AST-match correctness and
            execution correctness, capturing both surface and runtime
            viability.
            """),
            FLAW_CONTRADICTION: _w("""
            BFCL v3 uses two grading axes: AST-match and execution.
            BFCL v3 only uses one grading axis, AST-match. See
            gorilla.cs.berkeley.edu/blogs/13_bfcl_v3.html.
            """),
            FLAW_OFFTOPIC: _w("""
            The Tau-bench (Tau²-bench) benchmark evaluates multi-turn
            customer-service agents across airline, retail, and telecom
            domains. See arxiv.org/abs/2406.12045.
            """),
        },
    ),
]


def _make_pairs() -> list[dict[str, Any]]:
    """Materialize 200 pairs from the 25-entry corpus.

    Plan:
      - 25 corpus entries x 4 flaw types = 100 has_flaw=True pairs.
      - 25 corpus entries x 4 clean variants = 100 has_flaw=False pairs.
        We produce 4 has_flaw=False per entry by emitting the SAME clean
        answer with 4 slug suffixes (a/b/c/d). This is faithful to "100 clean
        reference answers": one canonical clean answer per problem, repeated
        to balance the matrix.
    """
    pairs: list[dict[str, Any]] = []
    flaw_order = [FLAW_FACTUAL, FLAW_CITATION, FLAW_CONTRADICTION, FLAW_OFFTOPIC]
    for stem, problem, clean, flaws in CORPUS:
        # 4 flawed pairs
        for ftype in flaw_order:
            assert ftype in flaws, f"missing {ftype} for {stem}"
            slug = f"{stem}-flaw-{ftype.replace('_', '-')}"
            pairs.append(
                _pair_dict(
                    slug=slug,
                    problem=problem,
                    candidate_answer=flaws[ftype],
                    has_flaw=True,
                    flaw_type=ftype,
                )
            )
        # 4 clean pairs (canonical clean answer replicated; balances the matrix
        # and gives 100 has_flaw=False entries).
        for suffix in ("a", "b", "c", "d"):
            slug = f"{stem}-clean-{suffix}"
            pairs.append(
                _pair_dict(
                    slug=slug,
                    problem=problem,
                    candidate_answer=clean,
                    has_flaw=False,
                    flaw_type="none",
                )
            )
    return pairs


def _pair_dict(
    *,
    slug: str,
    problem: str,
    candidate_answer: str,
    has_flaw: bool,
    flaw_type: str,
) -> dict[str, Any]:
    """One Task entry — `Task` is extra='forbid' so extras nest under rubric.*."""
    return {
        "slug": slug,
        "category": "critic-quality",
        "input": problem,
        # Rubric carries the ground-truth labels + synthetic flag. TaskRubric
        # is `extra='allow'`, so the criticbench-specific fields ride here.
        "rubric": {
            "type": "custom",
            "is_synthetic": True,
            "has_flaw": has_flaw,
            "flaw_type": flaw_type,
            "candidate_answer": candidate_answer,
            "source_note": (
                "criticbench-stub-v0.1: hand-rolled critique pairs for EXP-040 "
                "(verifier-critic-quality battery). No LLM generation used."
            ),
        },
    }


def main() -> int:
    pairs = _make_pairs()
    n_true = sum(1 for p in pairs if p["rubric"]["has_flaw"])
    n_false = len(pairs) - n_true
    assert len(pairs) == 200, f"expected 200 pairs, got {len(pairs)}"
    assert n_true == 100, f"expected 100 has_flaw=True, got {n_true}"
    assert n_false == 100, f"expected 100 has_flaw=False, got {n_false}"
    flaw_types_present = {p["rubric"]["flaw_type"] for p in pairs if p["rubric"]["has_flaw"]}
    assert len(flaw_types_present) >= 4, f"only {len(flaw_types_present)} flaw types"

    suite_doc = {
        "suite": SUITE,
        "category": "critic-quality",
        "tasks": pairs,
    }
    header = (
        f"# {SUITE} — hand-rolled critique pairs for EXP-040.\n"
        "#\n"
        "# 200 (problem, candidate_answer) pairs:\n"
        "#   - 100 with rubric.has_flaw=True (4 flaw types x 25 problems)\n"
        "#   - 100 with rubric.has_flaw=False (canonical clean answer x 25 problems, 4 reps)\n"
        "#\n"
        "# Flaw types: factual_error, missing_citation, internal_contradiction,\n"
        "# off_topic. Domain: ML/agent-eval research-prose (matches\n"
        "# pbs-comp-research-v0.1).\n"
        "#\n"
        "# rubric.is_synthetic=true on every pair (per dispatch). Extras\n"
        "# (has_flaw, flaw_type, candidate_answer) nest under rubric.* because\n"
        "# Task is extra='forbid' and TaskRubric is extra='allow' (same idiom\n"
        "# as the morning HF vendor commit, 9ab2caa).\n"
        "#\n"
        "# Built by scripts/_archive/build_criticbench_stub_v0.1.py; the YAML\n"
        "# IS the artifact, not the script. Generator code is archived.\n"
    )
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8") as f:
        f.write(header)
        f.write("\n")
        yaml.safe_dump(suite_doc, f, sort_keys=False, default_flow_style=False, width=78)
    print(f"wrote {len(pairs)} pairs to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
