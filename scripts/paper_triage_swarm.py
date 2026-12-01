#!/usr/bin/env python3
"""Bounded, resumable Ollama Cloud swarm for the lab paper queue."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx
import yaml

from lab.platform.labjobs import Job

OLLAMA_URL = "http://localhost:11434/api/generate"
WORKER_MODEL = "kimi-k2.7-code:cloud"
SYNTH_MODEL = "kimi-k2.6:cloud"
MAX_BATCH = 25
MAX_CONCURRENCY = 8
VALID_QUEUE_STATUSES = {"queued", "reading", "done", "skipped"}
VERDICTS = {"accept", "reject", "defer"}
FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)
JSON_FENCE_RE = re.compile(r"```json\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)
STATE_RE = re.compile(r"<!-- TRIAGE_STATE (.*?) TRIAGE_STATE -->", re.DOTALL)


@dataclass(frozen=True)
class Cluster:
    tag: str
    policy: str
    gated: bool = False


CLUSTERS = {
    "reliability-science": Cluster(
        "agentic-evaluation",
        "Prefer mappings, findings, or focused follow-up reads over new experiments.",
    ),
    "deception": Cluster(
        "agentic-ethics-safety-alignment",
        "Any experiment successor may route only to a separately pre-registered EXP-047 extension.",
    ),
    "lean": Cluster("symbolic-reasoning", "Prefer existing Lean evaluation and retrieval routes."),
    "aquakv": Cluster("quantization-efficient-inference", "Blocked on ADR-015.", gated=True),
    "suffix-decoding": Cluster("speculative-decoding", "Blocked on ADR-015.", gated=True),
}


@dataclass(frozen=True)
class Paper:
    path: Path
    title: str
    status: str
    text: str


@dataclass(frozen=True)
class Result:
    paper: str
    title: str
    verdict: str
    rationale: str
    successor: str | None
    error: str | None = None


class OllamaClient:
    def __init__(self, client: httpx.Client | None = None) -> None:
        self.client = client or httpx.Client(timeout=600.0)

    def close(self) -> None:
        self.client.close()

    def generate(self, model: str, prompt: str) -> str:
        response = self.client.post(
            OLLAMA_URL, json={"model": model, "prompt": prompt, "stream": False}
        )
        response.raise_for_status()
        payload = response.json()
        text = payload.get("response")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Ollama response has no substantive 'response' string")
        return text.strip()


def _frontmatter(text: str) -> dict[str, Any]:
    match = FRONTMATTER_RE.match(text)
    if not match:
        raise ValueError("missing YAML frontmatter")
    try:
        data = yaml.safe_load(match.group(1))
    except yaml.YAMLError:
        # Recover needed fields from legacy notes with unquoted colons in titles.
        block = match.group(1)
        data = {}
        for key in ("title", "status"):
            value = re.search(rf"^{key}:\s*(.*)$", block, re.MULTILINE)
            if value:
                data[key] = value.group(1).strip(" '\"")
        tags = re.search(r"^tags:\s*\[(.*)\]\s*$", block, re.MULTILINE)
        if tags:
            data["tags"] = [tag.strip(" '\"") for tag in tags.group(1).split(",")]
    if not isinstance(data, dict):
        raise ValueError("frontmatter is not a mapping")
    return data


def select_papers(papers_dir: Path, cluster_name: str, *, force: bool) -> tuple[list[Paper], int]:
    cluster = CLUSTERS[cluster_name]
    selected: list[Paper] = []
    skipped = 0
    for path in sorted(papers_dir.glob("*.md")):
        text = path.read_text(errors="replace")
        meta = _frontmatter(text)
        tags = meta.get("tags", [])
        if not isinstance(tags, list) or cluster.tag not in tags:
            continue
        status = str(meta.get("status", "queued")).lower()
        if status not in VALID_QUEUE_STATUSES:
            raise ValueError(f"{path}: unsupported queue status {status!r}")
        if status != "queued" and not force:
            skipped += 1
            continue
        selected.append(Paper(path, str(meta.get("title", path.stem)), status, text))
    return selected, skipped


def _json_objects(text: str) -> list[dict[str, Any]]:
    candidates = JSON_FENCE_RE.findall(text)
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char == "{":
            try:
                obj, _ = decoder.raw_decode(text[index:])
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                candidates.append(json.dumps(obj))
    objects: list[dict[str, Any]] = []
    for candidate in candidates:
        try:
            obj = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            objects.append(obj)
    return objects


def parse_verdict(text: str, paper: Paper) -> Result:
    for obj in _json_objects(text):
        verdict = obj.get("verdict")
        rationale = obj.get("rationale")
        successor = obj.get("successor")
        if verdict not in VERDICTS or not isinstance(rationale, str) or not rationale.strip():
            continue
        if verdict == "accept" and (not isinstance(successor, str) or not successor.strip()):
            continue
        if verdict != "accept" and successor is not None:
            continue
        clean_successor = " ".join(successor.split()) if isinstance(successor, str) else None
        return Result(
            paper.path.name, paper.title, str(verdict), " ".join(rationale.split()), clean_successor
        )
    raise ValueError("no valid machine-readable verdict block")


def _worker_prompt(paper: Paper, cluster: Cluster, strict: bool) -> str:
    reminder = (
        " Your previous response was unparseable; output the JSON block exactly." if strict else ""
    )
    return f"""You triage one paper for a deployable-local-agent research lab.
Return one fenced JSON block with exactly these keys:
```json
{{"verdict":"accept|reject|defer","rationale":"one line","successor":"one concrete action or null"}}
```
An accept MUST have exactly one successor: an EXP route, finding, or follow-up read.
Reject/defer MUST use null. Do not manufacture an experiment merely because a paper is useful.
Cluster policy: {cluster.policy}{reminder}

PAPER NOTE
{paper.text}
"""


def triage_paper(client: OllamaClient, paper: Paper, cluster: Cluster) -> Result:
    errors: list[str] = []
    for attempt in range(2):
        try:
            raw = client.generate(WORKER_MODEL, _worker_prompt(paper, cluster, attempt == 1))
            return parse_verdict(raw, paper)
        except (httpx.HTTPError, ValueError, json.JSONDecodeError) as exc:
            errors.append(f"{type(exc).__name__}: {exc}")
    return Result(paper.path.name, paper.title, "error", "Worker failed", None, "; ".join(errors))


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def mark_done(paper: Paper, today: date) -> None:
    text = re.sub(r"^status:\s*\S+", "status: done", paper.text, count=1, flags=re.MULTILINE)
    updated = f"last_updated: '{today.isoformat()}'"
    text = re.sub(r"^last_updated:\s*\S+", updated, text, count=1, flags=re.MULTILINE)
    _atomic_write(paper.path, text)


def _state(report: Path) -> tuple[list[Result], str]:
    if not report.exists():
        return [], ""
    match = STATE_RE.search(report.read_text(errors="replace"))
    if not match:
        return [], ""
    data = json.loads(match.group(1))
    return [Result(**item) for item in data.get("results", [])], str(data.get("synthesis", ""))


def render_report(cluster: str, results: list[Result], synthesis: str) -> str:
    spread = Counter(result.verdict for result in results)
    data = {
        "cluster": cluster,
        "results": [asdict(result) for result in results],
        "synthesis": synthesis,
    }
    state = json.dumps(data, separators=(",", ":"), sort_keys=True)
    rows = []
    for result in sorted(results, key=lambda item: item.paper):
        successor = (result.successor or "—").replace("|", "/")
        rationale = (result.error or result.rationale).replace("|", "/")
        rows.append(f"| `{result.paper}` | {result.verdict} | {rationale} | {successor} |")
    today = date.today().isoformat()
    return f"""---
doc_id: paper-triage-{cluster}-{today}
title: 'Paper triage: {cluster}'
zone: lab
kind: triage
status: active
owner: m
created: '{today}'
last_updated: '{today}'
tags: [lab, research, papers, triage]
---

# Paper triage: {cluster}

Generated: {datetime.now().astimezone().isoformat(timespec="seconds")}
Workers: `{WORKER_MODEL}` · synthesizer: `{SYNTH_MODEL}`
Queue schema note: the paper queue has no verdict field. Successful notes are marked `done`; verdicts live only in this report.
Verdict spread: accept={spread["accept"]}, reject={spread["reject"]}, defer={spread["defer"]}, error={spread["error"]}.

## Cluster synthesis

{synthesis or "Synthesis pending; worker verdicts are persisted incrementally."}

## Paper verdicts

| Paper | Verdict | Rationale / error | One successor (accept only) |
|---|---|---|---|
{chr(10).join(rows)}

<!-- TRIAGE_STATE {state} TRIAGE_STATE -->
"""


def synthesize(client: OllamaClient, cluster: str, results: list[Result]) -> str:
    payload = json.dumps([asdict(result) for result in results], indent=2)
    prompt = f"""Synthesize this {cluster} paper-triage cluster for a research lab.
Write concise Markdown covering: what the cluster collectively says, which accepts truly deserve
their stated successor, and what to drop. Respect each worker's one-successor limit. Do not invent
new EXP routes. Worker verdicts:
{payload}
"""
    errors: list[str] = []
    for _ in range(2):
        try:
            return client.generate(SYNTH_MODEL, prompt)
        except (httpx.HTTPError, ValueError, json.JSONDecodeError) as exc:
            errors.append(f"{type(exc).__name__}: {exc}")
    return "Synthesis failed after one retry: " + "; ".join(errors)


def run_cluster(
    client: OllamaClient,
    papers: list[Paper],
    cluster_name: str,
    report: Path,
    concurrency: int,
    *,
    force: bool,
    progress: Callable[[Result], None] | None = None,
) -> list[Result]:
    cached, cached_synthesis = ([], "") if force else _state(report)
    by_name = {result.paper: result for result in cached}
    for paper in papers:
        cached_result = by_name.get(paper.path.name)
        if cached_result and cached_result.verdict != "error":
            mark_done(paper, date.today())
    pending = [paper for paper in papers if paper.path.name not in by_name]
    if not pending and cached_synthesis:
        return list(by_name.values())
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = {
            pool.submit(triage_paper, client, paper, CLUSTERS[cluster_name]): paper
            for paper in pending
        }
        for future in as_completed(futures):
            paper = futures[future]
            try:
                result = future.result()
            except Exception as exc:  # one unexpected worker defect must not kill the batch
                result = Result(
                    paper.path.name, paper.title, "error", "Worker crashed", None, repr(exc)
                )
            by_name[result.paper] = result
            results = list(by_name.values())
            _atomic_write(report, render_report(cluster_name, results, ""))
            if result.verdict != "error":
                mark_done(paper, date.today())
            if progress:
                progress(result)
    results = list(by_name.values())
    synthesis = synthesize(client, cluster_name, results) if results else "No eligible papers."
    _atomic_write(report, render_report(cluster_name, results, synthesis))
    return results


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cluster", required=True, choices=sorted(CLUSTERS))
    parser.add_argument("--max-papers", type=int, default=25)
    parser.add_argument("--concurrency", type=int, default=6)
    parser.add_argument("--papers-dir", type=Path, default=Path("/home/user/lab/papers"))
    parser.add_argument("--report", type=Path)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if not 1 <= args.max_papers <= MAX_BATCH:
        parser.error(f"--max-papers must be between 1 and {MAX_BATCH}")
    if not 1 <= args.concurrency <= MAX_CONCURRENCY:
        parser.error(f"--concurrency must be between 1 and {MAX_CONCURRENCY}")
    if CLUSTERS[args.cluster].gated:
        parser.error(f"cluster {args.cluster!r} is gated on the ADR-015 verdict")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    papers, skipped = select_papers(args.papers_dir, args.cluster, force=args.force)
    papers = papers[: args.max_papers]
    report = args.report or Path(f"docs/research/paper-triage-{args.cluster}-{date.today()}.md")
    print(f"cluster={args.cluster} eligible={len(papers)} skipped={skipped} cap={args.max_papers}")
    for paper in papers:
        print(f"  {paper.path.name}")
    print(f"report={report}")
    if args.dry_run:
        return 0
    job_ctx = (
        Job.adopt()
        if os.environ.get("LABJOBS_JOB_ID")
        else Job.submit(
            title=f"Paper triage: {args.cluster}",
            kind="pipeline",
            description=f"Bounded Ollama Cloud triage of {len(papers)} papers in {args.cluster}.",
            links={"cluster": args.cluster, "report": str(report)},
            est_seconds=max(120, len(papers) * 90 // max(1, args.concurrency)),
        )
    )
    client = OllamaClient()
    try:
        with job_ctx as job:
            bar = job.bar("papers", total=len(papers))

            def on_result(result: Result) -> None:
                if result.verdict == "error":
                    bar.fail(message=result.paper)
                else:
                    bar.advance(message=result.paper)
                print(json.dumps(asdict(result), sort_keys=True), flush=True)

            results = run_cluster(
                client,
                papers,
                args.cluster,
                report,
                args.concurrency,
                force=args.force,
                progress=on_result,
            )
            job.log(f"spread={dict(Counter(result.verdict for result in results))}")
    finally:
        client.close()
    _, synthesis_text = _state(report)
    failed = any(result.verdict == "error" for result in results) or synthesis_text.startswith(
        "Synthesis failed"
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
