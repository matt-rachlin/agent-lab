"""Read ~/db/m/docs.db and run m docs touch/verify."""

from __future__ import annotations

import os
import sqlite3
import subprocess
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Literal

DB_PATH = Path.home() / "db" / "m" / "docs.db"
GAP_DAYS = 30


View = Literal["all", "orphans", "gap", "errors"]


@dataclass
class Doc:
    doc_id: str
    path: str
    zone: str
    kind: str
    status: str
    owner: str
    title: str
    created: str
    last_updated: str
    last_verified: str | None
    n_deps_out: int = 0
    n_deps_in: int = 0
    tags: list[str] = field(default_factory=list)

    @property
    def days_since_verify(self) -> int | None:
        if not self.last_verified:
            return None
        try:
            d = date.fromisoformat(self.last_verified)
            return (date.today() - d).days
        except ValueError:
            return None

    @property
    def is_orphan(self) -> bool:
        return self.n_deps_in == 0 and self.n_deps_out == 0

    @property
    def is_gap(self) -> bool:
        if not self.last_verified:
            return True
        d = self.days_since_verify
        return d is not None and d > GAP_DAYS


@dataclass
class DocLink:
    doc_id: str
    dep_kind: str
    dep_target: str


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


def list_docs() -> list[Doc]:
    if not DB_PATH.exists():
        return []
    with _conn() as c:
        rows = c.execute(
            """
            SELECT d.doc_id, d.path, d.zone, d.kind, d.status, d.owner, d.title,
                   d.created, d.last_updated, d.last_verified,
                   COALESCE(out_count.n, 0) AS n_out,
                   COALESCE(in_count.n, 0)  AS n_in
            FROM docs d
            LEFT JOIN (
                SELECT doc_id, COUNT(*) AS n FROM doc_deps GROUP BY doc_id
            ) AS out_count ON out_count.doc_id = d.doc_id
            LEFT JOIN (
                SELECT dep_target AS doc_id, COUNT(*) AS n FROM doc_deps GROUP BY dep_target
            ) AS in_count ON in_count.doc_id = d.doc_id
            ORDER BY d.zone, d.kind, d.doc_id
            """
        ).fetchall()
        tags_by_doc: dict[str, list[str]] = {}
        for r in c.execute("SELECT doc_id, tag FROM doc_tags ORDER BY doc_id, tag").fetchall():
            tags_by_doc.setdefault(r["doc_id"], []).append(r["tag"])
    return [
        Doc(
            doc_id=r["doc_id"],
            path=r["path"],
            zone=r["zone"],
            kind=r["kind"],
            status=r["status"],
            owner=r["owner"],
            title=r["title"],
            created=r["created"],
            last_updated=r["last_updated"],
            last_verified=r["last_verified"],
            n_deps_out=r["n_out"],
            n_deps_in=r["n_in"],
            tags=tags_by_doc.get(r["doc_id"], []),
        )
        for r in rows
    ]


def get_outgoing_deps(doc_id: str) -> list[DocLink]:
    with _conn() as c:
        rows = c.execute(
            "SELECT doc_id, dep_kind, dep_target FROM doc_deps WHERE doc_id=? ORDER BY dep_kind, dep_target",
            (doc_id,),
        ).fetchall()
    return [DocLink(r["doc_id"], r["dep_kind"], r["dep_target"]) for r in rows]


def get_incoming_deps(doc_id: str) -> list[DocLink]:
    with _conn() as c:
        rows = c.execute(
            "SELECT doc_id, dep_kind, dep_target FROM doc_deps WHERE dep_target=? ORDER BY dep_kind, doc_id",
            (doc_id,),
        ).fetchall()
    return [DocLink(r["doc_id"], r["dep_kind"], r["dep_target"]) for r in rows]


def parse_errors() -> list[tuple[str, str, str]]:
    """Return (path, error, observed_at) for parse_errors table."""
    if not DB_PATH.exists():
        return []
    with _conn() as c:
        rows = c.execute(
            "SELECT path, error, observed_at FROM parse_errors ORDER BY observed_at DESC"
        ).fetchall()
    return [(r["path"], r["error"], r["observed_at"]) for r in rows]


def summary_counts() -> dict[str, int]:
    docs = list_docs()
    n_orphan = sum(1 for d in docs if d.is_orphan)
    n_gap = sum(1 for d in docs if d.is_gap)
    n_err = len(parse_errors())
    return {
        "total": len(docs),
        "orphans": n_orphan,
        "gap": n_gap,
        "errors": n_err,
    }


# --- m docs actions --------------------------------------------------


def verify(doc_id: str) -> tuple[bool, str]:
    try:
        r = subprocess.run(
            ["m", "docs", "verify", doc_id],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if r.returncode == 0:
            return True, f"verified: {doc_id}"
        return False, (r.stderr or r.stdout).strip()[:200]
    except FileNotFoundError:
        return False, "`m` not on PATH"
    except subprocess.TimeoutExpired:
        return False, "m docs verify timeout"


def touch(doc_id: str) -> tuple[bool, str]:
    try:
        r = subprocess.run(
            ["m", "docs", "touch", doc_id],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if r.returncode == 0:
            return True, f"touched: {doc_id}"
        return False, (r.stderr or r.stdout).strip()[:200]
    except FileNotFoundError:
        return False, "`m` not on PATH"
    except subprocess.TimeoutExpired:
        return False, "m docs touch timeout"


def edit(doc: Doc) -> tuple[bool, str]:
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "vi"
    try:
        subprocess.run([editor, doc.path], check=False)
        return True, f"edited {doc.path}"
    except FileNotFoundError:
        return False, f"editor not found: {editor}"


# --- styling helpers -------------------------------------------------


def status_color(status: str) -> str:
    return {
        "active": "green",
        "draft": "yellow",
        "superseded": "dim",
        "archived": "dim",
        "rejected": "red",
    }.get(status, "white")
