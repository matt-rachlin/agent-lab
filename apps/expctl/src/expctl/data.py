"""Data layer — walks lab docs and parses frontmatter + key sections."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Literal

import yaml

LAB_ROOT = Path("/data/lab/code")
EXP_DIR = LAB_ROOT / "docs" / "exp"
FIND_DIR = LAB_ROOT / "docs" / "findings"
ADR_DIR = LAB_ROOT / "docs" / "adr"
LOG_DIR = LAB_ROOT / "docs" / "log"

Kind = Literal["exp", "finding", "adr"]


@dataclass
class Item:
    kind: Kind
    slug: str  # e.g. EXP-013, F-017, ADR-015
    title: str
    path: Path
    status: str = ""  # planned/running/completed/failed/abandoned/proposed/accepted/etc
    importance: int = 0
    tags: list[str] = field(default_factory=list)
    created: str = ""
    last_updated: str = ""
    # Light parsed extras
    pre_registered: bool = False
    extras: dict[str, str] = field(default_factory=dict)

    @property
    def sort_key(self) -> tuple:
        # Lexicographic on slug puts EXP-013b after EXP-013 — OK.
        return (self.kind, self._numeric_part(), self.slug)

    def _numeric_part(self) -> int:
        m = re.search(r"(\d+)", self.slug)
        return int(m.group(1)) if m else 0


_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)


def _parse_frontmatter(text: str) -> tuple[dict, str]:
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}, text
    try:
        fm = yaml.safe_load(m.group(1)) or {}
    except Exception:
        fm = {}
    return fm, text[m.end() :]


def _first_h1(body: str) -> str | None:
    for line in body.splitlines():
        s = line.strip()
        if s.startswith("# ") and not s.startswith("## "):
            return s[2:].strip()
    return None


# Per convention: H1 has the form `<SLUG>: <title>` (e.g. `# EXP-013-R1: BFCL ...`).
# Slug is everything before the first colon. Fall back to the filename stem prefix.
_SLUG_PREFIX_RE = {
    "exp": re.compile(r"^(EXP-\d+[A-Za-z]?(?:-R\d+)?)", re.IGNORECASE),
    "finding": re.compile(r"^(F-\d+[A-Za-z]?(?:-R\d+)?)", re.IGNORECASE),
    "adr": re.compile(r"^(ADR-\d+[A-Za-z]?)", re.IGNORECASE),
}


def _slug_from(path: Path, body: str, kind: Kind) -> str:
    h1 = _first_h1(body) or ""
    head = h1.split(":", 1)[0].strip()
    m = _SLUG_PREFIX_RE[kind].match(head)
    if m:
        return m.group(1)
    # Fall back to filename stem prefix
    m = _SLUG_PREFIX_RE[kind].match(path.stem)
    if m:
        return m.group(1)
    return path.stem


def _status_from_body(body: str) -> str:
    # Pre-registered experiments often have `Status: planned` after the H1.
    m = re.search(r"^\s*Status:\s*([A-Za-z0-9_\- ]+)\s*$", body, re.MULTILINE)
    if m:
        return m.group(1).strip().lower()
    return ""


def _pre_registered(body: str) -> bool:
    m = re.search(r"^\s*Pre-registered:\s*([A-Za-z0-9]+)", body, re.MULTILINE)
    if not m:
        return False
    val = m.group(1).strip()
    if not val or val.startswith("<"):
        return False
    return True


def _load(path: Path, kind: Kind) -> Item | None:
    if path.name.startswith("_"):
        return None
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return None
    fm, body = _parse_frontmatter(text)
    slug = _slug_from(path, body, kind)
    title = ""
    h1 = _first_h1(body)
    if h1:
        # Strip leading "SLUG:" or "SLUG —" prefix.
        title = re.sub(rf"^{re.escape(slug)}\s*[:\-—–]\s*", "", h1).strip() or h1
    if not title:
        title = fm.get("title", path.stem)
    status = (fm.get("status") or "").lower() or _status_from_body(body)
    tags = fm.get("tags") or []
    if isinstance(tags, str):
        tags = [tags]
    importance_raw = fm.get("importance") or fm.get("importance_score") or 0
    try:
        importance = int(importance_raw)
    except (TypeError, ValueError):
        importance = 0
    return Item(
        kind=kind,
        slug=slug,
        title=title,
        path=path,
        status=status,
        importance=importance,
        tags=list(tags),
        created=str(fm.get("created", "")),
        last_updated=str(fm.get("last_updated", "")),
        pre_registered=_pre_registered(body),
    )


def list_items(kind: Kind) -> list[Item]:
    d = {"exp": EXP_DIR, "finding": FIND_DIR, "adr": ADR_DIR}[kind]
    if not d.exists():
        return []
    out: list[Item] = []
    for p in sorted(d.glob("*.md")):
        item = _load(p, kind)
        if item:
            out.append(item)
    out.sort(key=lambda i: i.sort_key, reverse=True)
    return out


def read_markdown(item: Item) -> str:
    try:
        return item.path.read_text(errors="replace")
    except OSError as e:
        return f"# Error\n\n{e}"


def latest_log() -> Path | None:
    if not LOG_DIR.exists():
        return None
    today = date.today().isoformat()
    p = LOG_DIR / f"{today}.md"
    if p.exists():
        return p
    candidates = sorted(LOG_DIR.glob("20*-*-*.md"))
    return candidates[-1] if candidates else None


def status_color(item: Item) -> str:
    s = item.status
    if item.kind == "exp":
        return {
            "completed": "green",
            "running": "yellow",
            "planned": "cyan",
            "failed": "red",
            "abandoned": "dim",
        }.get(s, "white")
    if item.kind == "adr":
        return {
            "accepted": "green",
            "proposed": "yellow",
            "superseded": "dim",
            "rejected": "red",
        }.get(s, "white")
    # findings
    return "magenta" if item.importance >= 7 else "white"
