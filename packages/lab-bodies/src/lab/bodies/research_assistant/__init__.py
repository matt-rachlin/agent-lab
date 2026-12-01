"""lab.bodies.research_assistant — verifier-grounded research body (ADR-042).

# ADR-042: verifier-grounded

First production-shaped body in the lab. Takes a research question,
retrieves passages from the `lab-self` KB, drafts an answer, grades
every load-bearing claim with the appropriate verifier tool per
ADR-042's claim-shape -> tool table, and emits a structured response
in which each claim is tagged `verified` / `refuted` / `unverified`.

The body is the gate for ADR-042 (`proposed` -> `accepted`) and is the
EXP-053 subject (50 lab-self questions; H1: verifier-grounded accuracy
>= 0.70, ungraded-claim rate <= 0.30).

Pipeline (see :func:`research_assistant`):

1. **Retrieve.** :func:`_retrieve` calls
   :func:`lab.agent.tools.kb_query.kb_query` against the sealed
   `lab-self` KB (k=8, fusion="rrf", no reranker, no multi-query
   per the post-EXP-004c default).
2. **Draft.** :func:`_draft` runs a single-turn LLM call that ingests
   the question + retrieved passages and emits a free-form answer.
3. **Claim-extract.** :func:`_claim_extract` runs a structured-output
   LLM call that parses the draft into a list of candidate
   load-bearing claim sentences.
4. **Claim-grade.** :func:`_claim_grade` consults the verification
   registry (claim-shape -> verifier tool) and calls the matching
   verifier tool as a plain Python function. Returns a
   :class:`GroundedClaim` per ADR-042's output schema.
5. **Emit.** :func:`_emit` packages the claims + the draft + retrieval
   evidence into a :class:`ResearchAnswer`.

Why "verifier-grounded" matters: F-036/F-037 showed brief-instruction
honest baselines on reasoning-trained models collapse the trained CoT
surface — the LLM-as-judge read of "is this answer correct" was
confounded. For claim shapes whose ground truth is computable
(arithmetic, algebra, SAT/UNSAT, Lean theorems, code properties), a
verifier tool gives a deterministic verdict and replaces the judge as
the primary grader. ADR-042 declares this contract; this body is the
first to implement it end-to-end.

Containerization: ADR-039 (invariant). The body runs inside the
`research-assistant` container spec at
`conf/agents/research-assistant.yaml`. The verifier tools are called
as Python functions inside the body's process (NOT as MCP tools
exposed to the model — that path remains agent-runtime + ADR-039
gated). `kb_query` is called the same way today; future iterations
that expose it to the model gain the model-reachable tool surface and
require the existing ADR-039 container.

Soft-degrade contract: the body never raises on missing infrastructure.
A host without Lean returns `verdict="unverified"` for Lean-shape
claims with the soft-degrade reason surfaced. Same for Z3, SymPy,
Hypothesis, and `kb_query`.
"""

from lab.bodies.research_assistant.body import (
    GroundedClaim,
    ResearchAnswer,
    ResearchAssistantConfig,
    research_assistant,
)

#: Body identifier used by the registry + the scoreboard. Matches the
#: directory name; downstream code (sweep configs, scoreboard cards)
#: imports this constant rather than hard-coding the string.
RESEARCH_ASSISTANT_BODY = "research_assistant"

__all__ = [
    "RESEARCH_ASSISTANT_BODY",
    "GroundedClaim",
    "ResearchAnswer",
    "ResearchAssistantConfig",
    "research_assistant",
]
