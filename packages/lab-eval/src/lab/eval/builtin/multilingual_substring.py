"""multilingual_substring: NFKC-normalising deterministic substring scorer.

Sibling to ``substring_check`` that runs Unicode NFKC normalization on both
the response text and the rubric needles before the case-insensitive
whole-word match. Required for multilingual suites where:

- judges or models may emit full-width digits (e.g. U+FF11 U+FF12 U+FF13)
  while the rubric uses ASCII digits (123);
- combining-character forms (decomposed accents) need to compare equal to
  pre-composed forms (NFC vs NFD ``e`` + acute);
- circled / parenthesized variants (CJK compatibility forms) should
  canonicalize to their compatibility forms for matching purposes.

Whole-word anchoring for Latin/digit needles uses an ASCII-only word class
(``_ANCHOR``), NOT ``\\w``: Python's ``re`` treats CJK ideographs and kana as
``\\w``, so ``\\w``-anchoring wrongly refused correct hits like needle "121"
inside "121" + a Japanese counter. Numeric needles additionally get a
separator-tolerant retry so "3776" matches a response written "3,776" /
"3 776" / "3'776". CJK/Arabic/etc. needles fall through to plain substring
search.

Skips with ``EvalResult.skip(...)`` when rubric.type != ``llm_judge`` or
when ``answer_substrings`` is missing/empty (mirrors the substring-axis
contract used by ``research_grounded_judge``).
"""

from __future__ import annotations

import re
import unicodedata

from lab.eval.framework import EvalResult, RunRow, TaskRow, evaluator


def _normalize(text: str) -> str:
    """NFKC normalize and lowercase. Lowercase happens after NFKC so that
    canonical compatibility folds (e.g. full-width Latin) reach ``.lower()``.
    """
    return unicodedata.normalize("NFKC", text).lower()


# Latin word chars used to gate "whole-word" anchoring. Needles that are
# entirely outside this class (CJK, Arabic, Cyrillic-only etc.) get
# unanchored substring search — boundary anchors don't carry the same
# meaning in scripts without word separators.
_LATIN_WORD_CHARS = re.compile(r"[A-Za-z0-9_]")

# Character class that counts as a "word char" for whole-word ANCHORING.
# Deliberately NARROWER than Python's ``\w``: the ``re`` module treats CJK
# ideographs, kana, Hangul, etc. as ``\w``, so the old ``(?<!\w)...(?!\w)``
# anchor refused legitimate hits like needle "121" directly followed by a CJK
# counter, or "3776" directly followed by a katakana unit. Anchoring only needs
# to stop a Latin/digit needle from matching inside a *longer Latin/digit
# token* ("Mauer" in "Mauerwerk", "121" in "1210"); adjacency to a non-Latin
# script never changes the token, so those characters must not count as
# boundaries. (Regression: reason-ja / tooluse-ja from MULTILINGUAL-BASELINE-001.)
_ANCHOR = "A-Za-z0-9_"

# Thousands / digit-grouping separators to fold out when they sit BETWEEN two
# digits, so a rubric needle "3776" still matches a response written "3,776"
# (comma — en/ja grouping), "3 776" (thin / narrow / figure no-break space —
# fr grouping) or "3'776" (apostrophe — Swiss grouping). '.' is intentionally
# EXCLUDED: it is a decimal point in en/es/fr and a thousands separator in de,
# so folding it would corrupt genuine decimals. The suite's numeric answers are
# all integers and no failing case in the readout involved '.'.
# Separators are written as \uXXXX escapes (not literal glyphs) so the class is
# unambiguous in source: ',' U+066C(arabic) U+00A0(nbsp) U+2007(figure)
# U+2008(punctuation) U+2009(thin) U+202F(narrow-nbsp) ' '(space) "'"(apostrophe).
# Grouping-separator glyphs (\uXXXX escapes so source stays unambiguous):
#   ',' U+066C(arabic) U+00A0(nbsp) U+2007(figure) U+2008(punctuation)
#   U+2009(thin) U+202F(narrow-nbsp) ' '(space) "'"(apostrophe) U+2019(curly).
_GROUP_SEP_CHARS = ",\u066c\u00a0\u2007\u2008\u2009\u202f \u0027\u2019"
_DIGIT_GROUP_SEP = re.compile(r"(?<=\d)[" + re.escape(_GROUP_SEP_CHARS) + r"]+(?=\d)")


def _strip_digit_group_separators(text: str) -> str:
    """Remove digit-grouping separators that sit between two digits."""
    return _DIGIT_GROUP_SEP.sub("", text)


@evaluator(
    name="multilingual_substring",
    version="1.0",
    description=(
        "rubric.answer_substrings with NFKC unicode normalization before match. "
        "Use for multilingual suites where digits/accents/CJK glyph variants "
        "may differ between rubric and response."
    ),
    threshold=1.0,
    category="deterministic",
)
def multilingual_substring(run: RunRow, task: TaskRow) -> EvalResult:
    rubric = task.payload.get("rubric") or {}

    if rubric.get("type") != "llm_judge":
        return EvalResult.skip("rubric.type != llm_judge")

    needles = rubric.get("answer_substrings") or []
    if not isinstance(needles, list) or not needles:
        return EvalResult.skip("no answer_substrings")

    valid_needles = [n for n in needles if isinstance(n, str) and n]
    if not valid_needles:
        return EvalResult.skip("no valid answer_substrings")

    if not run.response_text:
        return EvalResult.failed(reasoning="empty response_text")

    body = _normalize(run.response_text)
    # Separator-folded variant used only for pure-digit needle retries.
    body_degrouped = _strip_digit_group_separators(body)

    matched: list[str] = []
    for needle in valid_needles:
        target = _normalize(needle)
        # Whole-word anchoring is only meaningful for Latin-script / digit
        # needles where an adjacent ASCII word char (A-Za-z0-9_) would imply a
        # different token. For needles in scripts without word separators (CJK,
        # Arabic, …) the boundary classes carry no meaning, so use plain
        # substring search for those needles.
        if _LATIN_WORD_CHARS.search(target):
            pattern = re.compile(
                r"(?<![" + _ANCHOR + r"])" + re.escape(target) + r"(?![" + _ANCHOR + r"])"
            )
            if pattern.search(body):
                matched.append(needle)
            elif target.isascii() and target.isdigit() and pattern.search(body_degrouped):
                # Separator-tolerant retry: a correct numeric answer written
                # with thousands separators ("3,776" / "3 776") still matches
                # the ungrouped rubric needle ("3776").
                matched.append(needle)
        else:
            if target in body:
                matched.append(needle)

    fraction = len(matched) / len(valid_needles)
    passed = fraction >= 1.0
    return EvalResult.scored(
        fraction,
        passed=passed,
        reasoning=(
            f"matched {len(matched)}/{len(valid_needles)} required substrings (NFKC-normalized)"
        ),
        matched_substrings=matched,
        required_substrings=valid_needles,
        fraction=fraction,
        normalization="NFKC",
    )
