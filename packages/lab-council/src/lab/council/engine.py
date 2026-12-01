"""Consult engine: advise / critique / panel / delegate (R8-R10, design §6).

Flow per consult:

1. Resolve model(s) via :func:`registry.resolve` (unless ``model_override``).
2. Emit ``consult.start``; open a labjobs :class:`Job` with a per-member bar
   (R14 — cloud/panel calls exceed ~2s).
3. Call LiteLLM through :mod:`lab.council.litellm` — one call for
   advise/critique/delegate, N concurrent calls + a synthesis pass for panel.
4. Panel members degrade gracefully: survivors returned, failures recorded
   in the result and the ``consult.end`` payload (R10).
5. Persist a ``consultations`` row (direct + unconditional) and the events;
   emit ``consult.end``.
6. Return the answer + the consultation id (the CLI puts the id on stderr).
"""

from __future__ import annotations

import concurrent.futures
import contextlib
import socket
import uuid
from datetime import date

from pydantic import BaseModel, Field

from lab.council import litellm as council_litellm
from lab.council.bus import Bus, emit_event
from lab.council.ledger import queries
from lab.council.registry import (
    Mode,
    ModelCard,
    Registry,
    RegistryError,
    ResolveFilters,
    default_registry_path,
    load_registry,
    resolve,
)
from lab.council.schema import Event

# labjobs is a soft dependency: silent no-op when the TUI is down (R14).
from lab.platform.labjobs import Job

DEFAULT_PANEL_N = 3


class MemberResult(BaseModel):
    """One panel member (or single-model) answer."""

    model_id: str
    litellm_route: str
    ok: bool
    text: str = ""
    error: str | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost_usd: float | None = None
    cost_is_estimate: bool = False
    latency_ms: int | None = None
    finish_reason: str | None = None


class ConsultResult(BaseModel):
    """The engine's return value (design §6)."""

    consultation_id: uuid.UUID
    mode: str
    tag: str
    model_ids: list[str]
    answer: str
    members: list[MemberResult] = Field(default_factory=list)
    failed_members: list[str] = Field(default_factory=list)
    synthesis: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    cost_is_estimate: bool = False
    latency_ms: int = 0
    ok: bool = True


# --- prompt shaping per mode ---

_SYSTEM = {
    "advise": (
        "You are an advisory model on a council. Give a concise, well-reasoned "
        "answer the caller can weigh against their own judgment. Advisory only — "
        "the caller decides."
    ),
    "critique": (
        "You are a rigorous critic on a council. The caller gives you an artifact. "
        "Find concrete problems, risks, and specific improvements. Be direct and "
        "prioritize the highest-impact issues first."
    ),
    "delegate": (
        "You are executing a self-contained task delegated by the caller. Your "
        "output is the work product — return it complete and ready to use, with no "
        "preamble."
    ),
    "panel": (
        "You are one member of a model council answering independently. Give your "
        "best concise, well-reasoned answer; a synthesizer will reconcile the panel."
    ),
}

_SYNTHESIS_SYSTEM = (
    "You are the synthesizer for a model council. You receive several members' "
    "answers to the same question. Produce: (1) points of agreement, (2) points of "
    "disagreement, (3) a single recommendation with its rationale. Be concise."
)


def _messages(mode: str, task: str) -> list[dict[str, str]]:
    system = _SYSTEM.get(mode, _SYSTEM["advise"])
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": task},
    ]


def _synthesis_messages(task: str, members: list[MemberResult]) -> list[dict[str, str]]:
    parts = [f"Original question:\n{task}\n"]
    for i, m in enumerate(members, 1):
        if m.ok:
            parts.append(f"--- Member {i} ({m.model_id}) ---\n{m.text}\n")
    joined = "\n".join(parts)
    return [
        {"role": "system", "content": _SYNTHESIS_SYSTEM},
        {"role": "user", "content": joined},
    ]


def _member_cost(
    card: ModelCard, tokens_in: int | None, tokens_out: int | None, proxy_cost: float | None
) -> tuple[float | None, bool]:
    """Prefer the real proxy-reported cost; otherwise estimate from the card's
    own per-Mtok rates and carry the card's ``cost_is_estimate`` flag (F-026).

    LiteLLM's completion *body* often omits cost (it rides in the
    ``x-litellm-response-cost`` header, which ``lab_completion`` does not
    expose), so a zero/absent body cost falls back to the card estimate.
    """
    if proxy_cost is not None and proxy_cost > 0:
        return proxy_cost, False
    rate_in = card.cost_per_mtok_in or 0.0
    rate_out = card.cost_per_mtok_out or 0.0
    est = (tokens_in or 0) * rate_in / 1e6 + (tokens_out or 0) * rate_out / 1e6
    return est, card.cost_is_estimate


def _call_member(card: ModelCard, task: str, mode: str, tag: str, max_tokens: int) -> MemberResult:
    route = card.litellm_route or card.id
    try:
        res = council_litellm.council_completion(
            model=route,
            messages=_messages(mode, task),
            mode=mode,
            tag=tag,
            max_tokens=max_tokens,
        )
        cost, is_estimate = _member_cost(card, res.tokens_in, res.tokens_out, res.cost_usd)
        return MemberResult(
            model_id=card.id,
            litellm_route=route,
            ok=True,
            text=res.text,
            tokens_in=res.tokens_in,
            tokens_out=res.tokens_out,
            cost_usd=cost,
            cost_is_estimate=is_estimate,
            latency_ms=res.latency_ms,
            finish_reason=res.finish_reason,
        )
    except Exception as exc:  # graceful degradation (R10)
        return MemberResult(
            model_id=card.id, litellm_route=route, ok=False, error=_error_detail(exc)
        )


def _error_detail(exc: Exception) -> str:
    """Error text for a failed member, including the proxy response body when
    present — a bare httpx status line can't distinguish budget-exceeded from
    rate-limit (both 429 at the LiteLLM seam, R17)."""
    detail = str(exc)
    body = getattr(getattr(exc, "response", None), "text", None)
    if body:
        detail = f"{detail} | body: {body}"
    return detail[:500]


def _resolve_cards(
    registry: Registry,
    *,
    mode: Mode,
    tag: str,
    model_override: str | None,
    filters: ResolveFilters | None,
    panel_n: int,
) -> list[ModelCard]:
    if model_override:
        card = registry.by_id(model_override)
        if card is None:
            raise RegistryError(f"--model {model_override!r} is not a registered card id")
        if not card.is_routable:
            raise RegistryError(f"card {model_override!r} is not routable (baseline/retired)")
        return [card]
    return resolve(registry, tag=tag, mode=mode, filters=filters, panel_n=panel_n)


def _default_session_id() -> str:
    import os

    env = os.environ.get("CLAUDE_SESSION_ID")
    if env:
        return env
    return f"cli-{socket.gethostname()}-{date.today().isoformat()}"


def consult(
    *,
    mode: Mode,
    task: str,
    tag: str,
    model_override: str | None = None,
    max_tokens: int = 4096,
    panel_n: int = DEFAULT_PANEL_N,
    filters: ResolveFilters | None = None,
    session_id: str | None = None,
    parent_id: str | None = None,
    registry: Registry | None = None,
    bus: Bus | None = None,
    persist: bool = True,
) -> ConsultResult:
    """Run one consult end-to-end (design §6).

    ``persist=True`` writes the ledger directly and unconditionally (R24);
    the bus is best-effort. Set ``persist=False`` only in tests that don't
    have Postgres.
    """
    if mode == "panel" and panel_n < 1:
        # A zero/negative panel resolves to zero member cards, which blows up
        # deep inside as an opaque `ThreadPoolExecutor(max_workers=0)`
        # ValueError. Fail fast with an actionable message instead.
        raise ValueError(
            f"panel mode needs at least 1 member; got -n {panel_n}. "
            "Pass -n >= 1 (a one-member panel degenerates to advise)."
        )
    reg = registry or load_registry(default_registry_path())
    cards = _resolve_cards(
        reg,
        mode=mode,
        tag=tag,
        model_override=model_override,
        filters=filters,
        panel_n=panel_n,
    )
    consultation_id = uuid.uuid4()
    sid = session_id or _default_session_id()
    bus = bus or Bus()
    model_ids = [c.id for c in cards]

    start_evt = emit_event(
        "consult.start",
        session_id=sid,
        parent_id=parent_id,
        payload={
            "consultation_id": str(consultation_id),
            "mode": mode,
            "tag": tag,
            "model_ids": model_ids,
        },
        bus=bus,
    )
    if persist:
        _safe_insert_event(start_evt)

    is_panel = mode == "panel"
    n_calls = len(cards) + (1 if is_panel else 0)

    members: list[MemberResult] = []
    synthesis_text: str | None = None

    with Job.submit(
        title=f"council {mode}:{tag}",
        kind="agent-run",
        description=(
            f"Council consult in {mode} mode on tag {tag!r}: {n_calls} LiteLLM call(s) across "
            f"panel members {', '.join(model_ids)}"
            + (", then a synthesis call over the surviving members." if is_panel else ".")
        ),
        links={"consultation_id": str(consultation_id), "session": sid},
    ) as job:
        bar = job.bar("calls", total=max(1, n_calls))
        done = 0
        if is_panel:
            with concurrent.futures.ThreadPoolExecutor(max_workers=len(cards)) as pool:
                futs = {pool.submit(_call_member, c, task, mode, tag, max_tokens): c for c in cards}
                for fut in concurrent.futures.as_completed(futs):
                    members.append(fut.result())
                    done += 1
                    bar.update(done, message=futs[fut].id)
            # deterministic order for output
            order = {c.id: i for i, c in enumerate(cards)}
            members.sort(key=lambda m: order.get(m.model_id, 0))
            survivors = [m for m in members if m.ok]
            if survivors:
                synth_card = reg.by_id(reg.panel_synthesizer)
                synth_route = (
                    synth_card.litellm_route if synth_card and synth_card.litellm_route else None
                )
                if synth_route:
                    try:
                        synth = council_litellm.council_completion(
                            model=synth_route,
                            messages=_synthesis_messages(task, survivors),
                            mode=mode,
                            tag=tag,
                            max_tokens=max_tokens,
                        )
                        synthesis_text = synth.text
                    except Exception as exc:
                        synthesis_text = f"(synthesis failed: {exc})"
            done += 1
            bar.update(done, message="synthesis")
        else:
            member = _call_member(cards[0], task, mode, tag, max_tokens)
            members.append(member)
            done += 1
            bar.update(done, message=cards[0].id)

    failed = [m.model_id for m in members if not m.ok]
    ok = any(m.ok for m in members)
    tokens_in = sum(m.tokens_in or 0 for m in members)
    tokens_out = sum(m.tokens_out or 0 for m in members)
    cost = sum(m.cost_usd or 0.0 for m in members)
    cost_is_estimate = any(m.cost_is_estimate for m in members)
    latency = max((m.latency_ms or 0 for m in members), default=0)

    if is_panel:
        answer = synthesis_text or _first_survivor_text(members)
    else:
        answer = members[0].text if members and members[0].ok else ""

    result = ConsultResult(
        consultation_id=consultation_id,
        mode=mode,
        tag=tag,
        model_ids=model_ids,
        answer=answer,
        members=members,
        failed_members=failed,
        synthesis=synthesis_text,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost_usd=cost,
        cost_is_estimate=cost_is_estimate,
        latency_ms=latency,
        ok=ok,
    )

    if persist:
        queries.insert_consultation(
            consultation_id=consultation_id,
            session_id=sid,
            parent_id=parent_id,
            mode=mode,
            tag=tag,
            model_ids=model_ids,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost,
            latency_ms=latency,
            ok=ok,
        )

    end_evt = emit_event(
        "consult.end",
        session_id=sid,
        parent_id=parent_id,
        payload={
            "consultation_id": str(consultation_id),
            "model_ids": model_ids,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "cost_usd": cost,
            "cost_is_estimate": cost_is_estimate,
            "latency_ms": latency,
            "ok": ok,
            "failed_members": failed,
        },
        bus=bus,
    )
    if persist:
        _safe_insert_event(end_evt)

    return result


def _first_survivor_text(members: list[MemberResult]) -> str:
    for m in members:
        if m.ok:
            return m.text
    return ""


def _safe_insert_event(event: Event) -> None:
    """Persist an event to the durable mirror; never fail the consult on it."""
    with contextlib.suppress(Exception):
        queries.insert_event(event)
