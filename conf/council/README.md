# council registry — curation process (R6)

`registry.yaml` is the hand-curated model-card registry that answers "which
model for this task?". It is version-controlled, pydantic-validated at
startup, and cross-checked against the LiteLLM config by
`council models --validate`. There is **no automated refresh** in v1 (NG3);
curation is manual on a documented cadence.

## Cadence

Review roughly **monthly**, or whenever a routed model is retired/replaced
on the box. The registry is the routing table; the outcome ledger
(`council log`, hit-rate view) is the empirical judgment on it — let the
ledger tell you which cards are earning their place.

## Card schema (R2, R3)

Each card carries:

- `id` — stable slug (also the ledger key; do not rename a live card).
- `litellm_route` — the exact `model_name` in
  `conf/serving/litellm-config.yaml` (null only for the baseline row).
- `provider` — `ollama-local` | `ollama-cloud` | `llama-swap` | `openrouter`
  | `anthropic`.
- `cost_per_mtok_in` / `cost_per_mtok_out` (USD) + `cost_is_estimate`.
  Ollama-cloud billing is per-quota, not per-token (F-026), so cloud cards
  set `cost_is_estimate: true` with the `$0.20/$0.80` per-Mtok proxy that
  matches the `litellm-config.yaml` `model_info` rates. Local cards are `0/0`
  with `cost_is_estimate: false`.
- `context_window` (tokens), `latency_class` (`fast`|`medium`|`slow`).
- `routing_tags` — a subset of `routing_vocab` at the top of the file.
- `strengths` — **one or more**, each `{claim, benchmark, score, source_url,
  as_of}`. Every field is required: a strength with no benchmark evidence
  fails validation (R3, the guard against vibes-based routing).

## Admission criterion (capability advantage only, R5a)

A card is admitted **only** for an evidenced capability advantage over the
`claude-baseline` row — measurable outperformance in a domain, a capability
Claude lacks natively (native agent swarms, ~1M-token context), or distinct
panel-diversity value. **Cost-only / "cheaper-but-weaker downgrade"
justifications are disallowed.** Bulk, mechanical, and cheap work is owned by
Claude Code's own **Haiku/Sonnet subagent tiers** (the Agent tool's model
param) and is out of council's scope — council must not duplicate that lane.
A card whose only rationale is price fails review.

This is why the v1 active set is exactly **kimi-k2.6** (native agent swarms),
**glm-5.2** (~1M context + panel diversity), and **deepseek-v4-pro**
(competition math/reasoning) — each with a benchmark-cited edge over the
baseline. The former `qwen3-coder-480b` (bulk cloud coding) and
`qwen3-coder-30b-local` (cheap local) cards are **retired** for exactly this
reason: their case was bulk/cost, which is Claude-native work. The
`bulk-code` and `cheap-local` entries remain in `routing_vocab` **only** so
those retired cards still validate for historical ledger joins; no active
card carries them.

## Adding a card

1. Establish the **advantage over `claude-baseline`** (above) — a cost-only
   case is rejected at this step.
2. Source a **benchmark number** with a URL and an `as_of` date substantiating
   that advantage (a claim without evidence will fail `--validate`).
3. Pick a `litellm_route` that already exists in
   `conf/serving/litellm-config.yaml` (add the LiteLLM row first if needed —
   that file is owned by the LiteLLM wiring, not this registry).
4. Add the card here; keep `routing_tags` within `routing_vocab`.
5. Run `council models --validate` — it re-runs the schema + evidence checks
   and confirms the `litellm_route` resolves to a real `model_name`.

## Retiring a card

Set `status: retired` on the card. It stays in the file (so historical
ledger joins by `id` still resolve) but is never routed to. Do **not** delete
a card that has ledger history.

## Routing policy (R4)

Resolution is deterministic and inspectable (`council models --tag <tag>`):

- `advise` / `delegate` — cheapest card whose `routing_tags` contains the
  tag and that passes any `--max-cost` / `--min-context` filters.
- `critique` — strongest card for the tag, ranked by the per-tag priority
  list in `registry.py` (`TAG_STRENGTH_ORDER`), tie-broken by evidence
  recency.
- `panel` — a diverse set (distinct providers/families) of size N (default
  3), plus the synthesizer.

The `claude-baseline` row is always available for scoring but is never
routed to — it represents "what the caller would have done alone".

## Panel synthesizer (OPEN-6)

The top-level `panel_synthesizer` (default `kimi-k2.6`) runs the panel
synthesis pass. Override per call with `council consult ... --synthesizer
<card-id>`. The **contamination-averse** alternative is to synthesize with
the caller's own model (`--synthesizer claude-baseline`) so a weaker model's
framing never overrides the caller's stronger judgment (aligns R33/NG5);
this is a supported choice, traded off against cost.

## Cloud routing & spend

Ollama cloud is the only active cloud route in v1 (R18); every cloud card
resolves to an Ollama-cloud LiteLLM row (the signed-in local daemon proxies
`:cloud` tags). OpenRouter is pre-wired but dormant — no card points at it
until payment is set up (R16). A signed-in Ollama account with a working
cloud key on the local daemon is a required prerequisite.

Spend is capped **in LiteLLM**, not in council (R17). council calls route
through a dedicated budgeted virtual key: set `COUNCIL_LITELLM_KEY` in the
environment (provisioned in `/data/lab/code/.env` — alias `council`, daily
budget with per-model rpm/tpm) so council spend is attributed to its own
key. When unset, council falls back to `LAB_LITELLM_KEY`. A budget breach
fails at the proxy and council surfaces the error verbatim.

## Environment

- `COUNCIL_LITELLM_KEY` — council's budgeted LiteLLM virtual key (spend
  attribution). Falls back to `LAB_LITELLM_KEY` when unset.
- `COUNCIL_PG_DSN` — Postgres DSN for the ledger (default
  `postgresql://m@/m`).
- `COUNCIL_REDIS_URL` — Valkey/Redis URL for the bus (falls back to
  `LABJOBS_REDIS_URL`, then `redis://127.0.0.1:6379/0`).
- `COUNCIL_REGISTRY` — override path to this file.
- `CLAUDE_SESSION_ID` — correlation session id; when unset the CLI derives
  `cli-<hostname>-<date>`.
