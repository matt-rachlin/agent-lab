"""lab.bodies.chain_of_verification — CoVe pattern (Dhuliawala et al.).

Seventeenth deployable body. Implements the "Chain-of-Verification"
pattern in the lab's composition primitives:

1. **Writer** drafts an initial answer to the question.
2. **Planner** reads the draft and emits N independent verification
   questions about specific claims in the draft.
3. **Verifier** answers each verification question IN ISOLATION (no
   access to the draft or the other verification answers — this
   isolation is the key to avoiding sycophancy bias).
4. **Reviser** reads the original question, the draft, and every
   verification Q/A pair, and produces the final revised answer.

The pattern's value: a single LAR drafting an answer often hallucinates
specific facts. Isolating verification questions removes the
context-bias toward agreeing with the draft. The reviser then has
ground truth to anchor on for each claim.

The verifier stage runs questions in parallel via ThreadPoolExecutor
(no shared state between questions — they're independent by design).

Tier per ADR-026: writer / planner / verifier / reviser models are
independent. Natural deployment is cheap writer + strong
planner+verifier (where hallucination-detection matters most) +
cheap reviser. Actor name is ``chain_of_verification``; not in
PRIVATE_ACTORS.
"""

from lab.bodies.chain_of_verification.body import (
    CoVeResult,
    VerificationQA,
    chain_of_verification,
)

__all__ = ["CoVeResult", "VerificationQA", "chain_of_verification"]
