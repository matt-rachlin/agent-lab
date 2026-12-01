# LABJOBS_EXEMPT
# EXP_PERSISTENCE_EXEMPT
"""Smoke 2: pinpoint the ChainOfThought hang.

Tests in order:
  A. dspy.Predict(VerifierSignature) with one tiny example.
  B. dspy.ChainOfThought(VerifierSignature) with one tiny example.

Each is wrapped in a 60s timeout via signal.alarm.
"""

import signal
import sys
import time

sys.path.insert(0, "/lab/code/scripts")
sys.path.insert(0, "/lab/code/packages/lab-bodies/src")

import dspy
from exp043_mipro import _build_lm

from lab.bodies.dspy_compile_target.body import get_compile_target_cls, get_signature


def with_timeout(label, fn, seconds=60):
    def _h(signum, frame):
        raise TimeoutError(f"{label}: exceeded {seconds}s")

    signal.signal(signal.SIGALRM, _h)
    signal.alarm(seconds)
    t0 = time.monotonic()
    try:
        result = fn()
        print(f"[smoke2] {label}: OK in {time.monotonic() - t0:.1f}s", flush=True)
        return result
    except TimeoutError:
        print(f"[smoke2] {label}: TIMEOUT after {time.monotonic() - t0:.1f}s", flush=True)
        return None
    except Exception as exc:
        print(
            f"[smoke2] {label}: FAIL in {time.monotonic() - t0:.1f}s: {type(exc).__name__}: {exc}",
            flush=True,
        )
        return None
    finally:
        signal.alarm(0)


lm = _build_lm()
dspy.settings.configure(lm=lm)
print(f"[smoke2] LM configured, model={lm.model}", flush=True)

VerifierSignature = get_signature()
Student = get_compile_target_cls()

inputs = dict(  # noqa: C408
    question="What is the capital of France?",
    answer="The capital of France is Paris.",
    citations="",
)

# A: Predict
print("[smoke2] A: building dspy.Predict(VerifierSignature)", flush=True)
predict = dspy.Predict(VerifierSignature)
print("[smoke2] A: calling Predict(...)", flush=True)
with_timeout("A predict", lambda: predict(**inputs), seconds=60)

# B: ChainOfThought
print("[smoke2] B: building dspy.ChainOfThought(VerifierSignature)", flush=True)
cot = dspy.ChainOfThought(VerifierSignature)
print("[smoke2] B: calling ChainOfThought(...)", flush=True)
with_timeout("B cot", lambda: cot(**inputs), seconds=120)

# C: CompileTargetVerifier (Student)
print("[smoke2] C: building Student()", flush=True)
student = Student()
print("[smoke2] C: calling student(...)", flush=True)
with_timeout("C student", lambda: student(**inputs), seconds=120)

print("[smoke2] done", flush=True)
