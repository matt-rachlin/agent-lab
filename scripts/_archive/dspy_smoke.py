# LABJOBS_EXEMPT
# EXP_PERSISTENCE_EXEMPT
"""Minimal test: can DSPy make a single LM call inside this container?"""

import os
import sys
import time

sys.path.insert(0, "/lab/code/scripts")
import dspy
from exp043_mipro import _build_lm

print(f"[smoke] LITELLM_URL={os.environ.get('LAB_LITELLM_URL')}", flush=True)
print("[smoke] building LM...", flush=True)
lm = _build_lm()
print("[smoke] configuring DSPy...", flush=True)
dspy.settings.configure(lm=lm)
print("[smoke] making one direct LM call...", flush=True)
t0 = time.monotonic()
try:
    result = lm("Reply with the single word OK.", max_tokens=8)
    print(f"[smoke] direct call OK in {time.monotonic() - t0:.1f}s: {result!r}", flush=True)
except Exception as exc:
    print(
        f"[smoke] direct call FAILED in {time.monotonic() - t0:.1f}s: {type(exc).__name__}: {exc}",
        flush=True,
    )
print("[smoke] done", flush=True)
