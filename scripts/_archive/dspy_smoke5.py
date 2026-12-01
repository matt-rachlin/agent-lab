# LABJOBS_EXEMPT
# EXP_PERSISTENCE_EXEMPT
"""Smoke 5: ALL 40 heldout pairs with per-pair timeout. Reproduce the hang."""

import dataclasses
import signal
import sys
import time

sys.path.insert(0, "/lab/code/scripts")
sys.path.insert(0, "/lab/code/packages/lab-bodies/src")
sys.path.insert(0, "/lab/code/packages/lab-platform/src")

import dspy
from exp043_evaluate import build_compiled_verifier, score_battery
from exp043_mipro import _build_lm, load_pairs, stratified_split


def with_timeout(label, fn, seconds=90):
    def _h(s, f):
        raise TimeoutError(f"{label}: {seconds}s")

    signal.signal(signal.SIGALRM, _h)
    signal.alarm(seconds)
    t0 = time.monotonic()
    try:
        r = fn()
        return time.monotonic() - t0, r
    except Exception as exc:
        return time.monotonic() - t0, ("FAIL", type(exc).__name__, str(exc))
    finally:
        signal.alarm(0)


dspy.settings.configure(lm=_build_lm())
print("[smoke5] dspy configured", flush=True)
pairs_obj = load_pairs()
_, _, test = stratified_split(pairs_obj)
heldout = [dataclasses.asdict(p) for p in test]
print(f"[smoke5] heldout n={len(heldout)}", flush=True)
verifier = build_compiled_verifier(instruction_index=7)
print("[smoke5] verifier built", flush=True)

n_ok = n_fail = 0
t_total = time.monotonic()
for i, pair in enumerate(heldout):
    elapsed, result = with_timeout(
        f"pair{i}", lambda p=pair: score_battery([p], verifier=verifier), seconds=90
    )
    if isinstance(result, tuple):
        print(
            f"[smoke5] pair{i:02d}/{len(heldout)} {elapsed:.1f}s FAIL: {result[1]}: {result[2][:80]}",
            flush=True,
        )
        n_fail += 1
    else:
        n_ok += 1
        if i < 10 or i % 5 == 0:
            print(f"[smoke5] pair{i:02d}/{len(heldout)} {elapsed:.1f}s OK", flush=True)
    if n_fail >= 3:
        print(f"[smoke5] STOPPING after 3 failures at pair{i}", flush=True)
        break

print(
    f"[smoke5] done ok={n_ok} fail={n_fail} total_wall={time.monotonic() - t_total:.1f}s",
    flush=True,
)
