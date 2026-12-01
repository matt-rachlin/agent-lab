"""lab.bodies.test_writer — coverage-gated iterative test generation (Cover-Agent).

Cover-Agent-style body (Qodo, 2024): given a source file under test plus an
optional existing test file, generate candidate tests one at a time, run
them via an injected :class:`TestRunner`, and discard any test that:

1. Fails to pass, OR
2. Does not improve line coverage over the running baseline.

The loop terminates when ``final_coverage >= target_coverage`` or when
``max_attempts`` is reached. The body NEVER writes files to disk —
generated tests are returned as strings; persistence is the caller's
choice.

Reuses the :class:`TestRunner` protocol shape from
:mod:`lab.bodies.agentless`: both bodies want "given a workspace + a
candidate diff/test, run pytest and report results". For the test_writer
case the "patch" payload is the candidate test source, and the runner
additionally reports current coverage so the body can compute deltas.

Required by EXP-041 (verifier-in-loop composition with ``coder``).
"""

from lab.bodies._archive.test_writer.body import (
    GeneratedTest,
    TestRunner,
    TestWriterConfig,
    TestWriterResult,
    test_writer,
)

__all__ = [
    "GeneratedTest",
    "TestRunner",
    "TestWriterConfig",
    "TestWriterResult",
    "test_writer",
]
