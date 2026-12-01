-- 032_model_capabilities_backfill.sql
--
-- Data backfill (no schema change): populate `models.capabilities` for the
-- common SERVED aliases that were registered with an empty `{}` array.
--
-- Why: `lab.platform.model_select` gates candidates on advertised capabilities,
-- but `models.capabilities` is sparse + inconsistent on the live box — most
-- served locals (qwen3-8b, qwen3-coder-30b, llama3.1-8b-q4, ...) carry `{}`, and
-- the cloud rows that ARE tagged disagree on vocabulary (`deepseek-v4-pro-cloud`
-- = {chat,tools,reasoning} vs `gpt-oss-120b-cloud` = {tool_call,reasoning,json};
-- `tools` != `tool_call`). The selector canonicalises synonyms at read time, but
-- an empty array carries no signal at all — every untagged model routed as
-- "capability unconfirmed". This backfill gives the workhorse routes real,
-- canonical capability tags so selection has signal.
--
-- Capabilities are derived from the model family / the litellm serving config,
-- NOT measured: coder families get {tool_call,code,json}; general instruct/MoE
-- families that support function calling get {tool_call,reasoning,json}; the
-- Gemma multimodal families get {vision,json}. This is metadata provenance, not
-- an eval result — quality remains the verified-eval axis.
--
-- Idempotent: each statement sets an exact array by exact `litellm_id`, so
-- re-applying (via `just db-migrate`) is a no-op. Rows absent from the live DB
-- are simply not updated. Applied live to `lab` on 2026-07-22.

-- Canonical vocabulary used below: tool_call | code | reasoning | json | vision.

-- --- Local general / instruct / MoE (function-calling capable) --------------
UPDATE models SET capabilities = '{tool_call,reasoning,json}'
  WHERE litellm_id IN ('qwen3-14b-q4', 'qwen3-8b', 'qwen3-4b', 'gpt-oss-20b-ollama');

UPDATE models SET capabilities = '{tool_call,json}'
  WHERE litellm_id IN ('llama3.1-8b-q4', 'llama3.1-8b', 'granite4-tiny-h',
                       'qwen3-4b-ft-toolcall-q4-latest');

UPDATE models SET capabilities = '{reasoning,json}'
  WHERE litellm_id IN ('phi4');

-- --- Local coder families (code + tool_call) --------------------------------
UPDATE models SET capabilities = '{tool_call,code,json}'
  WHERE litellm_id IN ('qwen3-coder-30b', 'qwen2.5-coder-32b-q4_k_m', 'devstral-24b');

-- --- Local multimodal (Gemma) -----------------------------------------------
UPDATE models SET capabilities = '{vision,json}'
  WHERE litellm_id IN ('gemma3-12b-q4', 'gemma4-12b');

-- --- Cloud rows: enrich empties + normalise inconsistent vocabulary ---------
UPDATE models SET capabilities = '{tool_call,code,reasoning,json}'
  WHERE litellm_id IN ('glm-5.1-cloud', 'glm-5.2-cloud');

UPDATE models SET capabilities = '{tool_call,code,reasoning}'
  WHERE litellm_id IN ('kimi-k2.7-code-cloud');

-- {chat,tools,coding} -> canonical {tool_call,code,reasoning,json}
UPDATE models SET capabilities = '{tool_call,code,reasoning,json}'
  WHERE litellm_id IN ('kimi-k2.6-cloud');

-- {chat,tools,reasoning} -> canonical {tool_call,reasoning,json}
UPDATE models SET capabilities = '{tool_call,reasoning,json}'
  WHERE litellm_id IN ('deepseek-v4-pro-cloud');
