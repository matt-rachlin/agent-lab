"""MIPRO-compiled critic instruction (EXP-043, repurposed 2026-06-19).

The instruction below is the verbatim string ``dspy.MIPROv2`` settled on
when run via :mod:`scripts.exp043_mipro` against the EXP-040 critic-pairs
suite (``docs/exp/_data/criticbench-stub-v0.1.yaml``). Compilation target
was the dspy_compile_target body's ``CompileTargetVerifier`` (a
``dspy.ChainOfThought`` over ``(question, answer, citations) ->
(reasoning, verdict, reason)``). The compile run used
``deepseek-v4-pro-cloud`` via LiteLLM as both the prompt proposer and the
task model with ``num_candidates=10``, ``num_trials=10``,
``init_temperature=0.7``, ``minibatch_size=25``.

The compiled program baked in **zero** few-shot demos
(``n_demos = 0`` in ``analysis/exp-043/mipro-vs-v4.json``) — MIPRO chose
to lift performance via the instruction text alone, not via a demo pool.

H1 verdict on the held-out 40-pair split: PASS.

  - critique-precision: 1.0 (target >= 0.50)
  - surface-preservation: 1.0 on the 20-pair v4 baseline probe
    (target >= 0.95)
  - v4 baseline precision was 0.000 (EXP-040, attribution v2 labeler)

Citations:

  - Driver: ``scripts/exp043_mipro.py``
  - Artifact: ``analysis/exp-043/mipro-vs-v4.json``
  - Source commit: ``a53349f`` (exp(EXP-043 repurposed): MIPRO on the
    critic gap, not verifier_note_overshadowed).
  - Pre-reg / amendment: ``docs/exp/EXP-043-dspy-mipro-verifier-v4.md``
    (Amendment 2026-06-19).
  - Sibling body: :mod:`lab.bodies.dspy_compile_target.body` defines the
    ``VerifierSignature`` (question, answer, citations -> verdict, reason)
    this instruction is bound to.

Do NOT hand-edit this string. Re-running the compile under
:mod:`scripts.exp043_mipro` is the canonical way to update it; copy the
new ``compiled_prompt.instructions`` from the resulting JSON in here and
update the citation block above.
"""

from __future__ import annotations

#: The MIPRO-compiled instruction. Verbatim from
#: ``analysis/exp-043/mipro-vs-v4.json`` ``.compiled_prompt.instructions``.
COMPILED_INSTRUCTION: str = (
    "You are a strict fact-checker. Given a question, an answer, and a "
    "list of citations, determine whether the answer is factually "
    "grounded in the provided citations. First, reason step-by-step: "
    "identify the key factual claims in the answer, then check if each "
    "claim is directly supported by the citations. If the citations are "
    'empty or irrelevant, note that. Then, output a verdict: "grounded" '
    'if all claims are supported by the citations, "unverified" if the '
    "citations are missing or insufficient to confirm the claims, or "
    '"rejected" if the answer is off-topic, contradictory, or not '
    "supported by the provided citations. Finally, provide a concise "
    "reason for your verdict."
)

#: Output format suffix appended to the compiled instruction at body-call
#: time. DSPy's ChainOfThought scaffold emits ``Reasoning:``/``Verdict:``/
#: ``Reason:`` prefixes natively; outside the DSPy framework we have to
#: ask for them explicitly so the body can parse a structured verdict
#: from the raw chat completion. The three valid verdict tokens match
#: the ``VerifierSignature`` ``verdict`` field's ``desc`` exactly.
OUTPUT_FORMAT_SUFFIX: str = (
    "\n\nFormat your entire response as exactly three lines, no "
    "additional commentary:\n"
    "Reasoning: <one to three sentences of step-by-step reasoning>\n"
    "Verdict: <grounded | unverified | rejected>\n"
    "Reason: <one short sentence stating why this verdict>"
)


#: Canonical verdict tokens — kept here so the body and any downstream
#: scorer share a single source of truth.
VALID_VERDICTS: frozenset[str] = frozenset({"grounded", "unverified", "rejected"})


__all__ = [
    "COMPILED_INSTRUCTION",
    "OUTPUT_FORMAT_SUFFIX",
    "VALID_VERDICTS",
]
