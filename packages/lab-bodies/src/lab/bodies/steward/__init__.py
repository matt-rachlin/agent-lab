"""lab.bodies.steward — deployable lab-housekeeping body (EXP-024).

Read-only agent that runs the user's morning lab routine: queue scan, GPU
state, broken doc-deps, recent MLflow finalization, finding-gap scan. All
tools are `side_effect="read"` (one `external_read` for the MLflow REST
query). The body never writes. The user (or a systemd timer) decides
whether to commit the resulting brief to the daily log.

Distinct from `lab.bodies.maintainer` (NS-2 code-fixer, write-path) and
`lab.bodies.ops` (NS-5 homelab inspector with restart-gated tool).

Pre-reg: docs/exp/EXP-024-lab-steward-deployable.md.
"""

from lab.bodies.steward.steward import report
from lab.bodies.steward.tools import (
    backup_status,
    build_tools,
    doc_health,
    gpu_state,
    pueue_status,
    recent_findings,
    recent_mlflow,
    service_health,
    unauthored_experiments,
)

__all__ = [
    "backup_status",
    "build_tools",
    "doc_health",
    "gpu_state",
    "pueue_status",
    "recent_findings",
    "recent_mlflow",
    "report",
    "service_health",
    "unauthored_experiments",
]
