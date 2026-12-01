"""Back-compat wrapper — the persistence gate now lives in the unified linter.

The four gate linters were merged into ``scripts/lint_lab_gates.py`` (one AST
pass, one report, one exemption syntax). This shim is kept because
``~/scripts/lab-dispatch`` invokes it by name; it forces the ``persistence``
gate on every path passed. New code should call ``lint_lab_gates.py`` directly.

Exemption: ``# LAB_GATES: exempt=persistence reason=...`` or the legacy
``# EXP_PERSISTENCE_EXEMPT`` marker (both honored).
"""

from __future__ import annotations

import sys

from lint_lab_gates import main

if __name__ == "__main__":
    raise SystemExit(main(["--gate", "persistence", *sys.argv[1:]]))
