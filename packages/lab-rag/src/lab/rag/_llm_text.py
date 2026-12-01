"""Private utilities for small LLM-generated text lists."""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Callable

from ollama import Client

# Leading-noise pattern: numbered ("1.", "1)", "(1)"), dashed/bulleted ("- ",
# "* ", "• "), or both, possibly with whitespace.
LEADING_NOISE_RE = re.compile(
    r"^\s*(?:[\(\[]?\s*\d+\s*[\)\].:-]\s*|[-*•]\s+)+",
)

# Strip surrounding quotes if the LLM wrapped a line in them.
WRAP_QUOTES_RE = re.compile(r'^["\'`](.*)["\'`]$')


def clean_llm_line(
    raw: str,
    *,
    min_chars: int,
    max_chars: int,
    collapse_whitespace: bool = False,
    force_question_mark: bool = False,
    lowercase: bool = False,
) -> str | None:
    """Clean one LLM-emitted line according to a caller's output policy."""
    text = raw.strip()
    if not text:
        return None
    text = LEADING_NOISE_RE.sub("", text).strip()
    match = WRAP_QUOTES_RE.match(text)
    if match:
        text = match.group(1).strip()
    if not re.search(r"[A-Za-z]", text):
        return None
    if collapse_whitespace:
        text = re.sub(r"\s+", " ", text).strip()
    if force_question_mark:
        text = text.rstrip("?!.")
        if not text:
            return None
        text += "?"
    if lowercase:
        text = text.lower()
    if len(text) < min_chars or len(text) > max_chars:
        return None
    return text


def parse_llm_lines(
    raw_text: str,
    *,
    n_max: int,
    clean_line: Callable[[str], str | None],
    dedupe_key: Callable[[str], str],
) -> list[str]:
    """Clean, deduplicate, and cap lines returned by an LLM."""
    if not raw_text:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for line in raw_text.splitlines():
        cleaned = clean_line(line)
        if cleaned is None:
            continue
        key = dedupe_key(cleaned)
        if key in seen:
            continue
        seen.add(key)
        out.append(cleaned)
        if len(out) >= n_max:
            break
    return out


def chat_once(
    *,
    client: Client,
    model: str,
    system_prompt: str,
    user_prompt: str,
    temperature: float,
    max_tokens: int,
) -> str:
    """Run one Ollama chat round-trip and return its message text."""
    response = client.chat(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        options={
            "num_ctx": 4096,
            "temperature": float(temperature),
            "num_predict": int(max_tokens),
        },
    )
    message = response.get("message") if isinstance(response, dict) else None
    if not isinstance(message, dict):
        return ""
    text = message.get("content")
    return text if isinstance(text, str) else ""


def make_client() -> Client:
    """Construct an Ollama client honouring ``OLLAMA_HOST``."""
    return Client(host=os.environ.get("OLLAMA_HOST", "http://localhost:11434"))


def chat_and_parse_with_retry(
    *,
    client: Client,
    model: str,
    system_prompt: str,
    retry_system_prompt: str,
    user_prompt: str,
    temperature: float,
    max_tokens: int,
    parse: Callable[[str], list[str]],
    logger: logging.Logger,
    log_name: str,
    chat: Callable[..., str] = chat_once,
) -> list[str]:
    """Chat, parse, and retry once with a tighter prompt when parsing is empty."""
    try:
        raw = chat(
            client=client,
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
        )
    except Exception as exc:
        logger.warning("%s: first chat round failed: %s", log_name, exc)
        raw = ""

    parsed = parse(raw)
    if parsed:
        return parsed

    try:
        raw = chat(
            client=client,
            model=model,
            system_prompt=retry_system_prompt,
            user_prompt=user_prompt,
            temperature=max(temperature - 0.1, 0.0),
            max_tokens=max_tokens,
        )
    except Exception as exc:
        logger.warning("%s: retry chat round failed: %s", log_name, exc)
        return []
    return parse(raw)
