"""citation_url_check: surface-level + grounded citation rubric check.

Implements two passes against ``task.rubric.required_citation_domains``:

1. **Domain-match** (deterministic): does ``response_text`` mention at
   least one URL whose host matches a required domain? This is the
   surface check ``llm_judge_research_grounded`` already does as
   ``cite_score``; we expose it as its own deterministic evaluator so
   the lab can read it without firing an LLM judge.
2. **Per-claim NLI**: deferred — Trust-Align (arXiv:2409.11242
   ICLR'25 Oral) pattern. Requires either an NLI model deployment OR
   an LLM-judge-mediated claim verifier; both are out of scope for
   this drop-in. Documented here for the next iteration.

The current implementation reports the deterministic domain-match
score; the body docstring notes when NLI grounding lands.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

from lab.eval.framework import EvalResult, RunRow, TaskRow, evaluator

_URL_RE = re.compile(r"https?://[^\s)\]]+")


def _extract_hosts(text: str) -> list[str]:
    hosts: list[str] = []
    for m in _URL_RE.finditer(text):
        try:
            host = urlparse(m.group(0)).hostname
        except ValueError:
            continue
        if host:
            hosts.append(host.lower())
    return hosts


def _domain_match(host: str, required: str) -> bool:
    """Required domain matches host iff host == required OR host ends
    with `.` + required (subdomain match)."""
    host = host.lower()
    required = required.lower()
    return host == required or host.endswith("." + required)


@evaluator(
    name="citation_url_check",
    version="1.0",
    description=(
        "rubric.required_citation_domains: fraction matched by URL hosts in "
        "response_text (deterministic, drop-in; NLI grounding deferred per "
        "Trust-Align arXiv:2409.11242)"
    ),
    threshold=1.0,
    category="deterministic",
)
def citation_url_check(run: RunRow, task: TaskRow) -> EvalResult:
    rubric = task.payload.get("rubric") or {}
    required = rubric.get("required_citation_domains") or []
    if not isinstance(required, list) or not required:
        return EvalResult.skip("no required_citation_domains")
    if not run.response_text:
        return EvalResult.failed(reasoning="empty response_text")

    hosts = _extract_hosts(run.response_text)
    matched = []
    for dom in required:
        if not isinstance(dom, str) or not dom:
            continue
        if any(_domain_match(h, dom) for h in hosts):
            matched.append(dom)

    if not isinstance(required, list):
        return EvalResult.skip("required_citation_domains malformed")
    valid_required = [d for d in required if isinstance(d, str) and d]
    if not valid_required:
        return EvalResult.skip("no valid required_citation_domains")

    fraction = len(matched) / len(valid_required)
    passed = fraction >= 1.0
    return EvalResult.scored(
        fraction,
        passed=passed,
        reasoning=(
            f"matched {len(matched)}/{len(valid_required)} required domains "
            f"({', '.join(matched) or 'none'}); {len(hosts)} URLs in response"
        ),
        matched_domains=matched,
        required_domains=valid_required,
        n_hosts=len(hosts),
        fraction=fraction,
    )
