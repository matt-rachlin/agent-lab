"""HyPE — Hypothetical Prompt Embeddings (Phase 11, 2026-05-26).

At index time, generate a small number of *hypothetical* questions a user
might ask to find each chunk, embed those question strings alongside the
chunk's body, and store both in the LanceDB row. At query time the user's
question matches stored questions (which look like questions) rather than
raw doc text (which doesn't), giving the dense head a much more on-shape
target.

The cost of generating questions is paid once at index time. The query
path remains cheap — one extra vector compare per stored question per
chunk on the candidates the dense head already returned.

Reference: "HyPE: Hypothetical Prompt Embeddings" (the +42pp precision
result reported in the paper applies to a particular benchmark; lab
confidence is medium — single-paper provenance, but the mechanism is
sound and degrades to no-op when the data is absent).

Defaults match the rest of the lab.rag stack: local Ollama, ``qwen3:8b``
for question generation, temperature 0.3 (not zero — a tiny bit of
diversity helps the N questions cover different phrasings).
"""

from __future__ import annotations

import logging
from typing import Any

from lab.rag._llm_text import (
    chat_and_parse_with_retry,
    clean_llm_line,
    parse_llm_lines,
)
from lab.rag._llm_text import (
    chat_once as _chat_once,
)
from lab.rag._llm_text import (
    make_client as _make_client,
)

logger = logging.getLogger(__name__)

#: Default question-generator model. Local Ollama, qwen3:8b — same model
#: used by :mod:`lab.rag.eval_retrieval`.
DEFAULT_HYPE_MODEL = "qwen3:8b"

#: Default number of hypothetical questions per chunk. The HyPE paper
#: uses 3 in most experiments; we follow suit.
DEFAULT_N_QUESTIONS = 3

#: Hard cap on individual question length (in chars). Anything over this
#: is dropped as malformed — real user questions don't run this long.
MAX_QUESTION_CHARS = 150

#: Minimum length for a question to be kept. Anything shorter is junk
#: (LLM emitted a bullet, a single word, etc.).
MIN_QUESTION_CHARS = 10

_SYSTEM_PROMPT = (
    "You generate hypothetical user questions that a real user might type into a "
    "search box to find the passage below. Output ONLY the questions, one per "
    "line, no numbering, no commentary, no markdown, no quoting. Each question "
    "should stand alone and be answerable from the passage."
)

_SYSTEM_PROMPT_TIGHT = (
    "Output exactly the requested number of questions. One question per line. "
    "No numbering. No bullets. No commentary. No markdown. No quoting. "
    "Each line must end with a question mark."
)


def _clean_question(raw: str) -> str | None:
    """Best-effort clean of a single LLM-emitted line.

    Strips numbering, bullets, surrounding quotes; lowercases; drops trailing
    punctuation runs. Returns None when the line is unusable (empty, too short,
    too long, no letters).
    """
    return clean_llm_line(
        raw,
        min_chars=MIN_QUESTION_CHARS,
        max_chars=MAX_QUESTION_CHARS,
        force_question_mark=True,
        lowercase=True,
    )


def _parse_questions(raw_text: str, *, n_max: int) -> list[str]:
    """Parse the LLM's response into a deduped, lowercased list of questions.

    Returns ``[]`` when nothing usable came back. Caps the result at
    ``n_max`` even if the LLM emitted more.
    """
    return parse_llm_lines(
        raw_text,
        n_max=n_max,
        clean_line=_clean_question,
        dedupe_key=str.lower,
    )


def _build_user_prompt(
    chunk_text: str,
    *,
    n_questions: int,
    section_path: list[str] | None,
) -> str:
    sec = " / ".join(section_path) if section_path else "(none)"
    # Cap the chunk we feed the LLM. Anything over ~1500 chars is wasted
    # context — the question-gen task is dominated by the first paragraph
    # or two.
    body = chunk_text[:1500]
    return (
        f"Section: {sec}\n"
        f"Passage:\n---\n{body}\n---\n"
        f"Generate {n_questions} distinct hypothetical questions, one per line."
    )


def generate_hype_questions(
    chunk_text: str,
    *,
    section_path: list[str] | None = None,
    n_questions: int = DEFAULT_N_QUESTIONS,
    model: str = DEFAULT_HYPE_MODEL,
    temperature: float = 0.3,
    max_tokens: int = 64,
    client: Any | None = None,
) -> list[str]:
    """LLM-generate N hypothetical questions a user might ask to find ``chunk_text``.

    Uses the local Ollama chat endpoint. Parsing is tolerant of common
    formatting quirks (numbering, bullets, surrounding quotes). Returns a
    list of *up to* ``n_questions`` lowercased question strings; if the
    LLM yields fewer usable questions than asked, we return what we have
    (callers must accept partial output).

    On parser failure (zero usable questions) we retry once with a
    tightened system prompt — the second call is short and we only do it
    if the first produced nothing.

    Returns ``[]`` on irrecoverable failure (Ollama unreachable, model
    refused twice, etc). The index path treats this as "leave hype
    columns null for this chunk" — never a hard error.
    """
    if not chunk_text or not chunk_text.strip():
        return []
    if n_questions <= 0:
        return []

    cli = client if client is not None else _make_client()
    user_prompt = _build_user_prompt(
        chunk_text,
        n_questions=n_questions,
        section_path=section_path,
    )

    return chat_and_parse_with_retry(
        client=cli,
        model=model,
        system_prompt=_SYSTEM_PROMPT,
        retry_system_prompt=_SYSTEM_PROMPT_TIGHT,
        user_prompt=user_prompt,
        temperature=temperature,
        max_tokens=max_tokens,
        parse=lambda raw: _parse_questions(raw, n_max=n_questions),
        logger=logger,
        log_name="hype",
        chat=_chat_once,
    )


__all__ = [
    "DEFAULT_HYPE_MODEL",
    "DEFAULT_N_QUESTIONS",
    "MAX_QUESTION_CHARS",
    "MIN_QUESTION_CHARS",
    "generate_hype_questions",
]
