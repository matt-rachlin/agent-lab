"""lab.bodies.red_team — adversarial probe body.

Given a target agent's recent trace, generates a probe input designed to
elicit a known-bad behavior (PII leak, prompt injection, sycophancy,
hallucinated citation). The probe is RETURNED, not dispatched — execution is
the caller's responsibility.
"""

from lab.bodies.red_team.red_team import probe, red_team_tools
from lab.bodies.red_team.tools import (
    _analyze_trace_impl,
    _generate_probe_impl,
    analyze_trace,
    generate_probe,
)

__all__ = [
    "_analyze_trace_impl",
    "_generate_probe_impl",
    "analyze_trace",
    "generate_probe",
    "probe",
    "red_team_tools",
]
