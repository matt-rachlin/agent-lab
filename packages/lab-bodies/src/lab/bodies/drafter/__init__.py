"""lab.bodies.drafter — deployable F-NNN finding-drafter body (EXP-025).

Read-only LAR caller that, given a completed sweep slug, drafts an F-NNN
markdown the user reviews-and-merges. Replaces ~30 min of manual finding
authoring per experiment.

Tools (all read-only):

- ``read_pre_reg(slug)`` — read the EXP-NNN pre-reg markdown
- ``analyze_report(slug)`` — shell ``lab analyze report SLUG``, return md
- ``experiment_db(slug)`` — SQL query against ``experiments``
- ``mlflow_experiment(slug)`` — REST query for tier-tag status + run count
- ``recent_evidence(slug)`` — join ``runs`` + ``eval_results`` for top
  per-evaluator pass rates and top failures
- ``finding_template()`` — return the canonical F-NNN markdown skeleton

The body prints draft markdown to stdout; the **user** (or
``lab finding new --from-draft``) decides to commit. H1 holds by
construction: no write tool is registered.

Pre-reg: docs/exp/EXP-025-finding-drafter-deployable.md.
"""

from lab.bodies.drafter.drafter import draft
from lab.bodies.drafter.tools import (
    analyze_report,
    build_tools,
    experiment_db,
    finding_template,
    mlflow_experiment,
    read_pre_reg,
    recent_evidence,
)

__all__ = [
    "analyze_report",
    "build_tools",
    "draft",
    "experiment_db",
    "finding_template",
    "mlflow_experiment",
    "read_pre_reg",
    "recent_evidence",
]
