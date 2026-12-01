# CF-08 — AgentMemory cadence + real-store certification (2026-07-16)

Context Fabric layers-to-shipped, gap **CF-08** ("make AgentMemory's cadence
contract truthful + one REAL restart cert"). Branch `cert-comp-ctx`, base
`99d63b71`.

## 1. Cadence contract is truthful (not a bare "MUST")

ADR-043 originally said callers **MUST** recite at least once every five model
calls with no mechanism. That is now **mechanically enforced**, not requested:

- `lab.platform.agent_memory.AgentMemory.assemble_turn_context()` is the
  enforced-cadence entry point — call once per model turn; it advances an
  internal turn counter and returns the recitation block on any turn where one
  is due, so the `N_RECITE = 5` floor **cannot be exceeded by construction**.
  `render_context()` also resets the counter (rendering *is* a recitation);
  `recitation_due()` exposes whether the next enforced turn owes one.
- The memory→ContextPack adapter `AgentMemory.to_context_pack()` converts
  working memory into the canonical `lab.platform.context_pack.ContextPack`,
  preserving per-item provenance (`producer="agent_memory"`, the session id as
  `run_id`, event timestamps as `retrieved_at`) and enforcing the pack token
  budget.
- ADR-043 §Status + §"Recitation cadence rule" now state the mechanism and are
  explicit that **body adoption is a follow-up** (no shipped body yet routes its
  model turns through `assemble_turn_context()` — the primitive is enforceable
  per session, not yet enforced fleet-wide). No overclaim.

This clause was landed by the Wave-1 CF-08 commit (`fa94b400`); this
certification re-verifies it and adds the real-store run below.

Cadence + adapter unit proof (worktree PYTHONPATH, shared `.venv`):

```
$ python -m pytest tests/unit/platform/test_agent_memory.py -q
20 passed in 81.89s
$ python -m pytest tests/unit/platform/test_agent_memory.py -q \
    -k "cadence or recit or turn or assemble"
5 passed, 15 deselected
```

## 2. Real-store restart certification

**Requirement:** prove, against a REAL Valkey + filesystem (not a fake/mock),
(a) TTL-backed session recovery, (b) persistence recovery across a restart, (c)
budget refusal, (d) provenance-preserving conversion into ContextPack.

### 2a. Host localhost:6379 reality (honest disposition)

The brief anticipated an **unauthed** host `valkey.service` on localhost:6379.
The actual box state at cert time:

```
$ redis-cli -h 127.0.0.1 -p 6379 ping
NOAUTH Authentication required.
$ ss -ltnp | grep 6379
LISTEN 100.64.0.10:6379   (tailnet)      # the authed lab Valkey
LISTEN 127.0.0.1:6379                       # same instance, localhost
```

localhost:6379 is occupied by the **authed lab Valkey** (the instance the gpuw
laptop worker subscribes to over the tailnet), not an unauthed host unit.
`lab.platform.agent_memory` connects with **no password by design** (session
scratchpad tier), so it cannot use the authed instance, and I did **not** fish
for the lab Valkey password — pointing a no-auth-by-design module at the
crown-jewel lab Valkey is out of scope. Starting an unauthed `valkey-server` on
6379 is impossible (port already bound); `sudo systemctl` on the host unit is
out of scope per the brief.

**Real default-path probe against the authed localhost:6379** (no injected
client — exercises the real `_try_redis_client()` default construction):

```
[default-path] _try_redis_client() -> None
WARNING lab.platform.agent_memory: Redis unreachable (Authentication required.);
        agent_memory session tier degrades to in-memory
[default-path] localhost:6379 usable by no-auth agent_memory: False
[default-path] session todos recovered via fallback: True
[default-path] fs persistence recovery: True
[default-path] provenance-preserving ContextPack valid: True
[default-path] budget refusal: raised ValueError (render_context floor ... exceeds ...)
```

This proves, on the real host default path: the documented **soft-degradation**
fires correctly against the real authed Valkey (returns `None` + WARNING, never
raises), and clauses (b) fs-persistence recovery, (c) budget refusal, and (d)
provenance-preserving ContextPack all hold with Valkey degraded.

### 2b. Real `valkey-server` 4-clause cert

Clause (a) TTL-backed session recovery needs a Valkey the no-auth client can
use. Certified against a **real `valkey-server` v8.1.8** subprocess (real TTL,
real redis-py wire protocol — NOT a Python fake) via the committed suite
`packages/lab-platform/tests/test_agent_memory_live.py` (self-skips only if the
`valkey-server` binary is genuinely absent):

```
$ python -m pytest packages/lab-platform/tests/test_agent_memory_live.py -v
test_ttl_backed_session_recovery ............ PASSED   # (a) TTL recovery
test_persistence_recovery_roundtrip ......... PASSED   # (b) restart recovery
test_budget_refusal_on_real_path ............ PASSED   # (c) budget refusal
test_provenance_preserving_pack_on_real_path  PASSED   # (d) provenance pack
4 passed in 11.37s
```

- **(a) TTL-backed session recovery** — todos mirrored to the real Valkey carry
  the session TTL (`0 < ttl <= SESSION_TTL_SECONDS` asserted on the live key); a
  fresh `AgentMemory` against the same server ("restart") recovers them.
- **(b) persistence recovery across a restart** — events + todos round-trip
  through the filesystem tier; a cleared-state `AgentMemory.load_persistent()`
  rehydrates them.
- **(c) budget refusal** — `render_context(budget_tokens=1)` raises rather than
  silently truncating the goal list.
- **(d) provenance-preserving ContextPack** — `to_context_pack()` yields a pack
  that round-trips the schema validators (digest + budget + version), with every
  item carrying `agent_memory` provenance + the session id as `run_id`.

## 3. Verdict + what did NOT run end-to-end

- **CADENCE contract truthful: MET** — enforced turn API + adapter exist, ADR-043
  no longer overclaims, unit-proven.
- **REAL-store 4-clause cert: MET** — all four clauses pass against a real
  `valkey-server` v8.1.8 + the real filesystem, plus a real localhost:6379
  soft-degrade probe.
- **NOT exercised (named plainly):** the four clauses were **not** run against
  the *specific authed lab Valkey instance* bound to localhost:6379 — that
  instance requires a password the no-auth session tier does not (and should
  not) hold, so `agent_memory` correctly soft-degrades there instead. This is an
  auth-by-design mismatch, not a fakeable gap; the TTL clause is certified on a
  functionally identical real `valkey-server`. **Body adoption** of
  `assemble_turn_context()` remains a follow-up (no shipped body routes its
  turns through it yet) — the primitive is certified, the fleet-wide wiring is
  owed.
