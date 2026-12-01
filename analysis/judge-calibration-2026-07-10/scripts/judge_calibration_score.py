# LAB_GATES: exempt=all reason=sub-second offline scorer, no dispatch, no LLM calls
"""Score operator (human-oracle) grades against the glm-5.2-cloud judge.

Reads the filled ``grading-sheet.md`` + ``answers.json`` in the package root
and, per experiment, computes Pearson r (ratios), Cohen's kappa (binary
pass/fail derived from each item's gate threshold), n_oracle, and the verdict
against docs/protocols/judge-calibration.md section 4 bands:

- r >= 0.80 AND kappa >= 0.60  -> calibrated; judge verdicts stand
- r >= 0.60 AND kappa >= 0.40  -> CJE-style linear correction required
- below                        -> judge not usable; oracle re-judge required

Prints the exact text block to append to F-048 (EXP-024) and F-049 (EXP-025).

Usage:
    uv run python scripts/judge_calibration_score.py            # from package root
    uv run python scripts/judge_calibration_score.py --dir <package-root>
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ITEM_RE = re.compile(r"<!-- item: (?P<id>[\w.-]+) -->")
FIELD_RE = re.compile(
    r"^- operator_(?P<key>grounded|equivalent|total):\s*(?P<val>-?\d+)?\s*$",
    re.MULTILINE,
)

PASS_R, PASS_K = 0.80, 0.60
CJE_R, CJE_K = 0.60, 0.40


@dataclass
class Graded:
    item_id: str
    experiment: str
    gate: str
    threshold: float
    judge_ratio: float
    judge_pass: bool
    oracle_ratio: float
    oracle_pass: bool


def parse_sheet(text: str) -> dict[str, dict[str, int]]:
    """Return {item_id: {numerator, total}} for every fully-filled item."""
    out: dict[str, dict[str, int]] = {}
    matches = list(ITEM_RE.finditer(text))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        section = text[m.start() : end]
        fields: dict[str, int] = {}
        for fm in FIELD_RE.finditer(section):
            if fm.group("val") is not None:
                key = fm.group("key")
                fields["numerator" if key in ("grounded", "equivalent") else "total"] = int(
                    fm.group("val")
                )
        out[m.group("id")] = fields
    return out


def pearson_r(xs: list[float], ys: list[float]) -> float:
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    if sxx == 0 or syy == 0:
        return float("nan")
    return sxy / math.sqrt(sxx * syy)


def cohens_kappa(a: list[bool], b: list[bool]) -> float:
    n = len(a)
    po = sum(1 for x, y in zip(a, b, strict=True) if x == y) / n
    pa1, pb1 = sum(a) / n, sum(b) / n
    pe = pa1 * pb1 + (1 - pa1) * (1 - pb1)
    if pe == 1.0:
        return float("nan")
    return (po - pe) / (1 - pe)


def linreg(xs: list[float], ys: list[float]) -> tuple[float, float]:
    """Least-squares oracle = a*judge + b."""
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    a = sxy / sxx if sxx else float("nan")
    return a, my - a * mx


def fmt(v: float) -> str:
    return "undefined (zero variance)" if math.isnan(v) else f"{v:.4f}"


def band(r: float, k: float) -> str:
    if not math.isnan(r) and not math.isnan(k) and r >= PASS_R and k >= PASS_K:
        return "PASS"
    if not math.isnan(r) and not math.isnan(k) and r >= CJE_R and k >= CJE_K:
        return "CJE"
    return "FAIL"


def report_experiment(exp: str, finding: str, items: list[Graded], date: str) -> None:
    n = len(items)
    xs = [g.judge_ratio for g in items]
    ys = [g.oracle_ratio for g in items]
    jp = [g.judge_pass for g in items]
    op = [g.oracle_pass for g in items]
    r = pearson_r(xs, ys)
    k = cohens_kappa(jp, op)
    agree = sum(1 for x, y in zip(jp, op, strict=True) if x == y)
    verdict = band(r, k)

    print(f"\n{'=' * 72}\n{exp} ({finding}) — n_oracle = {n}")
    for gate in sorted({g.gate for g in items}):
        sub = [g for g in items if g.gate == gate]
        print(
            f"  {gate}: n={len(sub)}, judge mean "
            f"{sum(g.judge_ratio for g in sub) / len(sub):.4f}, oracle mean "
            f"{sum(g.oracle_ratio for g in sub) / len(sub):.4f}"
        )
    print(f"  Pearson r = {fmt(r)}")
    print(f"  Cohen kappa = {fmt(k)} (raw pass/fail agreement {agree}/{n})")
    if math.isnan(k):
        print("  NOTE: kappa undefined — both raters gave a single class. Report raw")
        print("  agreement and the class imbalance in the finding; do not claim kappa.")
    label = {
        "PASS": f"PASS — r >= {PASS_R} and kappa >= {PASS_K}: judge is calibrated; verdicts stand",
        "CJE": f"CJE BAND — r >= {CJE_R} and kappa >= {CJE_K}: apply linear correction",
        "FAIL": "FAIL — below CJE band: cloud-judge verdicts cannot support the claim; "
        "oracle re-judge of the full sweep required",
    }[verdict]
    print(f"  Protocol verdict: {label}")
    coeffs = ""
    if verdict == "CJE":
        a, b = linreg(xs, ys)
        coeffs = f" Correction (oracle = a*judge + b): a={a:.4f}, b={b:.4f}."
        print(f"  {coeffs.strip()}")

    print(f"\n--- Text to append to {finding} " + "-" * 30)
    print(
        f"""
> **{date} judge-calibration (protocol section 4, human oracle):** the
> glm-5.2-cloud verdicts behind this finding were graded blind against the
> human operator on n_oracle={n} items
> (`analysis/judge-calibration-2026-07-10/`). Pearson r = {fmt(r)},
> Cohen kappa = {fmt(k)} (raw agreement {agree}/{n}).
> Protocol verdict: **{verdict}**.{coeffs} This closes the
> "certified with no calibration" gap flagged in the 2026-07 review; the
> certified gate verdicts {"stand as reported" if verdict == "PASS" else "are adjusted/withdrawn per the protocol decision rule — see above"}."""
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--dir",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="package root containing grading-sheet.md and answers.json",
    )
    ap.add_argument("--date", default="2026-07-10", help="date stamp for the finding note")
    args = ap.parse_args()

    sheet_path = args.dir / "grading-sheet.md"
    answers_path = args.dir / "answers.json"
    graded_raw = parse_sheet(sheet_path.read_text(encoding="utf-8"))
    answers = json.loads(answers_path.read_text(encoding="utf-8"))["items"]

    missing = [i for i in answers if i not in graded_raw]
    unfilled = [
        i
        for i in answers
        if i in graded_raw and ("numerator" not in graded_raw[i] or "total" not in graded_raw[i])
    ]
    if missing:
        print(f"ERROR: {len(missing)} items missing from sheet: {missing[:5]} ...")
        return 1
    if unfilled:
        print(f"INCOMPLETE: {len(unfilled)} items not yet filled:")
        for i in unfilled:
            print(f"  - {i}")
        return 1

    graded: list[Graded] = []
    for item_id, ans in answers.items():
        num = graded_raw[item_id]["numerator"]
        tot = graded_raw[item_id]["total"]
        if tot <= 0 or num < 0 or num > tot:
            print(f"ERROR: {item_id}: invalid counts numerator={num} total={tot}")
            return 1
        ratio = num / tot
        thr = float(ans["threshold"])
        graded.append(
            Graded(
                item_id=item_id,
                experiment=str(ans["experiment"]),
                gate=str(ans["gate"]),
                threshold=thr,
                judge_ratio=float(ans["judge_ratio"]),
                judge_pass=bool(ans["judge_pass"]),
                oracle_ratio=ratio,
                oracle_pass=ratio >= thr,
            )
        )

    for exp, finding in (("EXP-024", "F-048"), ("EXP-025", "F-049")):
        items = [g for g in graded if g.experiment == exp]
        if items:
            report_experiment(exp, finding, items, args.date)
    return 0


if __name__ == "__main__":
    sys.exit(main())
