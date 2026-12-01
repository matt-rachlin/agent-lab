# LABJOBS_EXEMPT
# EXP_PERSISTENCE_EXEMPT
"""Smoke 4: per-pair eval on the real criticbench-stub heldout, 5 pairs only.

Each pair gets its own signal.alarm timeout so we can identify whether
ALL real pairs work, or specific ones hang.
"""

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


def with_timeout(label, fn, seconds=120):
    def _h(s, f):
        raise TimeoutError(f"{label}: {seconds}s")

    signal.signal(signal.SIGALRM, _h)
    signal.alarm(seconds)
    t0 = time.monotonic()
    try:
        r = fn()
        print(f"[smoke4] {label}: OK in {time.monotonic() - t0:.1f}s", flush=True)
        return r
    except Exception as exc:
        print(
            f"[smoke4] {label}: FAIL {time.monotonic() - t0:.1f}s: {type(exc).__name__}: {exc}",
            flush=True,
        )
        return None
    finally:
        signal.alarm(0)


dspy.settings.configure(lm=_build_lm())
print("[smoke4] dspy configured", flush=True)

# Use real heldout pairs
pairs_obj = load_pairs()
_train, _dev, test = stratified_split(pairs_obj)
heldout = [dataclasses.asdict(p) for p in test]
print(f"[smoke4] heldout n={len(heldout)} — testing first 5 individually", flush=True)

verifier = build_compiled_verifier(instruction_index=7)
print("[smoke4] verifier built with instruction 7", flush=True)

for i in range(min(5, len(heldout))):
    pair = heldout[i]
    slug = pair.get("slug", f"pair{i}")
    cand_len = len(pair.get("candidate_answer", ""))
    print(f"[smoke4] pair {i} slug={slug} cand_len={cand_len}", flush=True)
    result = with_timeout(
        f"  pair{i}", lambda p=pair: score_battery([p], verifier=verifier), seconds=120
    )
    if result:
        pp = result.get("per_pair", [{}])[0]
        print(
            f"[smoke4]   verdict={pp.get('verdict')!r} flagged={pp.get('flagged')} reason_len={len(str(pp.get('reason', '')))}",
            flush=True,
        )

print("[smoke4] done", flush=True)
