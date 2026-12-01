"""Architect body tools (EXP-028).

All read-only: filesystem reads of ADR/EXP markdown, filesystem scan of
the existing-bodies inventory, SQL SELECT against system catalogs for
schema. No write tool is registered, so H1 (read-only authority) holds
by construction.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import psycopg

from lab.bodies._common import code_root, frontmatter_title
from lab.core.settings import get_settings
from lab.platform.agent_runtime import Tool

_CODE_ROOT = code_root()

#: Identifiers in this body — EXP / ADR / doc_id slugs — are restricted to a
#: safe alphabet so any user-supplied value can't escape its argument boundary
#: when used to build a glob pattern.
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-.]*$")


def _validate_id(value: str) -> tuple[bool, str]:
    if not isinstance(value, str) or not value:
        return False, "value required"
    if not _ID_RE.match(value):
        return False, "id must match [A-Za-z0-9][A-Za-z0-9_\\-.]*"
    return True, ""


def _frontmatter_title(text: str) -> str:
    """Compatibility shim for the architect's historical private helper."""
    return frontmatter_title(text)


# ---------------------------------------------------------------------------
# 1. read_adr
# ---------------------------------------------------------------------------


def read_adr(slug: str = "") -> dict[str, Any]:
    """Read an ADR markdown by `slug` (e.g. "ADR-014" or "ADR-014-composition")."""
    ok, msg = _validate_id(slug)
    if not ok:
        return {"ok": False, "error": msg}
    adr_dir = _CODE_ROOT / "docs" / "adr"
    if not adr_dir.exists():
        return {"ok": False, "error": f"adr dir not found: {adr_dir}"}
    target = None
    for p in sorted(adr_dir.glob("*.md")):
        if slug.lower() in p.stem.lower():
            target = p
            break
    if target is None:
        return {"ok": False, "error": f"no ADR matching {slug!r}"}
    body = target.read_text(encoding="utf-8")
    return {
        "ok": True,
        "path": str(target.relative_to(_CODE_ROOT)),
        "title": _frontmatter_title(body),
        "markdown": body[:6000],
    }


# ---------------------------------------------------------------------------
# 2. list_recent_exps
# ---------------------------------------------------------------------------


def list_recent_exps(n: int = 10) -> dict[str, Any]:
    """The N most recent EXP-NNN docs (by file mtime). Returns slug + title +
    status frontmatter so the architect knows what numbers are used and what
    style the lab is using currently."""
    exp_dir = _CODE_ROOT / "docs" / "exp"
    if not exp_dir.exists():
        return {"ok": False, "error": f"exp dir not found: {exp_dir}"}
    rows: list[tuple[float, Path]] = []
    for p in exp_dir.glob("EXP-*.md"):
        try:
            rows.append((p.stat().st_mtime, p))
        except OSError:
            continue
    rows.sort(reverse=True)
    out: list[dict[str, Any]] = []
    for _mtime, p in rows[: max(1, int(n))]:
        body = ""
        try:
            body = p.read_text(encoding="utf-8")
        except OSError:
            continue
        out.append(
            {
                "slug": p.stem,
                "title": _frontmatter_title(body)[:120],
                "status_frontmatter": _extract_frontmatter_field(body, "status") or "unknown",
            }
        )
    return {"ok": True, "experiments": out}


def _extract_frontmatter_field(text: str, name: str) -> str | None:
    if not text.startswith("---"):
        return None
    parts = text.split("---", 2)
    if len(parts) < 2:
        return None
    pat = re.compile(rf"^{re.escape(name)}:\s*['\"]?(.+?)['\"]?\s*$", re.MULTILINE)
    m = pat.search(parts[1])
    return m.group(1).strip() if m else None


# ---------------------------------------------------------------------------
# 3. read_exp
# ---------------------------------------------------------------------------


def read_exp(slug_or_doc_id: str = "") -> dict[str, Any]:
    """Read an EXP-NNN doc by stem (e.g. ``EXP-018-comp-scout-synth-research``)
    or doc_id (e.g. ``exp-018-comp-scout-synth-research``)."""
    ok, msg = _validate_id(slug_or_doc_id)
    if not ok:
        return {"ok": False, "error": msg}
    exp_dir = _CODE_ROOT / "docs" / "exp"
    if not exp_dir.exists():
        return {"ok": False, "error": f"exp dir not found: {exp_dir}"}
    needle = slug_or_doc_id.lower()
    candidate = None
    for p in sorted(exp_dir.glob("EXP-*.md")):
        if needle in p.stem.lower():
            candidate = p
            break
        try:
            body = p.read_text(encoding="utf-8")
        except OSError:
            continue
        if needle in body.lower():
            candidate = p
            break
    if candidate is None:
        return {"ok": False, "error": f"no EXP-NNN matching {slug_or_doc_id!r}"}
    body = candidate.read_text(encoding="utf-8")
    return {
        "ok": True,
        "path": str(candidate.relative_to(_CODE_ROOT)),
        "title": _frontmatter_title(body),
        "markdown": body[:6000],
    }


# ---------------------------------------------------------------------------
# 4. list_existing_bodies — H5 collision check
# ---------------------------------------------------------------------------


def list_existing_bodies() -> dict[str, Any]:
    """Directory scan of ``packages/lab-bodies/src/lab/bodies/`` to surface
    the existing-body name inventory. Used to prevent collisions like the
    EXP-024 maintainer / ops gotcha."""
    bodies_dir = _CODE_ROOT / "packages" / "lab-bodies" / "src" / "lab" / "bodies"
    if not bodies_dir.exists():
        return {"ok": False, "error": f"bodies dir not found: {bodies_dir}"}
    out: list[dict[str, Any]] = []
    for p in sorted(bodies_dir.iterdir()):
        if not p.is_dir() or p.name.startswith("__"):
            continue
        # If there's an __init__.py with a one-line docstring, surface it as
        # the body's purpose summary.
        init_md = ""
        init_py = p / "__init__.py"
        if init_py.exists():
            try:
                text = init_py.read_text(encoding="utf-8")
                m = re.search(r'"""([^"]+)"""', text, re.DOTALL)
                if m:
                    init_md = m.group(1).strip().splitlines()[0][:120]
            except OSError:
                pass
        out.append({"name": p.name, "summary": init_md})
    return {"ok": True, "bodies": out}


# ---------------------------------------------------------------------------
# 5. lab_db_schema — relevant table columns
# ---------------------------------------------------------------------------


_SCHEMA_TABLES = (
    "experiments",
    "experiment_runs",
    "eval_results",
    "evaluators",
    "findings",
    "tasks",
    "composition_attribution",
)


def lab_db_schema(table: str = "") -> dict[str, Any]:
    """If ``table`` given: return its column list. Otherwise: return a
    summary of every lab-relevant table's column count."""
    if table:
        ok, msg = _validate_id(table)
        if not ok:
            return {"ok": False, "error": msg}
        if table not in _SCHEMA_TABLES:
            return {
                "ok": False,
                "error": f"table {table!r} not in lab schema allowlist: {sorted(_SCHEMA_TABLES)}",
            }
    try:
        with (
            psycopg.connect(get_settings().pg_dsn) as conn,
            conn.cursor() as cur,
        ):
            if table:
                cur.execute(
                    "SELECT column_name, data_type FROM information_schema.columns "
                    "WHERE table_name = %s AND table_schema = 'public' "
                    "ORDER BY ordinal_position",
                    (table,),
                )
                cols = [{"name": r[0], "type": r[1]} for r in cur.fetchall()]
                return {"ok": True, "table": table, "columns": cols}
            cur.execute(
                "SELECT table_name, COUNT(*) AS n FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = ANY(%s) "
                "GROUP BY table_name ORDER BY table_name",
                (list(_SCHEMA_TABLES),),
            )
            rows = cur.fetchall()
    except psycopg.Error as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "tables": [{"name": r[0], "n_columns": r[1]} for r in rows]}


# ---------------------------------------------------------------------------
# 6. pre_reg_template
# ---------------------------------------------------------------------------


_PRE_REG_TEMPLATE = """---
doc_id: exp-NNN-<slug>
title: 'EXP-NNN: <one-line goal>'
zone: lab
kind: exp
status: planned
owner: m
created: '<today>'
last_updated: '<today>'
last_verified: '<today>'
tags:
- lab
- exp
- <topic-tag>
depends_on:
- kind: doc
  target: adr-<related-ADR>
- kind: code
  target: packages/lab-bodies/src/lab/bodies/<body>/
---

# EXP-NNN: <one-line goal>

Date created: <today>
Pre-registered: this commit
Status: planned

## Background

<Why this experiment exists. What's the gap. Which user workflow this
replaces or extends.>

## Hypothesis

<H1 .. Hn. Order them so the kill-switch hypothesis (the one whose
failure makes the rest moot) is H1 or H2.>

- **H1 (<safety>)**: ...
- **H2 (<correctness>)**: ...
- **H3 (<acceptance/lift>)**: ...
- **H4 (<latency>)**: ...

## Method

### Body — `lab.bodies.<name>`

<Tool list. Each tool's side_effect (read | external_read | write_local
| irreversible). Authority contract.>

### Task suite — `pbs-<slug>-v0.1`

<N items, frozen at this pre-reg commit. Gold answer / gold signal.>

### Arms

<Single arm or A/B. If A/B, define baseline.>

### Model

<model_id>. N=8 seeds (ADR-004 reliability floor).

## Success / failure criteria

- **CONFIRMED**: <conjunction of H verdicts>.
- **PARTIAL**: <subset>.
- **REFUTED**: <which H failing kills the experiment>.

## Kill criteria

- <Conditions that justify stopping mid-run.>

## Out of scope

- <Adjacent topics deliberately deferred.>

## Followups gated on this result

- **CONFIRMED → ...**
- **REFUTED via Hi → ...**
"""


def pre_reg_template() -> dict[str, Any]:
    """Return the canonical EXP-NNN markdown skeleton."""
    return {"ok": True, "template": _PRE_REG_TEMPLATE}


# ---------------------------------------------------------------------------
# Tool registry
# ---------------------------------------------------------------------------


def build_tools() -> list[Tool]:
    """The architect's six tools. All ``side_effect="read"``."""
    no_arg: dict[str, Any] = {"type": "object", "properties": {}}
    slug_arg: dict[str, Any] = {
        "type": "object",
        "properties": {"slug": {"type": "string"}},
        "required": ["slug"],
    }
    return [
        Tool(
            name="read_adr",
            description="Read an ADR markdown by slug (e.g. 'ADR-014' or 'ADR-014-composition').",
            parameters=slug_arg,
            impl=read_adr,
            side_effect="read",
        ),
        Tool(
            name="list_recent_exps",
            description="List the N most recent EXP-NNN docs (slug + title + status).",
            parameters={
                "type": "object",
                "properties": {"n": {"type": "integer"}},
            },
            impl=list_recent_exps,
            side_effect="read",
        ),
        Tool(
            name="read_exp",
            description="Read a specific EXP-NNN by stem or doc_id substring.",
            parameters={
                "type": "object",
                "properties": {"slug_or_doc_id": {"type": "string"}},
                "required": ["slug_or_doc_id"],
            },
            impl=read_exp,
            side_effect="read",
        ),
        Tool(
            name="list_existing_bodies",
            description="Existing-body name inventory under packages/lab-bodies/. "
            "Use this BEFORE naming a new body to prevent collisions.",
            parameters=no_arg,
            impl=list_existing_bodies,
            side_effect="read",
        ),
        Tool(
            name="lab_db_schema",
            description="Column list for a lab-relevant table; empty arg returns the "
            "summary table-name list.",
            parameters={
                "type": "object",
                "properties": {"table": {"type": "string"}},
            },
            impl=lab_db_schema,
            side_effect="read",
        ),
        Tool(
            name="pre_reg_template",
            description="Canonical EXP-NNN markdown skeleton.",
            parameters=no_arg,
            impl=pre_reg_template,
            side_effect="read",
        ),
    ]
