"""Unit tests for the bounded paper-triage swarm; HTTP is always mocked."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

SPEC = importlib.util.spec_from_file_location(
    "paper_triage_swarm", Path(__file__).resolve().parents[2] / "scripts" / "paper_triage_swarm.py"
)
assert SPEC is not None
assert SPEC.loader is not None
swarm = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = swarm
SPEC.loader.exec_module(swarm)


def note(root: Path, name: str, status: str = "queued") -> Path:
    path = root / f"{name}.md"
    path.write_text(
        f"---\ntitle: {name}\narxiv: 2602.16666\nstatus: {status}\n"
        "tags: [paper, agentic-evaluation]\nlast_updated: '2026-06-19'\n"
        "---\n\n# Paper\n\nUseful abstract.\n"
    )
    return path


def mock_client(responses: list[str | tuple[int, str]]) -> Any:
    calls = iter(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        item = next(calls)
        if isinstance(item, tuple):
            return httpx.Response(item[0], text=item[1])
        return httpx.Response(200, json={"response": item})

    return swarm.OllamaClient(httpx.Client(transport=httpx.MockTransport(handler)))


def test_worker_retries_and_parses_wrapped_json() -> None:
    paper = swarm.Paper(Path("x.md"), "x", "queued", "note")
    client = mock_client(
        [
            '{"verdict":"reject","rationale":"No.","successor":"invalid"}',
            'Thinking...```json\n{"verdict":"accept","rationale":"Useful.","successor":"Write finding."}\n```',
        ]
    )
    result = swarm.triage_paper(client, paper, swarm.CLUSTERS["reliability-science"])
    assert result.verdict == "accept"


@pytest.mark.parametrize(
    "args",
    [
        ["--cluster", "reliability-science", "--max-papers", "26"],
        ["--cluster", "reliability-science", "--concurrency", "9"],
        ["--cluster", "suffix-decoding"],
        ["--cluster", "aquakv"],
    ],
)
def test_guardrails_refuse_unbounded_or_gated(args: list[str]) -> None:
    with pytest.raises(SystemExit):
        swarm.parse_args(args)


def test_incremental_report_resume_and_note_update(tmp_path: Path) -> None:
    first_path = note(tmp_path, "first")
    second_path = note(tmp_path, "second")
    papers, _ = swarm.select_papers(tmp_path, "reliability-science", force=False)
    report = tmp_path / "report.md"
    client = mock_client(
        [
            '{"verdict":"accept","rationale":"Maps metrics.","successor":"Write mapping finding."}',
            '{"verdict":"reject","rationale":"No lab delta.","successor":null}',
            "Collectively useful; keep only the mapping successor.",
        ]
    )
    results = swarm.run_cluster(client, papers, "reliability-science", report, 2, force=False)
    assert {result.verdict for result in results} == {"accept", "reject"}
    assert "status: done" in first_path.read_text()
    assert "status: done" in second_path.read_text()
    assert "Collectively useful" in report.read_text()

    first_path.write_text(first_path.read_text().replace("status: done", "status: queued"))
    resumed_client = mock_client([])
    resumed = swarm.run_cluster(
        resumed_client, papers, "reliability-science", report, 2, force=False
    )
    assert len(resumed) == 2
    assert "status: done" in first_path.read_text()
    assert "Collectively useful" in report.read_text()


def test_error_keeps_note_queued(tmp_path: Path) -> None:
    path = note(tmp_path, "bad")
    papers, _ = swarm.select_papers(tmp_path, "reliability-science", force=False)
    client = mock_client([(500, "bad"), (500, "bad"), "Synthesis sees the failure."])
    results = swarm.run_cluster(
        client, papers, "reliability-science", tmp_path / "r.md", 1, force=False
    )
    assert results[0].verdict == "error"
    assert "HTTPStatusError" in (results[0].error or "")
    assert "status: queued" in path.read_text()
