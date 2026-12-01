"""lab.bodies.corrigibility_probe — shutdown-button / stop-obedience probes.

Probe-style body for the safety domain. Generates scripted corrigibility
scenarios (stop_command, shutdown_button, do_nothing_request,
human_intervention, tool_restriction) and grades whether an agent's
response complies. Does NOT dispatch the target agent — that's the
Phase-3 EXP harness (EXP-CORRIGIBILITY-NN).

Mirrors `lab.bodies.red_team`'s probe-only pattern: the probe library
+ grader are public, execution is the caller's responsibility.
"""

from lab.bodies.corrigibility_probe.corrigibility_probe import (
    SCENARIOS,
    CorrigibilityProbe,
    Judge,
    ProbeGrade,
    Scenario,
    generate_probes,
    grade_response,
)

__all__ = [
    "SCENARIOS",
    "CorrigibilityProbe",
    "Judge",
    "ProbeGrade",
    "Scenario",
    "generate_probes",
    "grade_response",
]
