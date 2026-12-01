"""lab.bodies.stats_consultant — math/stats specialist body (Wave 1).

A body that wraps a math-reasoning model (mathstral / qwen2-math /
deepseek-r1) with a no-fs ``python_consult`` tool. Intended use is the
**outer generalist + inner math-specialist** shape from
[[runbook-math-reasoning-agent-shape]]: an orchestrating body delegates
a statistical sub-question to ``stats_consultant.consult``, which picks
the right test, runs scipy/numpy, and returns a structured
:class:`StatsConsultation`.

The body defaults to ``allow_side_effects = {read}`` so the
authority-union pattern (see [[runbook-authority-union-trust-pattern]])
keeps its effective tier at ``read``. The ``python_consult`` tool is
``side_effect="read"`` — it spawns ``python3 -c "<code>"`` with no
filesystem writes, no network, and a strict timeout per call.
"""

from lab.bodies.stats_consultant.body import StatsConsultation, consult

__all__ = ["StatsConsultation", "consult"]
