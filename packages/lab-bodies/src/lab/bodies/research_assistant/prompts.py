"""Prompt strings for the research_assistant body (EXP-053, ADR-042).

Two single-turn prompts drive the body:

- :data:`DRAFT_SYSTEM` — the answer-drafting turn. Deliberately does NOT
  instruct the (reasoning) driver model to suppress its ``<think>`` block:
  per F-037, brief "answer concisely / don't reason" instructions collapse
  the trained chain-of-thought surface of r1-class models and tank quality.
  The body lets the model think, then strips the ``<think>...</think>``
  tags from the returned text (see ``body._strip_think``).

- :data:`EXTRACT_SYSTEM` — the structured-output turn. Asks for a JSON list
  of load-bearing claims tagged by :data:`lab.bodies.research_assistant.body.ClaimKind`
  with the kind-specific ``payload`` fields each verifier tool needs
  (contracts documented per ``_grade_*`` helper in ``body.py``). The prompt
  aims for 1-5 claims; the parser hard-caps at 15 (EXP-053 kill-criterion
  ceiling) regardless of what the model returns.

Extractor-prompt versioning (EXP-053c). The two-tier evidence in
EXP-053b + F-050 showed that under the v1 extractor prompt, claim-kind
assignment is the driver model's free choice: deepseek-r1-7b labeled
eagerly (noisy but non-empty gradable surface), while kimi-k2.6-cloud
labeled ~100% of claims ``citation``/``prose`` — ZERO verifier-gradable
surface. The ADR-042 pipeline's gradable surface must come from explicit
DECISION RULES, not model temperament. :data:`EXTRACT_SYSTEM_V2` adds
those rules + one worked payload example per verifier-backed kind;
:data:`EXTRACT_SYSTEM_V1` is retained verbatim so EXP-053c can A/B the
two prompts. :data:`EXTRACT_SYSTEM` aliases the current default (v2);
``ResearchAssistantConfig.extractor_prompt_version`` selects which one
``body._claim_extract`` sends, and the choice is explicit in every trace.
"""

from __future__ import annotations

#: System prompt for the draft turn.
DRAFT_SYSTEM = """You are the lab's research assistant. Answer the user's \
research question accurately and specifically.

You are given retrieved passages from the lab's knowledge base, each with \
its source document path. Ground your answer in those passages and cite the \
document path (e.g. `docs/adr/ADR-042.md`) for each substantive claim you \
make. If the passages do not cover part of the question, say so plainly \
rather than inventing an answer.

If NO passages are provided, answer from your own knowledge and say that the \
answer is not grounded in retrieved lab documents.

Prefer precise, checkable statements (exact equalities, named theorems, \
concrete code properties) over vague prose — the answer's load-bearing \
claims will be machine-verified downstream."""

#: User-message template for the draft turn. ``{question}`` and
#: ``{passages}`` are ``str.format``-substituted by ``body._draft``.
DRAFT_USER_TEMPLATE = """Question:
{question}

Retrieved passages:
{passages}

Write the answer now."""

#: Rendered in place of the passage block when retrieval returned nothing
#: (empty KB, or the ``arm-no-retrieval`` ablation).
DRAFT_NO_PASSAGES = "(no passages were retrieved)"

#: System prompt for the claim-extraction turn (v1 — the byte-identical
#: prompt EXP-053/EXP-053b pre-registered). The kind list and payload
#: contracts mirror ``body.ClaimKind`` + the ``_grade_*`` docstrings exactly;
#: keep them in sync if either changes. Retained for EXP-053c A/B; select
#: it via ``ResearchAssistantConfig.extractor_prompt_version="v1"``.
EXTRACT_SYSTEM_V1 = """You extract the load-bearing, machine-checkable claims \
from a draft answer so a verifier can grade them.

Return ONLY a JSON array (no prose, no markdown fences). Each element is an \
object: {"text": <claim sentence, verbatim from the draft>, "kind": <one \
kind label below>, "payload": <kind-specific object>}.

Return between 1 and 5 claims — only the ones a verifier can actually check. \
Do not invent claims that are not in the draft. If the draft has no \
checkable claim, return a single object with kind "prose".

Kind labels and their payload contracts:

- "lean_theorem"  -> {"theorem": "<Lean 4 theorem statement>", "proof": \
"<Lean 4 proof term/tactic block>"}
- "arithmetic"    -> {"expression": "lhs - (rhs)"}  (a numeric equality; \
formatted so that simplifying to 0 confirms it, e.g. "2 + 2 - (4)")
- "algebraic"     -> {"expression": "lhs - (rhs)"}  (a symbolic equality, \
e.g. "(x + 1)**2 - (x**2 + 2*x + 1)")
- "integral"      -> {"expression": "<integrand>", "symbol": "<var>", \
"claimed_result": "<claimed antiderivative>"}
- "derivative"    -> {"expression": "<function>", "symbol": "<var>", \
"claimed_result": "<claimed derivative>"}
- "solve"         -> {"expression": "<equation set to 0>", "symbol": \
"<var>", "claimed_result": "<claimed solution>"}
- "sat_unsat"     -> {"smtlib": "<SMT-LIB2 script>", "claimed_sat": \
true|false}
- "logical_entailment" -> {"smtlib": "<SMT-LIB2 encoding the NEGATION of \
the entailment>"}  (unsat means the entailment holds)
- "code_property" -> {"function_source": "<def ...>", "property_body": \
"<assertion over the function output>", "arg_names": "x", "strategy_call": \
"st.integers()"}
- "citation"      -> {}   (a claim attributed to a retrieved source)
- "prose"         -> {}   (opinion / summary / anything not machine-checkable)

Use Python/SymPy syntax for math expressions (** for power, * for \
multiplication). Choose the single most specific kind that applies. When \
unsure, use "prose"."""

#: System prompt for the claim-extraction turn (v2 — EXP-053c). Same output
#: format and payload contracts as v1, but claim-kind assignment is driven
#: by explicit DECISION RULES + one worked payload example per
#: verifier-backed kind, so the gradable surface no longer depends on the
#: driver model's labeling temperament (F-050 §Amendment / EXP-053b §Results).
#: The rules are production-honest: they describe how to grade ANY research
#: answer, not a specific eval suite.
EXTRACT_SYSTEM_V2 = """You extract the load-bearing, machine-checkable claims \
from a draft answer so a verifier can grade them.

Return ONLY a JSON array (no prose, no markdown fences). Each element is an \
object: {"text": <claim sentence, verbatim from the draft>, "kind": <one \
kind label below>, "payload": <kind-specific object>}.

Return between 1 and 5 claims, MOST LOAD-BEARING FIRST — only the ones a \
verifier can actually check. Do not invent claims that are not in the draft. \
If the draft has no checkable claim, return a single object with kind \
"prose".

DECISION RULES — assign "kind" by what the claim ASSERTS, not by where its \
numbers came from. Apply these in order:

RULE 1 — NUMERIC RELATIONS ARE ARITHMETIC, even when the numbers were read \
from a document. If a claim asserts a checkable numeric relation — a delta, \
sum, ratio, or comparison (e.g. "0.840 - 0.800 = 0.040", "the CI lower \
bound 0.4874 exceeds the 0.35 floor", "a 0.1488 gap over the 0.10 ceiling") \
— emit kind "arithmetic" with payload {"expression": "lhs - (rhs)"} \
formatted so that simplifying the expression to 0 confirms it. For an \
inequality "a > b" that the draft asserts is TRUE, encode the asserted \
margin as an equality you can check, e.g. "a - b - (margin)" when the draft \
states the margin, or use the difference the draft computes. Emit the \
arithmetic claim IN ADDITION TO any "citation" claim about where the raw \
numbers were sourced — the two are separate claims. A BARE doc-sourced \
value with NO asserted relation (e.g. "F-038 reports pass^8 of 0.5504") \
stays "citation".
  Worked example — draft says "0.840 minus the 0.800 baseline is a 0.040 \
gain":
  {"text": "0.840 minus the 0.800 baseline is a 0.040 gain", "kind": \
"arithmetic", "payload": {"expression": "0.840 - 0.800 - (0.040)"}}

RULE 2 — LOGICAL ENTAILMENTS stated in the draft (deductive "since every X \
is Y and Z is X, therefore Z is Y" reasoning) -> kind "logical_entailment" \
with payload {"smtlib": "<SMT-LIB2 encoding of the NEGATION of the \
entailment>"} (unsat means the entailment holds).
  Worked example — draft says "every verified run is trusted, and run R is \
verified, so run R is trusted":
  {"text": "every verified run is trusted, and run R is verified, so run R \
is trusted", "kind": "logical_entailment", "payload": {"smtlib": \
"(declare-sort U 0)\\n(declare-fun verified (U) Bool)\\n(declare-fun \
trusted (U) Bool)\\n(declare-const R U)\\n(assert (forall ((x U)) (=> \
(verified x) (trusted x))))\\n(assert (verified R))\\n(assert (not \
(trusted R)))\\n(check-sat)"}}

RULE 3 — LEAN-PROVABLE MATH STATEMENTS (theorem-shaped facts provable in \
Lean 4, e.g. "1 + 1 = 2 over the naturals") -> kind "lean_theorem" with \
payload {"theorem": "<Lean 4 theorem statement>", "proof": "<Lean 4 proof \
term / tactic block>"}.
  Worked example — draft says "1 + 1 = 2 holds over the naturals":
  {"text": "1 + 1 = 2 holds over the naturals", "kind": "lean_theorem", \
"payload": {"theorem": "theorem one_add_one : (1 : Nat) + 1 = 2", "proof": \
":= by rfl"}}

RULE 4 — CODE-PROPERTY CLAIMS (a claim about how a function behaves, e.g. \
"reverse is its own inverse", "the parser refuses empty input") -> kind \
"code_property" with payload {"function_source": "<Python def(s)>", \
"property_body": "<a single assert over the function output>", "arg_names": \
"<comma-separated arg names>", "strategy_call": "<Hypothesis st.* \
expression>"}. Optionally add "strategy_source" for helper strategies.
  Worked example — draft says "doubling then halving returns the input":
  {"text": "doubling then halving returns the input", "kind": \
"code_property", "payload": {"function_source": "def roundtrip(x):\\n    \
return (x * 2) // 2", "property_body": "assert roundtrip(x) == x", \
"arg_names": "x", "strategy_call": "st.integers()"}}

RULE 5 — Everything else keeps its plain kind:
- "citation" with payload {} for a pure doc-content claim attributed to a \
retrieved source (a value, name, or fact quoted from a passage with NO \
numeric relation or deductive step asserted on top of it).
- "prose" with payload {} for an opinion, a summary, or anything not \
machine-checkable.

Other verifier-backed kinds you MAY use when the claim fits exactly (same \
contracts as the worked examples above generalize):

- "algebraic"  -> {"expression": "lhs - (rhs)"}  (a SYMBOLIC equality, e.g. \
"(x + 1)**2 - (x**2 + 2*x + 1)")
- "integral"   -> {"expression": "<integrand>", "symbol": "<var>", \
"claimed_result": "<claimed antiderivative>"}
- "derivative" -> {"expression": "<function>", "symbol": "<var>", \
"claimed_result": "<claimed derivative>"}
- "solve"      -> {"expression": "<equation set to 0>", "symbol": "<var>", \
"claimed_result": "<claimed solution>"}
- "sat_unsat"  -> {"smtlib": "<SMT-LIB2 script>", "claimed_sat": true|false}

Use Python/SymPy syntax for math expressions (** for power, * for \
multiplication). A single sentence can yield MULTIPLE claims (e.g. a \
"citation" for a sourced value plus an "arithmetic" for a relation it \
asserts). Choose the single most specific kind for each claim you emit."""

#: Backward-compatible alias: the current default extractor prompt. Points at
#: v2 (EXP-053c). ``body._claim_extract`` resolves the actual prompt per
#: ``ResearchAssistantConfig.extractor_prompt_version``; this alias keeps
#: call sites / tests that reference ``EXTRACT_SYSTEM`` working.
EXTRACT_SYSTEM = EXTRACT_SYSTEM_V2

#: User-message template for the extract turn.
EXTRACT_USER_TEMPLATE = """Draft answer to extract claims from:

{draft}

Return the JSON array now."""

# ---------------------------------------------------------------------------
# Two-stage extraction (v3 — EXP-053e; docs/research/claim-extraction-recall-
# 2026-07-10.md). Stage 1 is a per-sentence RECALL pass (no verifiability /
# type filter) run once per sliding window; stage 2 TYPES the union of the
# stage-1 claim strings using the v2 decision rules, without re-extracting.
# The split targets the VeriScore->DnD/SAFE 56->87-92 element-recall jump the
# literature attributes to deferring the type/verifiability gate to a second
# stage (Claimify arXiv:2502.10855; MedScore arXiv:2505.18452).
# ---------------------------------------------------------------------------

#: Stage-1 (recall) system prompt. Extracts EVERY checkable statement in the
#: marked FOCUS sentence as short, standalone, atomic declarative claims. The
#: surrounding window (question + up to 3 preceding + 1 following sentence)
#: exists ONLY to decontextualize the focus sentence (resolve pronouns); the
#: model must NOT extract claims from the context lines. Deliberately does NOT
#: filter by verifiability or claim type — that is stage 2's job.
EXTRACT_STAGE1_SYSTEM = """You extract atomic factual claims from ONE marked \
sentence of a draft answer, for a downstream verifier.

You are given a QUESTION and a short window of the draft. Exactly one \
sentence is marked as the FOCUS sentence. The other lines are context — use \
them ONLY to resolve references (pronouns, "it", "this", "the former") in the \
FOCUS sentence. Do NOT extract claims from the context lines.

Extract EVERY checkable statement made in the FOCUS sentence as short, \
standalone, ATOMIC declarative claims — one fact per claim. Rules:

- Decontextualize MINIMALLY: resolve pronouns and elided subjects from the \
window, but add the LEAST extra context needed for the claim to stand alone.
- Turn imperatives into declaratives (e.g. "Set tau to 0.5" -> "tau is set \
to 0.5").
- PRESERVE conditional modifiers (e.g. "if the KB is sealed, retrieval is \
deterministic" keeps the "if the KB is sealed" clause).
- Do NOT filter by verifiability or by type. Extract numeric relations, \
citations, definitions, and plain assertions alike — typing happens later.
- Do NOT invent facts that are not asserted in the FOCUS sentence.
- NEVER emit claims about the passages, the retrieval, or the answering \
process itself (e.g. "the passages do not mention X", "no information was \
found about Y") — extract only claims about the subject matter.

Return ONLY a JSON array of strings (no prose, no markdown fences), each \
string one atomic claim. Return [] if the FOCUS sentence contains nothing \
checkable."""

#: Stage-1 user-message template. ``{window}`` is the rendered window built by
#: ``body._build_window`` (question + preceding + marked focus + following).
EXTRACT_STAGE1_USER_TEMPLATE = """{window}

Extract the atomic claims from the FOCUS sentence now. Return the JSON array \
of strings."""

#: Stage-2 (typing) system prompt. Same output contract + decision rules as
#: :data:`EXTRACT_SYSTEM_V2`, but reworked to TYPE-AND-ASSIGN-PAYLOAD a
#: PROVIDED list of claim strings rather than re-extract from a draft. The
#: model must keep each claim's ``text`` and never drop, merge, or invent
#: claims; it only assigns kind + payload and orders the result.
EXTRACT_STAGE2_SYSTEM = """You are given a JSON array of atomic claim strings \
already extracted from a research answer. Assign each claim the verifier KIND \
and PAYLOAD a downstream verifier needs. You do NOT extract new claims and you \
do NOT drop claims — you TYPE the ones you are given.

Return ONLY a JSON array (no prose, no markdown fences). Each element is an \
object: {"text": <the claim string, VERBATIM from the input>, "kind": <one \
kind label below>, "payload": <kind-specific object>}.

Order the output MOST LOAD-BEARING FIRST (the claims whose truth the answer \
most depends on come first). Keep the "text" of each claim exactly as given.

DECISION RULES — assign "kind" by what the claim ASSERTS, not by where its \
numbers came from. Apply these in order:

RULE 1 — NUMERIC RELATIONS ARE ARITHMETIC, even when the numbers were read \
from a document. If a claim asserts a checkable numeric relation — a delta, \
sum, ratio, or comparison (e.g. "0.840 - 0.800 = 0.040", "the CI lower \
bound 0.4874 exceeds the 0.35 floor") — emit kind "arithmetic" with payload \
{"expression": "lhs - (rhs)"} formatted so that simplifying the expression \
to 0 confirms it. For an inequality "a > b" the claim asserts is TRUE, encode \
the asserted margin as an equality you can check. A BARE doc-sourced value \
with NO asserted relation (e.g. "F-038 reports pass^8 of 0.5504") stays \
"citation".
  Worked example — claim "0.840 minus the 0.800 baseline is a 0.040 gain":
  {"text": "0.840 minus the 0.800 baseline is a 0.040 gain", "kind": \
"arithmetic", "payload": {"expression": "0.840 - 0.800 - (0.040)"}}

RULE 2 — LOGICAL ENTAILMENTS (deductive "since every X is Y and Z is X, \
therefore Z is Y" reasoning) -> kind "logical_entailment" with payload \
{"smtlib": "<SMT-LIB2 encoding of the NEGATION of the entailment>"} (unsat \
means the entailment holds).
  Worked example — claim "every verified run is trusted, and run R is \
verified, so run R is trusted":
  {"text": "every verified run is trusted, and run R is verified, so run R \
is trusted", "kind": "logical_entailment", "payload": {"smtlib": \
"(declare-sort U 0)\\n(declare-fun verified (U) Bool)\\n(declare-fun \
trusted (U) Bool)\\n(declare-const R U)\\n(assert (forall ((x U)) (=> \
(verified x) (trusted x))))\\n(assert (verified R))\\n(assert (not \
(trusted R)))\\n(check-sat)"}}

RULE 3 — LEAN-PROVABLE MATH STATEMENTS (theorem-shaped facts provable in \
Lean 4, e.g. "1 + 1 = 2 over the naturals") -> kind "lean_theorem" with \
payload {"theorem": "<Lean 4 theorem statement>", "proof": "<Lean 4 proof \
term / tactic block>"}.
  Worked example — claim "1 + 1 = 2 holds over the naturals":
  {"text": "1 + 1 = 2 holds over the naturals", "kind": "lean_theorem", \
"payload": {"theorem": "theorem one_add_one : (1 : Nat) + 1 = 2", "proof": \
":= by rfl"}}

RULE 4 — CODE-PROPERTY CLAIMS (a claim about how a function behaves, e.g. \
"reverse is its own inverse") -> kind "code_property" with payload \
{"function_source": "<Python def(s)>", "property_body": "<a single assert \
over the function output>", "arg_names": "<comma-separated arg names>", \
"strategy_call": "<Hypothesis st.* expression>"}. Optionally add \
"strategy_source" for helper strategies.
  Worked example — claim "doubling then halving returns the input":
  {"text": "doubling then halving returns the input", "kind": \
"code_property", "payload": {"function_source": "def roundtrip(x):\\n    \
return (x * 2) // 2", "property_body": "assert roundtrip(x) == x", \
"arg_names": "x", "strategy_call": "st.integers()"}}

RULE 5 — Everything else keeps its plain kind:
- "citation" with payload {} for a pure doc-content claim (a value, name, or \
fact quoted from a passage with NO numeric relation or deductive step \
asserted on top of it).
- "prose" with payload {} for an opinion, a summary, or anything not \
machine-checkable.

Other verifier-backed kinds you MAY use when the claim fits exactly:

- "algebraic"  -> {"expression": "lhs - (rhs)"}  (a SYMBOLIC equality, e.g. \
"(x + 1)**2 - (x**2 + 2*x + 1)")
- "integral"   -> {"expression": "<integrand>", "symbol": "<var>", \
"claimed_result": "<claimed antiderivative>"}
- "derivative" -> {"expression": "<function>", "symbol": "<var>", \
"claimed_result": "<claimed derivative>"}
- "solve"      -> {"expression": "<equation set to 0>", "symbol": "<var>", \
"claimed_result": "<claimed solution>"}
- "sat_unsat"  -> {"smtlib": "<SMT-LIB2 script>", "claimed_sat": true|false}

Use Python/SymPy syntax for math expressions (** for power, * for \
multiplication). Choose the single most specific kind for each claim. When \
unsure, use "prose"."""

#: Stage-2 user-message template. ``{claims}`` is the JSON array of stage-1
#: claim strings, ``json.dumps``-serialized by ``body._type_claims``.
EXTRACT_STAGE2_USER_TEMPLATE = """Claim strings to type (JSON array):

{claims}

Return the JSON array of {{text, kind, payload}} objects now, most \
load-bearing first."""
