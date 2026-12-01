"""Fail-safe reader for the Markdown architecture decision records."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

ADR_DIR = Path("/data/lab/code/docs/adr")
_ADR_FILE = re.compile(r"^ADR-(\d+).*\.md$", re.IGNORECASE)
_ADR_REF = re.compile(r"\bADR[-_ ]?(\d{1,3})\b", re.IGNORECASE)


def _clean_scalar(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


def _frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Parse the scalar/list subset of YAML used by ADR frontmatter."""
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

        field = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if not field:
            continue
        current_key, raw_value = field.group(1), field.group(2).strip()
        if raw_value.startswith("[") and raw_value.endswith("]"):
            metadata[current_key] = [
                _clean_scalar(item) for item in raw_value[1:-1].split(",") if item.strip()
            ]
        else:
            metadata[current_key] = _clean_scalar(raw_value) if raw_value else None
    return metadata, parts[2].lstrip()


def _first_section(markdown: str) -> str:
    """Return the preamble and first H2 section, where ADR status links live."""
    lines = markdown.splitlines()
    h2_indexes = [index for index, line in enumerate(lines) if re.match(r"^##\s+", line)]
    end = h2_indexes[1] if len(h2_indexes) > 1 else len(lines)
    return "\n".join(lines[:end]).strip()


def _references(value: Any) -> list[str]:
    if value is None:
        return []
    values = value if isinstance(value, list) else [value]
    references: list[str] = []
    for item in values:
        references.extend(f"ADR-{int(number):03d}" for number in _ADR_REF.findall(str(item)))
    return list(dict.fromkeys(references))


def _section_supersession_links(section: str) -> tuple[list[str], list[str]]:
    supersedes: list[str] = []
    superseded_by: list[str] = []
    for line in section.splitlines():
        if re.search(r"\bsuperseded\b.*\bby\b", line, re.IGNORECASE):
            after_by = re.split(r"\bby\b", line, maxsplit=1, flags=re.IGNORECASE)[-1]
            superseded_by.extend(_references(after_by))
        elif re.search(r"\bsupersedes\b", line, re.IGNORECASE):
            after_word = re.split(r"\bsupersedes\b", line, maxsplit=1, flags=re.IGNORECASE)[-1]
            supersedes.extend(_references(after_word))
    return list(dict.fromkeys(supersedes)), list(dict.fromkeys(superseded_by))


def _parse_adr(path: Path) -> dict[str, Any] | None:
    match = _ADR_FILE.match(path.name)
    if not match:
        return None

    text = path.read_text(encoding="utf-8")
    metadata, markdown = _frontmatter(text)
    first_section = _first_section(markdown)
    section_supersedes, section_superseded_by = _section_supersession_links(first_section)
    supersedes = _references(metadata.get("supersedes")) + section_supersedes
    superseded_by = (
        _references(metadata.get("superseded_by", metadata.get("superseded-by")))
        + section_superseded_by
    )

    number = f"ADR-{int(match.group(1)):03d}"
    supersedes = [reference for reference in supersedes if reference != number]
    superseded_by = [reference for reference in superseded_by if reference != number]
    heading = re.search(r"^#\s+(.+)$", markdown, re.MULTILINE)
    title = str(metadata.get("title") or (heading.group(1).strip() if heading else number))
    return {
        "number": number,
        "title": title,
        "status": str(metadata.get("status") or "unknown").casefold(),
        "supersedes": list(dict.fromkeys(supersedes)),
        "superseded_by": list(dict.fromkeys(superseded_by)),
        "first_section": first_section,
        "markdown": markdown,
        "path": str(path),
    }


def parse_adrs(adr_dir: Path = ADR_DIR) -> list[dict[str, Any]]:
    """Parse all ADR files, skipping unreadable or malformed entries."""
    try:
        paths = sorted(adr_dir.glob("ADR-*.md"))
    except OSError:
        return []

    records: list[dict[str, Any]] = []
    for path in paths:
        try:
            record = _parse_adr(path)
            if record is not None:
                records.append(record)
        except (OSError, UnicodeError, TypeError, ValueError):
            continue
    return sorted(records, key=lambda record: str(record["number"]))


def load_adrs(adr_dir: Path = ADR_DIR) -> list[dict[str, Any]]:
    """Compatibility-friendly name for callers that treat parsing as loading."""
    return parse_adrs(adr_dir)
