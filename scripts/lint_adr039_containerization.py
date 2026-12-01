#!/usr/bin/env python
# LAB_GATES: exempt=containerization reason=references agent-surface patterns as data, not an agent
"""Back-compat wrapper — the ADR-039 gate now lives in the unified linter.

The four gate linters were merged into ``scripts/lint_lab_gates.py`` (one AST
pass, one report, one exemption syntax). This shim is kept for anything that
invokes it by name; it forces the ``containerization`` gate on every path
passed. New code should call ``lint_lab_gates.py`` directly.

Exemption: ``# LAB_GATES: exempt=containerization reason=...`` or the legacy
``# ADR039_EXEMPT`` marker (both honored).
"""

from __future__ import annotations

import sys

from lint_lab_gates import main

if __name__ == "__main__":
    raise SystemExit(main(["--gate", "containerization", *sys.argv[1:]]))
