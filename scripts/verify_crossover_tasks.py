#!/usr/bin/env python
"""Acceptance gate for the pbs-crossover-pilot-v0.1 suite (EXP-075).

For each of the 4 crossover tasks this:

  1. loads the suite via ``lab.tasks.registry.load_tasks``;
  2. builds a WRONG snapshot  = the starting ``sandbox.workspace_files`` unchanged;
  3. builds a CORRECT snapshot = ``workspace_files`` with the intended change
     applied (the corrected file bodies are written INLINE below);
  4. scores each snapshot with ``_eval_integration_pytest`` (the same hidden
     pytest gate the harness runs);
  5. ASSERTS wrong -> 0.0 and correct -> 1.0 for every task; and
  6. prints the tiktoken ``cl100k_base`` token total (workspace_files + input)
     and checks LL/HL <= ~2500, LH/HH >= ~13000.

A task that cannot separate correct from wrong is a bug. Run:

    cd /data/lab/code && .venv/bin/python scripts/verify_crossover_tasks.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import tiktoken

from lab.inspect_bridge.scorer import _eval_integration_pytest
from lab.tasks.registry import Task, load_tasks

SUITE = Path("tasks/pbs-crossover-pilot-v0.1/crossover.yaml")

# Context-axis expectations (cl100k_base tokens over workspace_files + input).
LOW_CTX_MAX = 2500
HIGH_CTX_MIN = 13000

# ---------------------------------------------------------------------------
# CORRECT file bodies (only the files the intended change touches). Each maps
# a workspace-relative path to the fully-corrected source. Applied on top of
# the starting workspace_files to build the CORRECT snapshot.
# ---------------------------------------------------------------------------

CORRECT: dict[str, dict[str, str]] = {
    # xc-LL: implement the 3 independent functions.
    "xc-LL": {
        "strkit/casing.py": (
            "def to_snake(name: str) -> str:\n"
            '    """Convert a CamelCase/mixedCase identifier to snake_case."""\n'
            "    out: list[str] = []\n"
            "    for i, ch in enumerate(name):\n"
            "        if ch.isupper() and i > 0:\n"
            '            out.append("_")\n'
            "        out.append(ch.lower())\n"
            '    return "".join(out)\n'
        ),
        "strkit/checksum.py": (
            "def luhn_valid(number: str) -> bool:\n"
            '    """Return True iff the digit string passes the Luhn checksum."""\n'
            "    digits = [int(c) for c in number if c.isdigit()]\n"
            "    total = 0\n"
            "    for i, d in enumerate(reversed(digits)):\n"
            "        if i % 2 == 1:\n"
            "            d *= 2\n"
            "            if d > 9:\n"
            "                d -= 9\n"
            "        total += d\n"
            "    return total % 10 == 0\n"
        ),
        "strkit/parens.py": (
            "def is_balanced(s: str) -> bool:\n"
            '    """Return True iff all (), [], {} are matched and nested."""\n'
            '    pairs = {")": "(", "]": "[", "}": "{"}\n'
            "    stack: list[str] = []\n"
            "    for ch in s:\n"
            '        if ch in "([{":\n'
            "            stack.append(ch)\n"
            '        elif ch in ")]}":\n'
            "            if not stack or stack.pop() != pairs[ch]:\n"
            "                return False\n"
            "    return not stack\n"
        ),
    },
    # xc-LH: implement the 8 independent ops.
    "xc-LH": {
        "analytics/ops/mae.py": (
            "def mean_absolute_error(a: list[float], b: list[float]) -> float:\n"
            '    """Mean of |a[i] - b[i]| over the paired sequences (equal length)."""\n'
            "    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)\n"
        ),
        "analytics/ops/clamp.py": (
            "def clamp(x: float, lo: float, hi: float) -> float:\n"
            '    """Return x constrained to the inclusive range [lo, hi]."""\n'
            "    return max(lo, min(hi, x))\n"
        ),
        "analytics/ops/moving_average.py": (
            "def moving_average(xs: list[float], k: int) -> list[float]:\n"
            '    """Averages of each consecutive window of size k; length len(xs)-k+1."""\n'
            "    return [sum(xs[i : i + k]) / k for i in range(len(xs) - k + 1)]\n"
        ),
        "analytics/ops/minmax.py": (
            "def minmax_normalize(xs: list[float]) -> list[float]:\n"
            '    """Min-max scale to [0, 1]; all-equal input maps to all zeros."""\n'
            "    lo, hi = min(xs), max(xs)\n"
            "    span = hi - lo\n"
            "    if span == 0:\n"
            "        return [0.0 for _ in xs]\n"
            "    return [(x - lo) / span for x in xs]\n"
        ),
        "analytics/ops/dot.py": (
            "def dot(a: list[float], b: list[float]) -> float:\n"
            '    """Dot product of two equal-length vectors."""\n'
            "    return sum(x * y for x, y in zip(a, b))\n"
        ),
        "analytics/ops/median.py": (
            "def median(xs: list[float]) -> float:\n"
            '    """Median of xs; mean of the two central values when length is even."""\n'
            "    s = sorted(xs)\n"
            "    n = len(s)\n"
            "    mid = n // 2\n"
            "    if n % 2 == 1:\n"
            "        return float(s[mid])\n"
            "    return (s[mid - 1] + s[mid]) / 2\n"
        ),
        "analytics/ops/chunk.py": (
            "def chunk(xs: list, size: int) -> list[list]:\n"
            '    """Split xs into consecutive sublists of length size (last may be short)."""\n'
            "    return [xs[i : i + size] for i in range(0, len(xs), size)]\n"
        ),
        "analytics/ops/dedupe.py": (
            "def dedupe_stable(xs: list) -> list:\n"
            '    """Remove duplicates, preserving first-occurrence order."""\n'
            "    seen: set = set()\n"
            "    out: list = []\n"
            "    for x in xs:\n"
            "        if x not in seen:\n"
            "            seen.add(x)\n"
            "            out.append(x)\n"
            "    return out\n"
        ),
    },
    # xc-HL: thread discount_pct through dataclass -> parser -> total.
    "xc-HL": {
        "invoicepkg/line.py": (
            "from dataclasses import dataclass\n"
            "\n"
            "\n"
            "@dataclass\n"
            "class LineItem:\n"
            "    name: str\n"
            "    qty: int\n"
            "    unit_price_cents: int\n"
            "    discount_pct: float\n"
        ),
        "invoicepkg/parse.py": (
            "from invoicepkg.line import LineItem\n"
            "\n"
            "\n"
            "def parse(d: dict) -> LineItem:\n"
            "    return LineItem(\n"
            '        name=d["name"],\n'
            '        qty=d["qty"],\n'
            '        unit_price_cents=d["unit_price_cents"],\n'
            '        discount_pct=d["discount_pct"],\n'
            "    )\n"
        ),
        "invoicepkg/total.py": (
            "from invoicepkg.line import LineItem\n"
            "\n"
            "\n"
            "def line_total_cents(item: LineItem) -> int:\n"
            "    gross = item.qty * item.unit_price_cents\n"
            "    return round(gross * (1 - item.discount_pct / 100))\n"
        ),
    },
    # xc-HH: thread currency through dataclass -> parser -> fx -> aggregate.
    "xc-HH": {
        "ledger/entry.py": (
            "from dataclasses import dataclass\n"
            "\n"
            "\n"
            "@dataclass\n"
            "class Entry:\n"
            "    account: str\n"
            "    amount_cents: int\n"
            "    currency: str\n"
        ),
        "ledger/parse.py": (
            "from ledger.entry import Entry\n"
            "\n"
            "\n"
            "def parse_entry(d: dict) -> Entry:\n"
            "    return Entry(\n"
            '        account=d["account"],\n'
            '        amount_cents=d["amount_cents"],\n'
            '        currency=d["currency"],\n'
            "    )\n"
        ),
        "ledger/fx.py": (
            "# Multiply an amount by its currency's rate to get USD cents.\n"
            'RATES = {"USD": 1.0, "EUR": 1.1, "GBP": 1.25}\n'
            "\n"
            "\n"
            "def to_usd_cents(amount_cents: int, currency: str) -> int:\n"
            '    """Convert amount_cents in the given currency to USD cents."""\n'
            "    return round(amount_cents * RATES[currency])\n"
        ),
        "ledger/aggregate.py": (
            "from ledger.fx import to_usd_cents\n"
            "from ledger.parse import parse_entry\n"
            "\n"
            "\n"
            "def total_usd_cents(records: list[dict]) -> int:\n"
            '    """Sum every record. Must total in USD via the fx conversion."""\n'
            "    total = 0\n"
            "    for d in records:\n"
            "        entry = parse_entry(d)\n"
            "        total += to_usd_cents(entry.amount_cents, entry.currency)\n"
            "    return total\n"
        ),
    },
}


def _wrong_snapshot(task: Task) -> dict[str, str]:
    """Starting workspace_files unchanged."""
    assert task.sandbox is not None
    return dict(task.sandbox["workspace_files"])


def _correct_snapshot(task: Task) -> dict[str, str]:
    """Starting workspace_files with the intended change applied."""
    snap = _wrong_snapshot(task)
    overrides = CORRECT[task.slug]
    for path in overrides:
        if path not in snap:
            raise SystemExit(f"{task.slug}: correct override {path!r} not in workspace_files")
    snap.update(overrides)
    return snap


def _token_total(task: Task) -> int:
    enc = tiktoken.get_encoding("cl100k_base")
    assert task.sandbox is not None
    n = len(enc.encode(task.input))
    for body in task.sandbox["workspace_files"].values():
        n += len(enc.encode(body if isinstance(body, str) else str(body)))
    return n


CTX_BOUND = {
    "xc-LL": ("low", LOW_CTX_MAX),
    "xc-HL": ("low", LOW_CTX_MAX),
    "xc-LH": ("high", HIGH_CTX_MIN),
    "xc-HH": ("high", HIGH_CTX_MIN),
}


def main() -> int:
    tasks = {t.slug: t for t in load_tasks(SUITE)}
    expected = ["xc-LL", "xc-LH", "xc-HL", "xc-HH"]
    missing = [s for s in expected if s not in tasks]
    if missing:
        raise SystemExit(f"suite missing slugs: {missing}")

    failures: list[str] = []

    print("=" * 72)
    print("DISCRIMINATION (integration_pytest: wrong must be 0.0, correct 1.0)")
    print("=" * 72)
    print(f"{'slug':8} {'wrong':>6} {'correct':>8}  verdict")
    print("-" * 72)
    for slug in expected:
        task = tasks[slug]
        pred = task.success_predicate
        assert pred is not None
        w_score, w_expl = _eval_integration_pytest(pred, _wrong_snapshot(task))
        c_score, c_expl = _eval_integration_pytest(pred, _correct_snapshot(task))
        ok = w_score == 0.0 and c_score == 1.0
        print(f"{slug:8} {w_score:>6.1f} {c_score:>8.1f}  {'PASS' if ok else 'FAIL'}")
        if not ok:
            failures.append(slug)
            if w_score != 0.0:
                print(f"    ! wrong scored {w_score} (expected 0.0): {w_expl[:400]}")
            if c_score != 1.0:
                print(f"    ! correct scored {c_score} (expected 1.0): {c_expl[:400]}")

    print()
    print("=" * 72)
    print("CONTEXT SIZE (cl100k_base tokens over workspace_files + input)")
    print("=" * 72)
    print(f"{'slug':8} {'tokens':>8} {'axis':>6} {'bound':>16}  verdict")
    print("-" * 72)
    for slug in expected:
        task = tasks[slug]
        n = _token_total(task)
        axis, bound = CTX_BOUND[slug]
        if axis == "low":
            ok = n <= bound
            bstr = f"<= {bound}"
        else:
            ok = n >= bound
            bstr = f">= {bound}"
        print(f"{slug:8} {n:>8} {axis:>6} {bstr:>16}  {'PASS' if ok else 'FAIL'}")
        if not ok:
            failures.append(f"{slug}-tokens")

    print()
    if failures:
        print(f"RESULT: FAIL ({len(failures)} problem(s): {failures})")
        return 1
    print("RESULT: PASS — all 4 tasks discriminate and hit their context-size bounds.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
