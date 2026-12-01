"""Reference pipelines — the deployable automators the lab ships (ADR-065).

Importing this package registers every reference pipeline (spec + recipe) into
:data:`lab.heddle.runs.pipeline.registry`. The first is ``context-package-gen`` (the
motivating example — today's Heddle-design research packaged as a container job);
the second is ``code-review`` (a diff reviewed via multi-agent fan-out); the
third is ``survey`` (a structured itemsxcriteria comparison + ranking); the
fourth is ``deep-research`` (an iterative gap-driven deepen loop).
"""

from __future__ import annotations

from lab.heddle.runs.pipelines import code_review as code_review
from lab.heddle.runs.pipelines import code_review_eval as code_review_eval
from lab.heddle.runs.pipelines import context_package_gen as context_package_gen
from lab.heddle.runs.pipelines import context_package_gen_eval as context_package_gen_eval
from lab.heddle.runs.pipelines import deep_research as deep_research
from lab.heddle.runs.pipelines import deep_research_eval as deep_research_eval
from lab.heddle.runs.pipelines import survey as survey
from lab.heddle.runs.pipelines import survey_eval as survey_eval

__all__ = [
    "code_review",
    "code_review_eval",
    "context_package_gen",
    "context_package_gen_eval",
    "deep_research",
    "deep_research_eval",
    "survey",
    "survey_eval",
]
