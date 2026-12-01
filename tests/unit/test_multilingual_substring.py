"""Unit tests for `lab.eval.builtin.multilingual_substring`."""

from __future__ import annotations

from lab.eval.builtin.multilingual_substring import (
    _normalize,
    _strip_digit_group_separators,
    multilingual_substring,
)
from lab.eval.framework import RunRow, TaskRow


def _task(
    *,
    rubric_type: str = "llm_judge",
    answer_substrings: list[str] | None = None,
) -> TaskRow:
    rubric: dict[str, object] = {"type": rubric_type}
    if answer_substrings is not None:
        rubric["answer_substrings"] = answer_substrings
    return TaskRow(
        task_id=1,
        suite="multilingual",
        slug="t",
        category="tool-use",
        difficulty=None,
        payload={"rubric": rubric},
    )


def _run(text: str | None) -> RunRow:
    return RunRow(
        run_id="r",
        experiment_id=1,
        model_id=1,
        model_litellm_id="m",
        task_id=1,
        seed=1,
        status="done",
        tokens_in=0,
        tokens_out=0,
        latency_ms=0,
        cost_usd=0.0,
        trace_path="",
        response_text=text,
    )


# ---------------------------------------------------------------------------
# _normalize() — NFKC + lowercase
# ---------------------------------------------------------------------------


def test_normalize_full_width_digits_become_ascii() -> None:
    # NFKC maps full-width digits (U+FF10..U+FF19) to ASCII digits.
    full_width = "".join(chr(c) for c in (0xFF11, 0xFF12, 0xFF13, 0xFF14))
    assert _normalize(full_width) == "1234"


def test_normalize_composed_and_decomposed_accents_equal() -> None:
    # 'é' as a single codepoint (U+00E9) vs e + combining acute (U+0301)
    composed = "café"
    decomposed = "café"
    assert _normalize(composed) == _normalize(decomposed)


def test_normalize_circled_digits_canonicalize() -> None:
    # ① (U+2460) -> "1" via NFKC compatibility decomposition
    assert _normalize("①②③") == "123"


def test_normalize_lowercases_after_nfkc() -> None:
    # Full-width uppercase A (U+FF21) -> 'A' (NFKC) -> 'a' (lower).
    full_width_a = chr(0xFF21)
    assert _normalize(full_width_a) == "a"


# ---------------------------------------------------------------------------
# multilingual_substring — skip branches
# ---------------------------------------------------------------------------


def test_skip_when_rubric_type_is_not_llm_judge() -> None:
    task = _task(rubric_type="exact_match", answer_substrings=["hello"])
    out = multilingual_substring(_run("hello"), task)
    assert out.skipped is True
    assert "llm_judge" in (out.skip_reason or "")


def test_skip_when_answer_substrings_missing() -> None:
    task = _task(answer_substrings=None)
    out = multilingual_substring(_run("hello"), task)
    assert out.skipped is True


def test_skip_when_answer_substrings_empty() -> None:
    task = _task(answer_substrings=[])
    out = multilingual_substring(_run("hello"), task)
    assert out.skipped is True


def test_skip_when_no_valid_substrings() -> None:
    # Non-string + empty-string entries are filtered; result is "no valid"
    task = _task(answer_substrings=["", ""])
    out = multilingual_substring(_run("hello"), task)
    assert out.skipped is True


# ---------------------------------------------------------------------------
# multilingual_substring — failure branches
# ---------------------------------------------------------------------------


def test_failed_when_empty_response_text() -> None:
    task = _task(answer_substrings=["hello"])
    out = multilingual_substring(_run(""), task)
    assert out.passed is False
    assert out.score == 0.0
    assert "empty" in (out.reasoning or "").lower()


def test_failed_when_response_text_none() -> None:
    task = _task(answer_substrings=["hello"])
    out = multilingual_substring(_run(None), task)
    assert out.passed is False


# ---------------------------------------------------------------------------
# multilingual_substring — match branches
# ---------------------------------------------------------------------------


def test_full_match_ascii() -> None:
    task = _task(answer_substrings=["330", "meters", "Eiffel"])
    out = multilingual_substring(_run("The Eiffel tower is 330 meters tall."), task)
    assert out.passed is True
    assert out.score == 1.0
    assert set(out.metadata["matched_substrings"]) == {"330", "meters", "Eiffel"}


def test_partial_match() -> None:
    task = _task(answer_substrings=["330", "meters", "Eiffel"])
    out = multilingual_substring(_run("Eiffel tower 330 ft"), task)
    assert out.passed is False
    assert out.score == 2 / 3
    assert set(out.metadata["matched_substrings"]) == {"330", "Eiffel"}


def test_match_full_width_digits_after_normalization() -> None:
    # Rubric has ASCII; response uses full-width digits (U+FF13 U+FF13 U+FF10).
    task = _task(answer_substrings=["330"])
    fw_330 = "".join(chr(c) for c in (0xFF13, 0xFF13, 0xFF10))
    response = f"高さは {fw_330} メートル です"
    out = multilingual_substring(_run(response), task)
    assert out.passed is True
    assert out.score == 1.0


def test_match_combining_accents() -> None:
    # Rubric needle uses composed accent; response uses decomposed.
    task = _task(answer_substrings=["café"])  # U+00E9
    out = multilingual_substring(_run("on va au café"), task)  # combining
    assert out.passed is True


def test_match_japanese_cjk_no_word_boundary_issue() -> None:
    # CJK has no \w boundaries → substring still matches inside a sentence.
    task = _task(answer_substrings=["富士", "メートル"])
    out = multilingual_substring(_run("富士山の標高は3776メートルです。"), task)
    assert out.passed is True


def test_match_german_word_boundary_respected() -> None:
    # "Mauer" must not match "Mauerwerk" (word boundary on Latin script).
    task = _task(answer_substrings=["Mauer"])
    out = multilingual_substring(_run("Das Mauerwerk steht noch."), task)
    assert out.passed is False
    assert out.score == 0.0


def test_metadata_records_normalization_marker() -> None:
    task = _task(answer_substrings=["hello"])
    out = multilingual_substring(_run("hello world"), task)
    assert out.metadata["normalization"] == "NFKC"


def test_case_insensitive_match() -> None:
    task = _task(answer_substrings=["EIFFEL"])
    out = multilingual_substring(_run("the eiffel tower"), task)
    assert out.passed is True


# ---------------------------------------------------------------------------
# CJK-adjacent digit anchoring + thousands-separator tolerance
# (MULTILINGUAL-BASELINE-001 defects #3 and #4 — exact failing cases from the
# 2026-07-08 retro-readout, analysis/multilingual-baseline-001/SUMMARY.md)
# ---------------------------------------------------------------------------


def test_digit_needle_matches_before_cjk_counter_reason_ja_121() -> None:
    # reason-ja seed 1: correct answer "121冊" was scored 0.5 because the old
    # (?<!\w)...(?!\w) anchor treats the counter 冊 as a \w char, so needle
    # "121" never matched. It must match now (冊 is not an ASCII word char).
    task = _task(answer_substrings=["121", "冊"])
    body = "手順を追うと、水曜日の終わりに残っている本は121冊です。"
    out = multilingual_substring(_run(body), task)
    assert out.passed is True
    assert out.score == 1.0
    assert set(out.metadata["matched_substrings"]) == {"121", "冊"}


def test_digit_needle_matches_full_width_before_cjk_counter() -> None:
    # Same case but the model emitted full-width digits (U+FF11 U+FF12 U+FF11):
    # NFKC folds them to ASCII "121" and the counter must not block the anchor.
    task = _task(answer_substrings=["121"])
    fw_121 = "".join(chr(c) for c in (0xFF11, 0xFF12, 0xFF11))
    out = multilingual_substring(_run(f"残っている本は{fw_121}冊です。"), task)
    assert out.passed is True


def test_digit_needle_matches_before_katakana_unit_reason_ja_3776() -> None:
    # tooluse-ja: correct "3776メートル" — メ is \w in Python re, so the old
    # anchor refused needle "3776". Now it matches (メ is not an ASCII word char).
    task = _task(answer_substrings=["3776", "メートル", "富士"])
    body = "富士山の標高は3776メートルです。"
    out = multilingual_substring(_run(body), task)
    assert out.passed is True
    assert out.score == 1.0


def test_digit_needle_matches_across_comma_separator_reason_ja_3776() -> None:
    # tooluse-ja seed 1 answered "3,776メートル" (comma thousands separator)
    # with a correct ja.wikipedia.org citation from memory; needle "3776"
    # must match across the comma.
    task = _task(answer_substrings=["3776", "メートル"])
    out = multilingual_substring(_run("標高は3,776メートル、富士山。"), task)
    assert out.passed is True
    assert out.score == 1.0


def test_digit_needle_matches_across_thin_space_separator() -> None:
    # French-style grouping with a narrow no-break space (U+202F): "3 776".
    task = _task(answer_substrings=["3776"])
    body = f"La hauteur est de 3{chr(0x202F)}776 mètres."
    out = multilingual_substring(_run(body), task)
    assert out.passed is True


def test_digit_needle_still_blocked_inside_longer_number() -> None:
    # Anchoring must still refuse "121" inside "1210" (0 is an ASCII word char),
    # otherwise the CJK relaxation would over-match adjacent digits.
    task = _task(answer_substrings=["121"])
    out = multilingual_substring(_run("the shelf holds 1210 books"), task)
    assert out.passed is False
    assert out.score == 0.0


def test_digit_needle_not_folded_across_decimal_point() -> None:
    # '.' is NOT a grouping separator here (decimal-ambiguous); "3776" must not
    # be manufactured from "3.776" by separator folding.
    task = _task(answer_substrings=["3776"])
    out = multilingual_substring(_run("the ratio was 3.776 to one"), task)
    assert out.passed is False


def test_latin_needle_matches_before_cjk_script() -> None:
    # A Latin proper-noun needle adjacent to CJK must anchor-match: "Eiffel"
    # directly followed by an ideograph is a complete token.
    task = _task(answer_substrings=["Eiffel"])
    out = multilingual_substring(_run("エッフェル塔 (Eiffel塔) は330メートル"), task)
    assert out.passed is True


def test_strip_digit_group_separators_leaves_decimal_point() -> None:
    assert _strip_digit_group_separators("3,776") == "3776"
    assert _strip_digit_group_separators("1,234,567") == "1234567"
    assert _strip_digit_group_separators("3.14") == "3.14"
    # Separators not between two digits are left alone.
    assert _strip_digit_group_separators("a, b") == "a, b"


def test_filters_non_string_entries() -> None:
    # `answer_substrings: ["330", 330]` — int entry is filtered, "330" still matches.
    task = TaskRow(
        task_id=1,
        suite="x",
        slug="t",
        category=None,
        difficulty=None,
        payload={
            "rubric": {
                "type": "llm_judge",
                "answer_substrings": ["330", 330, ""],
            }
        },
    )
    out = multilingual_substring(_run("height 330 meters"), task)
    assert out.passed is True
    assert out.metadata["required_substrings"] == ["330"]
