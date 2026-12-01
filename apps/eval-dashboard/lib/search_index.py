"""Fail-safe global search across lab records and documentation."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from lib import db

LAB_HOME = Path("/data/lab/code")
DOCS_ROOT = LAB_HOME / "docs"
_PAGE_LINKS = {
    "finding": "pages/1_Findings.py",
    "experiment": "pages/2_Experiments.py",
    "adr": "pages/5_Docs.py",
    "doc": "pages/5_Docs.py",
}


def _clean_scalar(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


def _frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Parse the small scalar/list subset used by the lab's Markdown files."""
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) != 3:
        return {}, text

    metadata: dict[str, Any] = {}
    current_key: str | None = None
    for raw_line in parts[1].splitlines():
        line = raw_line.rstrip()
        item = re.match(r"^\s*-\s+(.+)$", line)
        if item and current_key:
            existing = metadata.get(current_key)
            if not isinstance(existing, list):
                existing = []
            metadata[current_key] = existing
            existing.append(_clean_scalar(item.group(1)))
            continue

        if line[:1].isspace() and current_key and isinstance(metadata.get(current_key), str):
            continued = f"{metadata[current_key]} {line.strip()}"
            metadata[current_key] = _clean_scalar(continued)
            continue

        field = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if not field:
            continue
        current_key, raw_value = field.group(1), field.group(2).strip()
        if raw_value.startswith("[") and raw_value.endswith("]"):
            metadata[current_key] = [
                _clean_scalar(value) for value in raw_value[1:-1].split(",") if value.strip()
            ]
        else:
            metadata[current_key] = _clean_scalar(raw_value) if raw_value else None
    return metadata, parts[2].lstrip()


def _read_markdown(path: Path | None) -> tuple[dict[str, Any], str]:
    if path is None:
        return {}, ""
    try:
        return _frontmatter(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError):
        return {}, ""


def _path(value: Any) -> Path | None:
    if value is None or str(value).strip() == "":
        return None
    path = Path(str(value))
    return path if path.is_absolute() else LAB_HOME / path


def _first_heading(body: str) -> str | None:
    match = re.search(r"^#\s+(.+)$", body, flags=re.MULTILINE)
    return match.group(1).strip() if match else None


def _body_field(body: str, key: str) -> str | None:
    match = re.search(rf"(?im)^{re.escape(key)}:\s*\**([^\n*]+)", body)
    return match.group(1).strip() if match else None


def _importance(value: Any, body: str) -> int | float | None:
    raw = value or _body_field(body, "importance")
    if raw is None:
        return None
    match = re.search(r"\d+(?:\.\d+)?", str(raw))
    if not match:
        return None
    number = float(match.group(0))
    return int(number) if number.is_integer() else number


def _tags(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(tag).strip() for tag in value if str(tag).strip()]
    if value:
        return [tag.strip() for tag in str(value).split(",") if tag.strip()]
    return []


def _plain_text(text: str) -> str:
    text = re.sub(r"```.*?```", " ", text, flags=re.DOTALL)
    text = re.sub(r"[`#>*_\[\]()]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _snippet(text: str, query: str, fallback: str = "", width: int = 240) -> str:
    plain = _plain_text(text) or _plain_text(fallback)
    if not plain:
        return ""
    folded = plain.casefold()
    positions = [folded.find(query.casefold())]
    positions.extend(folded.find(token) for token in query.casefold().split())
    positions = [position for position in positions if position >= 0]
    center = min(positions) if positions else 0
    start = max(0, center - width // 3)
    end = min(len(plain), start + width)
    prefix = "…" if start else ""
    suffix = "…" if end < len(plain) else ""
    return f"{prefix}{plain[start:end].strip()}{suffix}"


def _matches(query: str, *values: Any) -> bool:
    haystack = " ".join(str(value) for value in values if value is not None).casefold()
    return all(token in haystack for token in query.casefold().split())


def _doc_kind(path: Path, metadata: dict[str, Any]) -> str:
    declared = str(metadata.get("kind") or "").casefold()
    if declared in {"finding", "adr"}:
        return declared
    if declared in {"exp", "experiment"}:
        return "experiment"
    try:
        first_part = path.relative_to(DOCS_ROOT).parts[0].casefold()
    except (ValueError, IndexError):
        first_part = ""
    return {"findings": "finding", "exp": "experiment", "adr": "adr"}.get(first_part, "doc")


def _result_from_doc(path: Path, metadata: dict[str, Any], body: str) -> dict[str, Any]:
    kind = _doc_kind(path, metadata)
    identifier = str(metadata.get("doc_id") or path.stem)
    title = str(metadata.get("title") or _first_heading(body) or identifier)
    trust_level = metadata.get("trust_level") or _body_field(body, "trust_level")
    relative_path = str(path.relative_to(LAB_HOME)) if path.is_relative_to(LAB_HOME) else str(path)
    return {
        "kind": kind,
        "title": title,
        "id": identifier,
        "status": metadata.get("status"),
        "trust_level": trust_level,
        "importance": _importance(metadata.get("importance"), body),
        "tags": _tags(metadata.get("tags")),
        "snippet": "",
        "path": relative_path,
        "link": _PAGE_LINKS[kind],
        "_body": body,
    }


def search(query: str, limit: int = 250) -> list[dict[str, Any]]:
    """Return unified global-search results; unavailable sources are skipped.

    Each result has ``kind``, ``title``, ``id``, ``status``, ``trust_level``,
    ``importance``, ``tags``, ``snippet``, ``path``, and an in-dashboard ``link``.
    """
    query = query.strip()
    if not query or limit <= 0:
        return []

    results: list[dict[str, Any]] = []
    indexed_paths: set[Path] = set()

    sources = (
        (
            "finding",
            """
            SELECT finding_id, slug, claim, confidence, status, doc_path
            FROM findings ORDER BY finding_id DESC
            """,
        ),
        (
            "experiment",
            """
            SELECT experiment_id, slug, title, hypothesis, status, plan_path
            FROM experiments ORDER BY experiment_id DESC
            """,
        ),
    )
    for kind, sql in sources:
        try:
            frame = db.pg_query(sql)
            if frame.empty or "_error" in frame.columns:
                continue
            for row in frame.to_dict(orient="records"):
                path = _path(row.get("doc_path") or row.get("plan_path"))
                metadata, body = _read_markdown(path)
                title = str(row.get("claim") if kind == "finding" else row.get("title") or "")
                identifier = str(row.get("slug") or row.get(f"{kind}_id") or "")
                tags = _tags(metadata.get("tags"))
                if not _matches(
                    query,
                    identifier,
                    title,
                    row.get("hypothesis"),
                    row.get("status"),
                    row.get("confidence"),
                    tags,
                    body,
                ):
                    continue
                trust_level = metadata.get("trust_level") or _body_field(body, "trust_level")
                relative_path = ""
                if path:
                    relative_path = (
                        str(path.relative_to(LAB_HOME))
                        if path.is_relative_to(LAB_HOME)
                        else str(path)
                    )
                    indexed_paths.add(path.resolve(strict=False))
                results.append(
                    {
                        "kind": kind,
                        "title": title or identifier,
                        "id": identifier,
                        "status": row.get("status"),
                        "trust_level": trust_level,
                        "importance": _importance(metadata.get("importance"), body),
                        "tags": tags,
                        "snippet": _snippet(
                            body,
                            query,
                            str(row.get("hypothesis") or title),
                        ),
                        "path": relative_path,
                        "link": _PAGE_LINKS[kind],
                    }
                )
        except Exception:
            continue

    try:
        markdown_paths = sorted(DOCS_ROOT.rglob("*.md"))
    except OSError:
        markdown_paths = []
    for path in markdown_paths:
        try:
            if path.resolve(strict=False) in indexed_paths:
                continue
            metadata, body = _read_markdown(path)
            result = _result_from_doc(path, metadata, body)
            if not _matches(
                query,
                result["id"],
                result["title"],
                result["status"],
                result["trust_level"],
                result["importance"],
                result["tags"],
                body,
            ):
                continue
            result["snippet"] = _snippet(body, query, result["title"])
            result.pop("_body", None)
            results.append(result)
        except Exception:
            continue

    def rank(result: dict[str, Any]) -> tuple[int, str, str]:
        needle = query.casefold()
        exact_id = str(result["id"]).casefold() == needle
        title_match = needle in str(result["title"]).casefold()
        return (0 if exact_id else 1 if title_match else 2, result["kind"], result["title"])

    results.sort(key=rank)
    return results[:limit]
