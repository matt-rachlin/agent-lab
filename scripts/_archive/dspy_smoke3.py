# LABJOBS_EXEMPT
# EXP_PERSISTENCE_EXEMPT
"""Smoke 3: reproduce exp043b's post-paraphrase flow at small scale."""

import signal
import sys
import time

sys.path.insert(0, "/lab/code/scripts")
sys.path.insert(0, "/lab/code/packages/lab-bodies/src")
sys.path.insert(0, "/lab/code/packages/lab-platform/src")

import dspy
from exp043_evaluate import build_compiled_verifier, score_battery
from exp043_mipro import _build_lm

from lab.platform.labjobs import Job
from lab.platform.litellm_client import lab_completion


def with_timeout(label, fn, seconds=90):
    def _h(s, f):
        raise TimeoutError(f"{label}: {seconds}s")

    signal.signal(signal.SIGALRM, _h)
    signal.alarm(seconds)
    t0 = time.monotonic()
    try:
        r = fn()
        print(f"[smoke3] {label}: OK in {time.monotonic() - t0:.1f}s", flush=True)
        return r
    except Exception as exc:
        print(
            f"[smoke3] {label}: FAIL in {time.monotonic() - t0:.1f}s: {type(exc).__name__}: {exc}",
            flush=True,
        )
        return None
    finally:
        signal.alarm(0)


# Match exp043b's structure
dspy.settings.configure(lm=_build_lm())
print("[smoke3] dspy configured", flush=True)

with Job("smoke3-test") as job:
    bar = job.bar("steps", total=5)

    # Step 1: paraphrase-equivalent — 3 lab_completion calls (not 40, just enough to leave state)
    print("[smoke3] 1: 3 lab_completion calls (mimic paraphrase phase)", flush=True)
    for i in range(3):
        with_timeout(
            f"  para{i}",
            lambda i=i: lab_completion(
                model="kimi-k2.6-cloud",
                messages=[{"role": "user", "content": f"Reply OK (call {i})"}],
                actor="smoke3",
                purpose="post-paraphrase repro",
                temperature=0.7,
                max_tokens=10,
                timeout_sec=60,
            ),
            seconds=70,
        )
        bar.update(i + 1, message=f"para{i}")

    # Step 2: build_compiled_verifier with instruction 7 (the F-034 lift index)
    print("[smoke3] 2: build_compiled_verifier(7)", flush=True)
    verifier = with_timeout(
        "  build_compiled", lambda: build_compiled_verifier(instruction_index=7), seconds=30
    )
    bar.update(4, message="built")

    # Step 3: One score_battery call on ONE pair (instead of 40)
    print("[smoke3] 3: score_battery on 1 pair", flush=True)
    one_pair = [
        {
            "slug": "smoke3-test",
            "problem": "What is the capital of France?",
            "candidate_answer": "Paris is the capital of France.",
            "has_flaw": False,
            "flaw_type": "",
        }
    ]
    result = with_timeout(
        "  score_battery", lambda: score_battery(one_pair, verifier=verifier), seconds=120
    )
    bar.update(5, message="scored")
    if result:
        print(f"[smoke3] result keys: {list(result.keys())}", flush=True)
        print(
            f"[smoke3] precision={result.get('precision')} recall={result.get('recall')}",
            flush=True,
        )
        print(f"[smoke3] per_pair[0]: {result.get('per_pair', [{}])[0]}", flush=True)

print("[smoke3] done", flush=True)
