"""Walk ~/lab/papers/*.md, parse frontmatter, scaffold from arxiv ID/URL."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import httpx
import yaml

PAPERS_DIR = Path.home() / "lab" / "papers"
STATUSES = ("queued", "reading", "done", "skipped")

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?\n)---\s*\n", re.DOTALL)
_ARXIV_ID_RE = re.compile(r"(\d{4}\.\d{4,5}(v\d+)?)")


@dataclass
class Paper:
    path: Path
    title: str = ""
    arxiv: str = ""  # bare arxiv id, e.g. 2410.07194
    status: str = "queued"
    tags: list[str] = field(default_factory=list)
    last_updated: str = ""
    notes_excerpt: str = ""

    @property
    def url(self) -> str:
        return f"https://arxiv.org/abs/{self.arxiv}" if self.arxiv else ""

    @property
    def slug(self) -> str:
        return self.path.stem


def parse_arxiv_id(text: str) -> str:
    m = _ARXIV_ID_RE.search(text)
    return m.group(1) if m else ""


def _parse_frontmatter(text: str) -> tuple[dict, str]:
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}, text
    try:
        fm = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError:
        fm = {}
    return fm, text[m.end() :]


def _first_h1(body: str) -> str:
    for line in body.splitlines():
        s = line.strip()
        if s.startswith("# ") and not s.startswith("## "):
            return s[2:].strip()
    return ""


def list_papers() -> list[Paper]:
    if not PAPERS_DIR.exists():
        return []
    out: list[Paper] = []
    for p in sorted(PAPERS_DIR.glob("*.md")):
        if p.name.startswith("_") or p.name.lower() in ("index.md", "readme.md"):
            continue
        try:
            text = p.read_text(errors="replace")
        except OSError:
            continue
        fm, body = _parse_frontmatter(text)
        title = str(fm.get("title", "")).strip() or _first_h1(body) or p.stem
        arxiv = str(fm.get("arxiv", "")).strip() or parse_arxiv_id(body) or parse_arxiv_id(p.stem)
        status = str(fm.get("status", "queued")).strip().lower()
        if status not in STATUSES:
            status = "queued"
        tags = fm.get("tags") or []
        if isinstance(tags, str):
            tags = [tags]
        # First non-empty paragraph after H1 / sections
        excerpt = ""
        for line in body.splitlines():
            s = line.strip()
            if s and not s.startswith("#") and not s.startswith("---"):
                excerpt = s
                break
        out.append(
            Paper(
                path=p,
                title=title,
                arxiv=arxiv,
                status=status,
                tags=list(tags),
                last_updated=str(fm.get("last_updated", "")),
                notes_excerpt=excerpt[:120],
            )
        )
    return out


def slugify(text: str, max_len: int = 60) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return s[:max_len] or "paper"


def fetch_arxiv_metadata(arxiv_id: str) -> dict:
    """Best-effort arxiv metadata pull via the Atom API."""
    if not arxiv_id:
        return {}
    try:
        r = httpx.get(
            f"http://export.arxiv.org/api/query?id_list={arxiv_id}",
            timeout=8.0,
        )
        r.raise_for_status()
        text = r.text
    except Exception:
        return {}
    out: dict = {}
    m = re.search(r"<entry>(.*?)</entry>", text, re.DOTALL)
    if not m:
        return {}
    entry = m.group(1)

    def _grab(tag: str) -> str:
        mm = re.search(rf"<{tag}>(.*?)</{tag}>", entry, re.DOTALL)
        return re.sub(r"\s+", " ", mm.group(1)).strip() if mm else ""

    out["title"] = _grab("title")
    out["summary"] = _grab("summary")[:1000]
    out["published"] = _grab("published")[:10]
    authors = re.findall(r"<author>\s*<name>(.*?)</name>", entry)
    out["authors"] = [a.strip() for a in authors]
    return out


def scaffold_paper(arxiv_or_url: str) -> Paper:
    arxiv_id = parse_arxiv_id(arxiv_or_url) or arxiv_or_url.strip()
    meta = fetch_arxiv_metadata(arxiv_id) if _ARXIV_ID_RE.match(arxiv_id or "") else {}
    title = meta.get("title") or arxiv_id
    slug = slugify(title)
    if arxiv_id:
        slug = f"{arxiv_id}-{slug}"[:90]
    path = PAPERS_DIR / f"{slug}.md"
    today_iso = date.today().isoformat()
    fm = {
        "title": title,
        "arxiv": arxiv_id,
        "status": "queued",
        "tags": ["paper"],
        "created": today_iso,
        "last_updated": today_iso,
    }
    if meta.get("authors"):
        fm["authors"] = meta["authors"][:10]
    if meta.get("published"):
        fm["published"] = meta["published"]
    body_parts = [
        "---",
        yaml.safe_dump(fm, sort_keys=False).rstrip(),
        "---",
        "",
        f"# {title}",
        "",
    ]
    if meta.get("summary"):
        body_parts += ["## Abstract", "", meta["summary"], ""]
    body_parts += ["## Notes", "", "", "## Open questions", "", ""]
    PAPERS_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(body_parts))
    return Paper(
        path=path,
        title=title,
        arxiv=arxiv_id,
        status="queued",
        tags=["paper"],
        last_updated=today_iso,
        notes_excerpt=meta.get("summary", "")[:120],
    )


def cycle_status(paper: Paper, direction: int = 1) -> str:
    idx = STATUSES.index(paper.status) if paper.status in STATUSES else 0
    new = STATUSES[(idx + direction) % len(STATUSES)]
    text = paper.path.read_text(errors="replace")
    if re.search(r"^status:\s*\S+", text, re.MULTILINE):
        text = re.sub(r"^status:\s*\S+", f"status: {new}", text, count=1, flags=re.MULTILINE)
    else:
        text = re.sub(r"^---\s*\n", f"---\nstatus: {new}\n", text, count=1)
    today_iso = date.today().isoformat()
    if re.search(r"^last_updated:\s*\S+", text, re.MULTILINE):
        text = re.sub(
            r"^last_updated:\s*\S+",
            f"last_updated: '{today_iso}'",
            text,
            count=1,
            flags=re.MULTILINE,
        )
    paper.path.write_text(text)
    paper.status = new
    paper.last_updated = today_iso
    return new


def status_color(s: str) -> str:
    return {
        "queued": "cyan",
        "reading": "yellow",
        "done": "green",
        "skipped": "dim",
    }.get(s, "white")
