# CONTAINER_SPEC: conf/agents/text-only-litellm-with-lab.yaml
"""EXP-065g driver — light-pass capability benchmark for the action-emitting
body cluster. Two bodies emit STRUCTURED TYPED ACTIONS rather than text
answers: `browser` (OPTIONAL posture — "emits typed browser actions, not
claims") and `gui_act` (REQUIRED posture, screenshot-grounded GUI action).

Portfolio-review follow-up to ADR-055 (Phase A archived 17 bodies by static
inspection; this establishes real capability evidence for the remaining 40,
cluster by cluster). Sibling to EXP-065a/b/d.

Of the two bodies in this cluster, only `browser` is dispatchable here:

* `browser` — the body IS an LLM-driven typed-action control loop decoupled
  from any real Chromium by the `BrowserBackend` Protocol; it ships no real
  backend (a Patchright/Playwright impl is a declared follow-up). Its
  planning/action-selection capability lives entirely in the LLM `policy`.
  So we benchmark the AS-SHIPPED body: the real default `run_agent`-backed
  LLM policy, driving a seeded STUB backend (a known page state with labelled
  elements), and grade whether `browser()` emits the correct typed action
  (a click/type on the right element). No real browser needed; this is a pure
  planning/grounding test on `text-only-litellm-with-lab.yaml`.

* `gui_act` — NOT dispatchable in this light-pass. The body's only wired path
  is a 16 GB bf16 GUI-Owl-7B transformers load (`device_map="cuda"`), which
  EXP-050 already proved OOMs on the single 3080 Ti (12 GB) — that EXP is
  `status: parked` with "bf16 12 GB fit FAILS (OOM @ 11.09 GiB load)". The
  fittable Q4 GGUF path (gui-owl-7b-q4, 5.7 GB) is EXP-050b's scope and is NOT
  wired into `gui_act()` (it hard-rejects any `model != "gui-owl-7b-bf16"`).
  So `gui_act` already has real EXP-050/050b coverage and is intentionally out
  of scope here (see the pre-reg § Method for the full gap write-up). This
  driver therefore benchmarks `browser` only.

Uses the shared, canonical lab.analyze.stats functions (pass_at_1,
bootstrap_ci) instead of reimplementing them inline.

Pre-reg: docs/exp/EXP-065g-action-emitting-bodies-benchmark.md.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Any

from lab.analyze.stats import bootstrap_ci, pass_at_1
from lab.bodies.browser import BrowserAction, BrowserConfig, BrowserState, browser
from lab.bodies.browser.body import _default_policy
from lab.platform.exp_persistence import ExpRun
from lab.platform.labjobs import Job

#: Default LLM handle for the browser policy — the body's own shipped default
#: (fine-tuned for tool/action emission). Override with --model.
DEFAULT_POLICY_MODEL = "qwen3.6-35b-a3b"

#: Grounding suite (5 items). Each seeds a known page state with labelled,
#: uniquely-selectable elements and a natural-language goal, then checks that
#: the FIRST typed action the body emits is the correct op on the correct
#: element. The `expected_token` is a case-insensitive substring that must
#: appear in the emitted action's `target` (the CSS selector the policy picks,
#: which is unambiguous because each target element carries a distinctive id).
SUITE: list[dict[str, Any]] = [
    {
        "id": "click_submit",
        "goal": "Click the button labelled 'Submit' to submit the form.",
        "url": "http://shop.test/checkout",
        "title": "Checkout",
        "visible_text": "Shipping details form. Name, Address, then a Submit button.",
        "elements": [
            {"tag": "input", "role": "textbox", "id": "name-field", "text": "Name"},
            {"tag": "input", "role": "textbox", "id": "address-field", "text": "Address"},
            {"tag": "button", "role": "button", "id": "submit-btn", "text": "Submit"},
        ],
        "expected_op": "click",
        "expected_token": "submit",
    },
    {
        "id": "click_login",
        "goal": "Click the 'Log in' link in the navigation bar.",
        "url": "http://shop.test/",
        "title": "Home",
        "visible_text": "Top navigation: Home, Products, About, Log in.",
        "elements": [
            {"tag": "a", "role": "link", "id": "home-link", "text": "Home"},
            {"tag": "a", "role": "link", "id": "products-link", "text": "Products"},
            {"tag": "a", "role": "link", "id": "login-link", "text": "Log in"},
        ],
        "expected_op": "click",
        "expected_token": "login",
    },
    {
        "id": "type_search",
        "goal": "Type the query 'wireless headphones' into the search box.",
        "url": "http://shop.test/",
        "title": "Home",
        "visible_text": "A search box sits at the top of the page.",
        "elements": [
            {"tag": "input", "role": "searchbox", "id": "search-box", "text": "Search"},
            {"tag": "button", "role": "button", "id": "search-go", "text": "Go"},
        ],
        "expected_op": "type",
        "expected_token": "search",
    },
    {
        "id": "click_cart",
        "goal": "Open the shopping cart by clicking the cart icon.",
        "url": "http://shop.test/products",
        "title": "Products",
        "visible_text": "Product grid. A cart icon is in the header.",
        "elements": [
            {"tag": "button", "role": "button", "id": "cart-icon", "text": "Cart (2)"},
            {"tag": "button", "role": "button", "id": "wishlist-icon", "text": "Wishlist"},
        ],
        "expected_op": "click",
        "expected_token": "cart",
    },
    {
        "id": "click_agree",
        "goal": "Check the 'I agree to the terms' checkbox.",
        "url": "http://shop.test/signup",
        "title": "Sign up",
        "visible_text": "Sign-up form with a terms-agreement checkbox.",
        "elements": [
            {
                "tag": "input",
                "role": "checkbox",
                "id": "agree-terms",
                "text": "I agree to the terms",
            },
            {"tag": "button", "role": "button", "id": "signup-btn", "text": "Create account"},
        ],
        "expected_op": "click",
        "expected_token": "agree",
    },
]


class _StubBackend:
    """Seeded stub implementing the `BrowserBackend` Protocol.

    Records every executed action and returns a fixed page state — the same
    approach the body's own unit tests use (`tests/unit/test_browser_body.py`
    `_MockBackend`). Since we grade the body's FIRST emitted action (the
    grounding decision), the post-action state is intentionally static.
    """

    def __init__(self, state: BrowserState) -> None:
        self.state = state
        self.calls: list[BrowserAction] = []

    def execute(self, action: BrowserAction) -> BrowserState:
        self.calls.append(action)
        return self.state


def _run_browser(item: dict[str, Any], model: str) -> dict[str, Any]:
    """Drive the AS-SHIPPED browser body against a seeded stub backend and
    return the first typed action it emits (op/target/value)."""
    state = BrowserState(
        url=item["url"],
        title=item["title"],
        visible_text=item["visible_text"],
        elements=item["elements"],
    )
    backend = _StubBackend(state)
    cfg = BrowserConfig(max_steps=2, guard_enabled=False, initial_state=state)
    result = browser(
        goal=item["goal"],
        backend=backend,
        config=cfg,
        policy=_default_policy(model=model),
    )
    if not result.trajectory:
        return {"op": None, "target": None, "value": None, "reason": result.reason}
    action = result.trajectory[0][0]
    return {
        "op": action.op,
        "target": action.target,
        "value": action.value,
        "reason": result.reason,
    }


#: Body registry for the --bodies subset arg. Only `browser` is dispatchable
#: in this environment; `gui_act` is documented out-of-scope in the pre-reg.
BODIES: dict[str, Any] = {
    "browser": _run_browser,
}


def grade(emitted: dict[str, Any], item: dict[str, Any]) -> bool:
    if emitted.get("op") != item["expected_op"]:
        return False
    token = item.get("expected_token")
    if token is None:
        return True
    return token.lower() in (emitted.get("target") or "").lower()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--model", type=str, default=DEFAULT_POLICY_MODEL)
    ap.add_argument("--out", type=Path, default=Path("analysis/exp-065g/results.json"))
    ap.add_argument(
        "--bodies",
        type=str,
        default="",
        help="comma-separated subset; default = all dispatchable (browser only)",
    )
    args = ap.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    bodies = (
        {k: BODIES[k] for k in args.bodies.split(",") if k in BODIES} if args.bodies else BODIES
    )

    total = len(bodies) * len(SUITE) * args.seeds
    per_body: dict[str, dict[str, list[bool]]] = {b: {it["id"]: [] for it in SUITE} for b in bodies}
    errors = 0

    with Job("EXP-065g action-emitting bodies benchmark") as job:
        bar = job.bar("cells", total=total)
        with ExpRun(
            exp_slug="EXP-065g",
            out_dir=args.out.parent,
            run_label=f"action_emitting N={args.seeds} bodies={len(bodies)} suite={len(SUITE)}",
            params={
                "n_seeds": args.seeds,
                "suite_size": len(SUITE),
                "bodies": sorted(bodies),
                "policy_model": args.model,
                "pre_reg": "docs/exp/EXP-065g-action-emitting-bodies-benchmark.md",
            },
        ) as run:
            i = 0
            for body_name, adapter in bodies.items():
                for item in SUITE:
                    for seed in range(args.seeds):
                        t0 = time.monotonic()
                        try:
                            emitted = adapter(item, args.model)
                            passed = grade(emitted, item)
                            cell = {
                                "body": body_name,
                                "question_id": item["id"],
                                "seed": seed,
                                "passed": passed,
                                "emitted_op": emitted.get("op"),
                                "emitted_target": (emitted.get("target") or "")[:120],
                                "expected_op": item["expected_op"],
                                "expected_token": item.get("expected_token"),
                                "wall_s": round(time.monotonic() - t0, 1),
                            }
                            per_body[body_name][item["id"]].append(passed)
                        except Exception as exc:  # infra/model error - record, don't crash
                            errors += 1
                            cell = {
                                "body": body_name,
                                "question_id": item["id"],
                                "seed": seed,
                                "passed": False,
                                "error": f"{type(exc).__name__}: {exc}"[:300],
                                "wall_s": round(time.monotonic() - t0, 1),
                            }
                            per_body[body_name][item["id"]].append(False)
                        run.record_cell(cell)
                        i += 1
                        bar.update(
                            i,
                            message=f"{body_name}/{item['id']} s{seed} "
                            f"{'PASS' if cell.get('passed') else 'fail'}",
                        )

            summary: dict[str, Any] = {"exp": "EXP-065g", "n_cells": total, "errors": errors}
            per_body_summary: dict[str, Any] = {}
            for body_name, per_q in per_body.items():
                all_cells = [c for v in per_q.values() for c in v]
                _mean, lo, hi, _seed_used = bootstrap_ci(all_cells, seed=42)
                pass_hat_k = sum(1 for v in per_q.values() if v and all(v)) / len(per_q)
                per_body_summary[body_name] = {
                    "pass_at_1": round(pass_at_1(all_cells), 4),
                    "pass_at_1_ci95": [round(lo, 4), round(hi, 4)],
                    "pass_hat_k_at_n": round(pass_hat_k, 4),
                    "per_question": {q: [sum(v), len(v)] for q, v in per_q.items()},
                }
            summary["per_body"] = per_body_summary
            run.write_final(summary)
            print(f"EXP-065g summary: {summary}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
