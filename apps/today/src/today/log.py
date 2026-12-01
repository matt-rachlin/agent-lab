"""Daily log file IO — parse + scaffold the markdown."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

LOG_DIR = Path("/data/lab/code/docs/log")

SECTIONS = ("Intent today", "Did", "Stuck", "Notes", "Tomorrow")


@dataclass
class LogFile:
    path: Path
    frontmatter: str = ""
    h1: str = ""
    sections: dict[str, str] = field(default_factory=dict)
    is_new: bool = False


_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?\n)---\s*\n", re.DOTALL)


def path_for(d: date) -> Path:
    return LOG_DIR / f"{d.isoformat()}.md"


def _scaffold(d: date) -> LogFile:
    iso = d.isoformat()
    fm = (
        f"doc_id: log-{iso}\n"
        f"title: 'Daily log: {iso}'\n"
        "zone: lab\n"
        "kind: guide\n"
        "status: active\n"
        "owner: m\n"
        f"created: '{iso}'\n"
        f"last_updated: '{iso}'\n"
        f"last_verified: '{iso}'\n"
        "tags: [lab, log]\n"
    )
    return LogFile(
        path=path_for(d),
        frontmatter=fm,
        h1=iso,
        sections=dict.fromkeys(SECTIONS, ""),
        is_new=True,
    )


def load(d: date) -> LogFile:
    p = path_for(d)
    if not p.exists():
        return _scaffold(d)
    text = p.read_text(errors="replace")
    fm = ""
    m = _FRONTMATTER_RE.match(text)
    if m:
        fm = m.group(1)
        body = text[m.end() :]
    else:
        body = text
    h1 = ""
    sections: dict[str, str] = dict.fromkeys(SECTIONS, "")
    current: str | None = None
    buf: list[str] = []
    for line in body.splitlines():
        if line.startswith("# ") and not line.startswith("## "):
            if not h1:
                h1 = line[2:].strip()
            continue
        if line.startswith("## "):
            if current and current in sections:
                sections[current] = "\n".join(buf).rstrip()
            head = line[3:].strip()
            current = _normalize_section(head)
            buf = []
            continue
        buf.append(line)
    if current and current in sections:
        sections[current] = "\n".join(buf).rstrip()
    if not h1:
        h1 = d.isoformat()
    return LogFile(path=p, frontmatter=fm, h1=h1, sections=sections, is_new=False)


def _normalize_section(s: str) -> str:
    sl = s.lower().rstrip(":").strip()
    table = {
        "intent": "Intent today",
        "intent today": "Intent today",
        "did": "Did",
        "stuck": "Stuck",
        "blocked": "Stuck",
        "notes": "Notes",
        "tomorrow": "Tomorrow",
    }
    return table.get(sl, s)


def save(log: LogFile, today: date | None = None) -> None:
    today = today or date.today()
    fm = log.frontmatter
    iso = today.isoformat()
    fm = re.sub(r"last_updated:\s*'[^']*'", f"last_updated: '{iso}'", fm)
    if "last_updated:" not in fm:
        fm = fm.rstrip() + f"\nlast_updated: '{iso}'\n"
    parts = [f"---\n{fm.rstrip()}\n---\n\n", f"# {log.h1}\n\n"]
    for s in SECTIONS:
        body = log.sections.get(s, "").strip()
        parts.append(f"## {s}\n\n{body}\n\n" if body else f"## {s}\n\n\n")
    log.path.parent.mkdir(parents=True, exist_ok=True)
    log.path.write_text("".join(parts).rstrip() + "\n")
    log.is_new = False
