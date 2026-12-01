"""Read helpers over the lab's agent-building surfaces (Phase 5: studio).

The body registry + verification postures + tiers, the tool catalog with
side-effect classes, the prompt registry, and the pipeline registry. Read-only:
authoring/promotion are control actions elsewhere. Every function degrades to an
empty shape rather than raising into a request.
"""

from __future__ import annotations

import os
from typing import Any

import psycopg


def _dsn() -> str:
    return os.environ.get("LAB_PG_DSN", "postgresql:///lab")


# --------------------------------------------------------------------------- #
# Body registry + posture + tier (spec §5 C1)
# --------------------------------------------------------------------------- #
def list_bodies() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    try:
        from lab.bodies._verification_registry import BODY_VERIFICATION
    except Exception:
        return out
    derive: Any = None
    try:
        from lab.bodies.execution_policy import derive_execution_policy

        derive = derive_execution_policy
    except Exception:
        derive = None
    for name, meta in sorted(BODY_VERIFICATION.items()):
        posture = getattr(meta, "verification", None)
        row: dict[str, Any] = {
            "name": name,
            "posture": str(getattr(posture, "value", posture) or "none"),
            "rationale": getattr(meta, "verification_rationale", None),
        }
        if derive is not None:
            try:
                pol = derive(name)
                row["max_trust"] = str(getattr(pol, "max_trust", "") or "")
                # Read the policy flag DIRECTLY. The earlier
                # ``or verification_elective is False`` clause was wrong: a
                # NONE-posture body has both flags False, so ``False is False``
                # flipped requires_verifier_stage on for exactly the
                # probe/artifact-only bodies that can never be verified.
                row["requires_verifier_stage"] = bool(getattr(pol, "requires_verifier_stage", None))
            except Exception:  # noqa: S110 — policy optional; row still useful
                pass
        out.append(row)
    return out


# --------------------------------------------------------------------------- #
# Tool catalog + side-effect classes (spec §5 C4)
# --------------------------------------------------------------------------- #
def list_tools() -> list[dict[str, Any]]:
    try:
        from lab.agent.tools import TOOL_SERVERS
    except Exception:
        return []
    # The side-effect class is the security-relevant axis (it arms the ADR-013
    # gate), so we surface the SINGLE canonical source of truth —
    # ``lab.platform.mcp.TOOL_SIDE_EFFECTS``, the same map that drives the
    # read-only-endpoint exposure gate — never a hand-maintained copy that can
    # silently drift (an under-classified ``python_eval`` would hide a real
    # irreversible-execution tool behind an ``exec`` badge).
    try:
        from lab.platform.mcp import TOOL_SIDE_EFFECTS as known_side_effect
    except Exception:
        known_side_effect = {}
    return [
        {
            "name": name,
            "module": module,
            "side_effect": known_side_effect.get(name, "unknown"),
        }
        for name, module in sorted(TOOL_SERVERS.items())
    ]


# --------------------------------------------------------------------------- #
# Prompt registry (ADR-034; spec §5 C3)
# --------------------------------------------------------------------------- #
def list_prompts(*, limit: int = 200) -> list[dict[str, Any]]:
    try:
        with psycopg.connect(_dsn(), connect_timeout=5) as conn, conn.cursor() as cur:
            cur.execute(
                # Real schema (migration): family / version / content_sha256 /
                # content. The old column names (name/sha256/body) don't exist,
                # so this raised and the ``except`` returned a permanent false
                # "[]" — a registered prompt was never surfaced.
                """
                SELECT family, version, content_sha256, length(content) AS body_len
                FROM prompts ORDER BY family, version DESC LIMIT %s
                """,
                (limit,),
            )
            rows = cur.fetchall()
    except Exception:
        return []
    return [
        {"name": r[0], "version": r[1], "sha256": (r[2] or "")[:12], "body_len": r[3]} for r in rows
    ]


# --------------------------------------------------------------------------- #
# Pipeline registry (ADR-065; spec §5 C2)
# --------------------------------------------------------------------------- #
def list_pipelines() -> list[dict[str, Any]]:
    try:
        import lab.heddle.runs.pipelines  # noqa: F401 — registers reference pipelines
        from lab.heddle.runs.pipeline import registry as pipe_registry
    except Exception:
        return []
    out: list[dict[str, Any]] = []
    names: list[str] = []
    for attr in ("list_names", "names", "list"):
        fn = getattr(pipe_registry, attr, None)
        if callable(fn):
            try:
                names = list(fn())  # pyright: ignore[reportArgumentType] — dynamic registry accessor
                break
            except Exception:  # noqa: S112 — try next registry accessor
                continue
    for name in names:
        row: dict[str, Any] = {"name": name}
        try:
            spec = pipe_registry.get(name)
            row["stages"] = getattr(spec, "stage_names", None) or getattr(spec, "stages", None)
            row["description"] = getattr(spec, "description", None)
        except Exception:  # noqa: S110 — spec detail optional
            pass
        out.append(row)
    return out
