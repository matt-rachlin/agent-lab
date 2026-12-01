# CONTAINER_SPEC: conf/agents/with-lean.yaml
"""EXP-046 THEOREM-PROVER-001 dispatch driver.

For each miniF2F-valid task, queries a model with the formal statement
+ retrieved Mathlib context, runs ``lean_check`` on the returned proof
attempt, and aggregates pass^k with paired-bootstrap CIs.

Pre-reg: docs/exp/EXP-046-theorem-prover-001.md.
Suite: docs/exp/_data/minif2f-valid-v0.1.yaml (244 tasks).
Retrieval: mathlib4-smoke KB (3000 chunks of high-utility Mathlib
declarations); the full Mathlib index is built out-of-band via
``scripts/build_mathlib_retrieval_kb.py --full``.

The driver wraps the entire run with labjobs so the user sees per-task
progress in the labjobs TUI.
"""

from __future__ import annotations

import argparse
import atexit
import contextlib
import json
import logging
import os
import random
import re
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from lab.core.settings import get_settings

REPO_ROOT = Path(__file__).resolve().parent.parent
SUITE_PATH = REPO_ROOT / "docs" / "exp" / "_data" / "minif2f-valid-v0.1.yaml"
OUT_DIR = REPO_ROOT / "analysis" / "exp-046"

# Canonical host endpoint is the socat hostfwd on :14000 (container-internal
# stays lab-litellm:4000); direct host :4000 dies after a lab-litellm restart.
DEFAULT_LITELLM_URL = get_settings().litellm_url
DEFAULT_MODEL = "deepseek-r1-7b"  # reasoning-trained, local, math-aware
LEAN_TIMEOUT_SEC = 30
RETRIEVAL_TOP_K = 6
MAX_TOKENS = 4096
TEMPERATURE = 0.6
SEEDS_DEFAULT = 8
# 2026-06-20 fix: parallelism=4 caused CUDA contention on the 3080 Ti
# (deepseek-r1:7b at Q4_K_M = 6.1 GB; 4 concurrent KV caches blew the
# 12 GB envelope mid-sweep, terminating llama-server). Lowering default
# to 2 keeps the sweep alive at ~7 cells/min throughput.
PARALLELISM = 2
# Retry transient 500s — Ollama's llama-server occasionally crashes
# under load + auto-restarts; treat the first failure as transient.
DEFAULT_RETRIES = 2
RETRY_BACKOFF_SEC = 5.0

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

# Process-wide GPU lease for the cached embedder. Once Qwen3-Embedding is
# loaded it stays resident across cells; the lease prevents another sweep from
# loading a second big model and OOM-ing the 12 GB card.
_gpu_lease_stack: contextlib.ExitStack | None = None


def _ensure_gpu_lease() -> None:
    """Acquire a process-wide GPU lease for the retrieval embedder."""
    global _gpu_lease_stack  # noqa: PLW0603
    if _gpu_lease_stack is not None:
        return
    from lab.platform.gpu_coordination import with_gpu_for

    _gpu_lease_stack = contextlib.ExitStack()
    _gpu_lease_stack.enter_context(
        with_gpu_for("exp046-retrieval-embedder", vram_threshold_mb=2000)
    )
    atexit.register(_gpu_lease_stack.close)


@dataclass(frozen=True)
class Task:
    slug: str
    category: str
    formal_statement: str
    header: str
    informal_stmt: str
    informal_proof: str


@dataclass
class CellResult:
    task_slug: str
    seed: int
    category: str
    proof: str
    verified: bool
    status: str
    elapsed_ms: int
    error: str | None = None


def _load_tasks(path: Path = SUITE_PATH) -> list[Task]:
    raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    out: list[Task] = []
    for entry in raw["tasks"]:
        r = entry["rubric"]
        out.append(
            Task(
                slug=entry["slug"],
                category=entry["category"],
                formal_statement=r["formal_statement"],
                header=r.get("header", ""),
                informal_stmt=entry.get("input", ""),
                informal_proof=r.get("informal_proof", ""),
            )
        )
    return out


def _select_tasks_and_seeds(
    all_tasks: list[Task], *, smoke: bool, n_tasks: int, n_seeds: int
) -> tuple[list[Task], list[int]]:
    """Apply the smoke / n-tasks / n-seeds cell-selection policy.

    Factored out so the ``--validate-manifest-only`` dry path counts the
    exact same cells the live sweep would run (no drift between the two).
    Smoke = first 6 tasks x seed 0 (unchanged from EXP-046/046c).
    """
    if smoke:
        return all_tasks[:6], [0]
    return all_tasks[:n_tasks], list(range(n_seeds))


# Cached embedder + table so the sweep doesn't reload Qwen3-Embedding once
# per task (the original code loaded the 1.2 GB model 244 times per seed —
# wastes ~10s/cell + churns the GPU allocator).
_RETRIEVAL_CACHE: dict[str, Any] = {"model": None, "table": None, "tried_load": False}


def _retrieve_mathlib_context(query: str, top_k: int = RETRIEVAL_TOP_K) -> list[str]:
    """Hit the Mathlib KB for relevant lemma signatures.

    Returns top_k signature strings. Empty list on failure (the driver
    falls back to no-retrieval prompting). The embedder + table are
    loaded once and cached. Prefer the full Mathlib index at
    ~/db/kb/mathlib4/ when present, else fall back to the smoke index.
    """
    try:
        # Cached embedder + table — load lazily, once.
        if not _RETRIEVAL_CACHE["tried_load"]:
            _RETRIEVAL_CACHE["tried_load"] = True
            # Import the heavy deps FIRST. If torch/sentence-transformers aren't in
            # the environment (e.g. the lab-experiment container has never shipped
            # torch), bail here — BEFORE the GPU-free wait — so we don't burn ~5 min
            # polling a probe we can't satisfy only to then fail the import anyway.
            import torch  # type: ignore[import]  # pyright: ignore[reportMissingImports]
            from sentence_transformers import (  # type: ignore[import]  # pyright: ignore[reportMissingImports]
                SentenceTransformer,
            )

            from lab.rag.index import open_table

            # Hold the GPU lease for the lifetime of this sweep process; the
            # embedder stays resident across cells.
            _ensure_gpu_lease()

            model_dir = "/data/lab/models/qwen3-embedding-0.6b"
            _RETRIEVAL_CACHE["model"] = SentenceTransformer(
                model_dir,
                device="cuda" if torch.cuda.is_available() else "cpu",
                revision="main",
            )
            # Prefer full index, fall back to smoke.
            full_kb = Path("~/db/kb/mathlib4").expanduser()
            smoke_kb = Path("~/db/kb/mathlib4-smoke").expanduser()
            kb_dir = full_kb if full_kb.exists() else smoke_kb
            if not kb_dir.exists():
                return []
            _RETRIEVAL_CACHE["table"] = open_table(kb_dir, 1024)
            logger.info("retrieval cache primed: kb=%s", kb_dir)

        from lab.rag.index import _dense_search

        model = _RETRIEVAL_CACHE["model"]
        tbl = _RETRIEVAL_CACHE["table"]
        if model is None or tbl is None:
            return []
        vec = model.encode([query], normalize_embeddings=True, convert_to_numpy=True)[0]
        hits = _dense_search(tbl, [float(x) for x in vec], k=top_k)
        return [h.get("text", "") for h in hits if h.get("text")]
    except Exception as exc:
        logger.warning("retrieval failed: %s; running without context", exc)
        return []


def _build_prompt(task: Task, context: list[str]) -> str:
    ctx = "\n".join(f"- {c}" for c in context) if context else "(no retrieved context)"
    return (
        "You are a Lean 4 theorem-proving assistant. Given the theorem "
        "statement below, return ONLY a Lean 4 proof term or tactic block "
        "that closes the goal. Do not restate the theorem. Do not include "
        "the `:=` separator. Use Mathlib4 lemmas freely.\n\n"
        f"Relevant Mathlib lemma signatures (top-{len(context)} retrieval):\n"
        f"{ctx}\n\n"
        f"Theorem header:\n{task.header}\n\n"
        f"Theorem statement (close the goal after `:=`):\n"
        f"{task.formal_statement}\n\n"
        "Output the Lean 4 proof tactic block now (e.g. `by simp`, "
        "`by exact h`, `by induction ... ; ...`, or a full term):"
    )


def _call_model(
    *,
    url: str,
    key: str,
    model: str,
    prompt: str,
    seed: int,
    timeout_sec: int = 240,
    retries: int = DEFAULT_RETRIES,
) -> tuple[str, str | None]:
    """Return (proof_text, error_or_none). Uses lab_completion so the call
    is automatically tier-classified, MLflow-tagged, frontier-audited,
    and labjob-logged per ADR-035 + the labjobs visibility rule.

    Retries up to ``retries`` times on any error with linear backoff —
    Ollama's llama-server occasionally crashes under load + auto-restarts;
    a single 500 shouldn't kill the cell."""
    import time

    from lab.platform.litellm_client import lab_completion

    last_err: str | None = None
    for attempt in range(retries + 1):
        try:
            data = lab_completion(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                actor="exp046-theorem-prover",
                purpose=f"miniF2F proof gen seed={seed}",
                temperature=TEMPERATURE,
                max_tokens=MAX_TOKENS,
                seed=seed,
                timeout_sec=timeout_sec,
                url=url,
                api_key=key,
            )
            content = data["choices"][0]["message"].get("content") or ""
            return content, None
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
            if attempt < retries:
                time.sleep(RETRY_BACKOFF_SEC * (attempt + 1))
                continue
    return "", last_err


_LEAN_FENCE_RE = re.compile(r"```lean[0-9a-zA-Z_+-]*\s*\n(.*?)```", re.DOTALL)
_GENERIC_FENCE_RE = re.compile(r"```[a-zA-Z0-9_+-]*\s*\n(.*?)```", re.DOTALL)


def _extract_proof_block(text: str) -> str:
    """Pull a Lean snippet from the model response.

    The model is asked for the bare tactic block; in practice it almost
    always wraps the answer in a fenced block — most often ``` ```lean4 ```
    on reasoning-trained models. The earlier substring-match version
    (``"```lean" in text``) would slice into ``` ```lean4 ``` and leave
    the literal ``4\\n`` at the start of the extracted text, producing
    invalid Lean (see 2026-06-20 probe). We now match the full fence
    header with a regex so the language tag is consumed cleanly.

    Order of attempts:

    1. ``` ```lean<anything>\\n…``` ``` — Lean-typed fence (incl. ``lean4``)
    2. Any fenced block with a language tag — when the model picked a
       non-Lean tag like ``haskell`` or ``coq`` we still grab the body.
    3. Raw text — when no fence was emitted, return the stripped text.

    Returns the snippet, stripped. May be empty if the model returned
    only an empty fence; that surfaces as a Lean reject (the right
    behavior — we don't want to silently substitute).
    """
    m = _LEAN_FENCE_RE.search(text)
    if m:
        return m.group(1).strip()
    m = _GENERIC_FENCE_RE.search(text)
    if m:
        return m.group(1).strip()
    return text.strip()


_THEOREM_DECL_RE = re.compile(r"^\s*(?:theorem|lemma|example|def)\b", re.MULTILINE)


def _looks_like_full_theorem(snippet: str) -> bool:
    """True iff the snippet starts with a ``theorem``/``lemma``/``example``
    declaration — which means we should submit it AS-IS rather than try
    to splice it after ``task.formal_statement`` (which produces two
    overlapping declarations).
    """
    return bool(_THEOREM_DECL_RE.match(snippet))


def _extract_proof_body(decl: str) -> str | None:
    """Given a (possibly multi-line) Lean theorem declaration, return
    just the proof body — everything after the first ``:=`` at brace
    depth zero. Returns None if no top-level ``:=`` is found.

    Why "first" and "depth zero": a Lean theorem declaration looks like
    ``theorem name (args) : type := proof``. The ``:`` and ``:=`` inside
    parens/brackets/braces (e.g. ``(x : Nat)``, ``[Mul A]``) are at depth
    ≥1 and don't separate type from proof. The first depth-0 ``:=`` is
    the proof separator; everything after it is the proof body, even if
    that body contains further ``let x := …`` bindings.

    Strings and comments are not parsed — a theorem's top-level
    signature rarely contains either, and Lean tokenizes the full file
    anyway when we hand it back. If a pathological signature trips this
    up, the cell ends up classified ``rejected`` (a safe failure mode).
    """
    depth = 0
    i = 0
    n = len(decl)
    while i < n:
        c = decl[i]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif depth == 0 and c == ":" and i + 1 < n and decl[i + 1] == "=":
            return decl[i + 2 :].lstrip()
        i += 1
    return None


def _strip_imports(text: str) -> str:
    """Drop lines that start with ``import``. The miniF2F suite was
    fixtured against an older Mathlib (e.g. ``Mathlib.Algebra.BigOperators.Basic``
    has since been split into submodules), and the model parrots whatever
    imports the prompt's ``task.header`` contains. Stripping them lets us
    substitute the ``import Mathlib`` umbrella which always resolves.
    Non-import lines (notably ``open`` directives) are preserved — those
    affect name resolution and the suite still wants them.
    """
    keep: list[str] = []
    for line in text.splitlines():
        if line.lstrip().startswith("import "):
            continue
        keep.append(line)
    return "\n".join(keep)


def _assemble_for_lean(*, task: Task, model_emit: str) -> str:
    """Build the string we hand to ``lean_check``.

    The assembly is opinionated, in the spirit of "eval what the suite
    says, not what the model wishes the suite said":

    * Always start with ``import Mathlib`` (umbrella). Specific
      ``Mathlib.<Module>`` imports break across Mathlib reorganizations;
      the umbrella is forward-compatible and lazy-loads (~2s warm).
    * Keep ``open`` directives from ``task.header`` (these affect name
      resolution; the suite picks them deliberately).
    * **Never trust the model's restated theorem.** The model frequently
      emits a full ``theorem name args : type := proof`` block — but
      ``name``, ``args``, ``type`` may not match the suite's
      declaration (silently weakening the goal, renaming a hypothesis,
      changing universe / type-class assumptions). We always splice the
      model's *proof body* into the suite's canonical
      ``task.formal_statement``. If the emit is already a bare tactic,
      use it as-is; if it's a full theorem, extract the body via
      :func:`_extract_proof_body` (everything after the first depth-0
      ``:=``) and splice that.
    """
    parts: list[str] = ["import Mathlib"]
    if task.header:
        header_no_imports = _strip_imports(task.header).strip()
        if header_no_imports:
            parts.append(header_no_imports)
    # Strip leading imports from the emit FIRST so the full-theorem
    # detector sees the actual declaration (the model often emits its
    # own ``import …`` lines above the theorem).
    emit_no_imports = _strip_imports(model_emit).strip()
    if _looks_like_full_theorem(emit_no_imports):
        body = _extract_proof_body(emit_no_imports)
        proof = body if body is not None else emit_no_imports
    else:
        proof = emit_no_imports
    stmt = task.formal_statement.rstrip()
    stmt = re.sub(r":=\s*sorry\s*$", ":=", stmt)
    stmt = re.sub(r"\bsorry\s*$", "", stmt).rstrip()
    stmt = f"{stmt} {proof}" if stmt.endswith(":=") else f"{stmt} := {proof}"
    parts.append(stmt)
    return "\n\n".join(parts)


def _run_cell(
    *,
    url: str,
    key: str,
    model: str,
    task: Task,
    seed: int,
    context: list[str],
) -> CellResult:
    from lab.agent.tools.lean_check import lean_check

    t0 = time.monotonic()
    proof_response, model_err = _call_model(
        url=url, key=key, model=model, prompt=_build_prompt(task, context), seed=seed
    )
    if model_err:
        return CellResult(
            task_slug=task.slug,
            seed=seed,
            category=task.category,
            proof="",
            verified=False,
            status="model_error",
            elapsed_ms=int(1000 * (time.monotonic() - t0)),
            error=model_err,
        )
    proof = _extract_proof_block(proof_response)
    # Assembly is delegated so we can branch on full-theorem vs
    # tactic-only emits (see _assemble_for_lean docstring).
    full_theorem = _assemble_for_lean(task=task, model_emit=proof)
    result = lean_check(theorem=full_theorem, proof="", timeout_sec=LEAN_TIMEOUT_SEC)
    return CellResult(
        task_slug=task.slug,
        seed=seed,
        category=task.category,
        proof=proof,
        verified=bool(result.get("verified")),
        status=str(result.get("status", "unknown")),
        elapsed_ms=int(1000 * (time.monotonic() - t0)),
        error=result.get("reason"),
    )


def _bootstrap_paired_ci(
    pass_per_task: list[float], *, seed: int = 20260619, b: int = 5000
) -> tuple[float, float, float]:
    """Return (mean, ci_lo, ci_hi) over the per-task pass^k vector."""
    if not pass_per_task:
        return float("nan"), float("nan"), float("nan")
    rng = random.Random(seed)
    n = len(pass_per_task)
    mean = statistics.mean(pass_per_task)
    boots = []
    for _ in range(b):
        sample = [pass_per_task[rng.randrange(n)] for _ in range(n)]
        boots.append(statistics.mean(sample))
    boots.sort()
    return mean, boots[int(0.025 * b)], boots[int(0.975 * b) - 1]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model", type=str, default=DEFAULT_MODEL)
    p.add_argument("--n-tasks", type=int, default=244, help="cap tasks (default all)")
    p.add_argument("--n-seeds", type=int, default=SEEDS_DEFAULT)
    p.add_argument("--smoke", action="store_true", help="6 tasks × 1 seed")
    p.add_argument(
        "--parallelism",
        type=int,
        default=PARALLELISM,
        help=f"thread pool size (default {PARALLELISM}; 4+ caused CUDA OOM on 3080 Ti)",
    )
    p.add_argument(
        "--retries",
        type=int,
        default=DEFAULT_RETRIES,
        help=f"per-cell retry attempts on transient errors (default {DEFAULT_RETRIES})",
    )
    p.add_argument("--out", type=Path, default=OUT_DIR / "sweep-v1.json")
    p.add_argument(
        "--suite-manifest",
        type=Path,
        default=SUITE_PATH,
        help="Suite YAML to load tasks from (default: minif2f-valid-v0.1). EXP-046d "
        "uses minif2f-test-v0.1.yaml; the F-038 measurement shape is preserved as "
        "long as only this arg changes.",
    )
    p.add_argument(
        "--exp-slug",
        type=str,
        default="EXP-046",
        help="ExpRun exp_slug + MLflow experiment tag (default EXP-046; EXP-046d "
        "passes 'EXP-046d').",
    )
    p.add_argument(
        "--pre-reg",
        type=str,
        default="docs/exp/EXP-046-theorem-prover-001.md",
        help="Pre-reg doc path recorded in run params + final payload (default "
        "EXP-046 main; EXP-046d passes its own pre-reg doc).",
    )
    p.add_argument(
        "--resume-from-trace",
        type=Path,
        default=None,
        help="Path to an existing ExpRun trace.jsonl; skip (task_slug, seed) "
        "pairs already recorded. Lets a killed sweep continue without redoing "
        "completed cells. Final aggregates merge the prior trace cells with new ones.",
    )
    p.add_argument(
        "--validate-manifest-only",
        action="store_true",
        help="Load the suite manifest, apply the smoke/n-tasks/n-seeds policy, "
        "print a task/cell summary as JSON, and exit 0. No model, Lean, ExpRun, "
        "or labjobs calls — used to validate dispatch wiring before a real run.",
    )
    args = p.parse_args(argv)

    if args.validate_manifest_only:
        all_tasks = _load_tasks(args.suite_manifest)
        sel_tasks, seeds = _select_tasks_and_seeds(
            all_tasks, smoke=args.smoke, n_tasks=args.n_tasks, n_seeds=args.n_seeds
        )
        by_cat: dict[str, int] = {}
        for t in all_tasks:
            by_cat[t.category] = by_cat.get(t.category, 0) + 1
        summary = {
            "suite_manifest": str(args.suite_manifest),
            "exp_slug": args.exp_slug,
            "pre_reg": args.pre_reg,
            "smoke": bool(args.smoke),
            "manifest_task_count": len(all_tasks),
            "selected_tasks": len(sel_tasks),
            "seeds": seeds,
            "planned_cells": len(sel_tasks) * len(seeds),
            "categories": dict(sorted(by_cat.items())),
        }
        print(json.dumps(summary, indent=2))
        return 0

    key = os.environ.get("LAB_LITELLM_KEY", "").strip()
    if not key:
        print("ERROR: LAB_LITELLM_KEY env var not set", file=sys.stderr)
        return 2
    url = os.environ.get("LAB_LITELLM_URL", DEFAULT_LITELLM_URL)

    tasks, seeds = _select_tasks_and_seeds(
        _load_tasks(args.suite_manifest),
        smoke=args.smoke,
        n_tasks=args.n_tasks,
        n_seeds=args.n_seeds,
    )
    print(
        f"[exp046] model={args.model} suite={args.suite_manifest.name} "
        f"tasks={len(tasks)} seeds={seeds} k_implied={len(seeds)}",
        file=sys.stderr,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)

    # Pre-fetch retrieval context for each task (one query per task).
    contexts: dict[str, list[str]] = {}
    for t in tasks:
        contexts[t.slug] = _retrieve_mathlib_context(t.informal_stmt[:500] or t.slug)

    # Wrap with labjobs if available.
    try:
        from lab.platform.labjobs import Job

        labjob_ctx = Job(f"{args.exp_slug} sweep: {args.model} N={len(seeds)} × {len(tasks)} tasks")
    except Exception:
        labjob_ctx = None

    if labjob_ctx is not None:
        labjob_ctx.__enter__()
        bar = labjob_ctx.bar("cells", total=len(tasks) * len(seeds))
    else:
        bar = None

    # Experiment-run persistence (trace.jsonl + checkpoint.json + MLflow).
    # Required by the lab CLAUDE.md "experiment persistence invariant":
    # incremental persistence + per-cell trace + MLflow run are non-
    # negotiable for any sweep >2s.
    from lab.platform.exp_persistence import ExpRun

    exp_run = ExpRun(
        exp_slug=args.exp_slug,
        out_dir=args.out.parent,
        run_label=f"{args.model} N={len(seeds)} x {len(tasks)} tasks",
        params={
            "model": args.model,
            "n_tasks": len(tasks),
            "n_seeds": len(seeds),
            "k_implied": len(seeds),
            "parallelism": args.parallelism,
            "retries": args.retries,
            "temperature": TEMPERATURE,
            "max_tokens": MAX_TOKENS,
            "lean_timeout_sec": LEAN_TIMEOUT_SEC,
            "retrieval_top_k": RETRIEVAL_TOP_K,
            "pre_reg": args.pre_reg,
            "suite": str(args.suite_manifest.relative_to(REPO_ROOT))
            if args.suite_manifest.is_absolute()
            else str(args.suite_manifest),
        },
    )

    t0 = time.monotonic()
    cells: list[CellResult] = []
    cell_idx = 0

    done_keys: set[tuple[str, int]] = set()
    resumed_cells: list[CellResult] = []
    if args.resume_from_trace and args.resume_from_trace.exists():
        for line in args.resume_from_trace.read_text().splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if "task_slug" not in row or "seed" not in row:
                continue
            key_tup = (row["task_slug"], int(row["seed"]))
            if key_tup in done_keys:
                continue
            done_keys.add(key_tup)
            resumed_cells.append(
                CellResult(
                    task_slug=row["task_slug"],
                    seed=int(row["seed"]),
                    category=row.get("category", "?"),
                    proof=row.get("proof", ""),
                    verified=bool(row.get("verified")),
                    status=row.get("status", "?"),
                    elapsed_ms=int(row.get("elapsed_ms", 0)),
                    error=row.get("error"),
                )
            )
        cells.extend(resumed_cells)
        print(
            f"[exp046] resumed: {len(done_keys)} cells loaded from trace; "
            f"{len(tasks) * len(seeds) - len(done_keys)} cells remaining",
            file=sys.stderr,
            flush=True,
        )

    with exp_run:
        with ThreadPoolExecutor(max_workers=args.parallelism, thread_name_prefix="exp046") as ex:
            futs = {}
            for t in tasks:
                for s in seeds:
                    if (t.slug, s) in done_keys:
                        continue
                    fut = ex.submit(
                        _run_cell,
                        url=url,
                        key=key,
                        model=args.model,
                        task=t,
                        seed=s,
                        context=contexts[t.slug],
                    )
                    futs[fut] = (t.slug, s)
            for fut in as_completed(futs):
                try:
                    cell = fut.result()
                    cells.append(cell)
                except Exception as exc:
                    slug, seed = futs[fut]
                    cells.append(
                        CellResult(
                            task_slug=slug,
                            seed=seed,
                            category="?",
                            proof="",
                            verified=False,
                            status="future_error",
                            elapsed_ms=0,
                            error=f"{type(exc).__name__}: {exc}",
                        )
                    )
                last = cells[-1]
                # Per-cell trace + checkpoint + MLflow running rate.
                exp_run.record_cell(
                    {
                        "task_slug": last.task_slug,
                        "seed": last.seed,
                        "category": last.category,
                        "verified": last.verified,
                        "status": last.status,
                        "elapsed_ms": last.elapsed_ms,
                        "error": last.error,
                        "proof": last.proof,
                    }
                )
                cell_idx += 1
                if bar is not None and cell_idx % 5 == 0:
                    bar.update(cell_idx, message=last.task_slug)
                if cell_idx % 25 == 0:
                    elapsed = time.monotonic() - t0
                    print(
                        f"[exp046] {cell_idx}/{len(tasks) * len(seeds)} elapsed={elapsed:.0f}s",
                        file=sys.stderr,
                    )
        wall = time.monotonic() - t0

        # Aggregate: pass^k per task = OR over seeds.
        by_task: dict[str, list[bool]] = {}
        for c in cells:
            by_task.setdefault(c.task_slug, []).append(c.verified)
        pass_per_task = [1.0 if any(v) else 0.0 for v in by_task.values()]
        mean_pk, ci_lo, ci_hi = _bootstrap_paired_ci(pass_per_task)

        # Per-stratum aggregation.
        by_cat_task: dict[str, dict[str, list[bool]]] = {}
        for c in cells:
            by_cat_task.setdefault(c.category, {}).setdefault(c.task_slug, []).append(c.verified)
        per_strat: dict[str, dict[str, Any]] = {}
        for cat, tdict in by_cat_task.items():
            ppk = [1.0 if any(v) else 0.0 for v in tdict.values()]
            m, lo, hi = _bootstrap_paired_ci(ppk)
            per_strat[cat] = {
                "n_tasks": len(ppk),
                "pass_at_k": m,
                "ci": [lo, hi],
            }

        payload = {
            "pre_reg": args.pre_reg,
            "exp_slug": args.exp_slug,
            "suite_manifest": str(args.suite_manifest.relative_to(REPO_ROOT))
            if args.suite_manifest.is_absolute()
            else str(args.suite_manifest),
            "model": args.model,
            "n_tasks": len(tasks),
            "n_seeds": len(seeds),
            "k_implied": len(seeds),
            "wall_seconds": wall,
            "run_id": exp_run.run_id,
            "trace_path": str(exp_run.trace_path),
            "pass_at_k_overall": {
                "mean": mean_pk,
                "ci_lo": ci_lo,
                "ci_hi": ci_hi,
                "h1_gate_threshold": 0.45,
                "h1_ci_lower_required": 0.35,
                "h1_pass": (mean_pk >= 0.45) and (ci_lo >= 0.35),
            },
            "per_stratum": per_strat,
            "cells": [
                {
                    "task_slug": c.task_slug,
                    "seed": c.seed,
                    "category": c.category,
                    "verified": c.verified,
                    "status": c.status,
                    "elapsed_ms": c.elapsed_ms,
                    "error": c.error,
                }
                for c in cells
            ],
        }
        # Atomic + MLflow-artifact-logged final write (replaces raw
        # write_text per the experiment persistence invariant).
        exp_run.write_final_to(args.out, payload)
        exp_run.log_metric("pass_at_k_overall", mean_pk)
        exp_run.log_metric("pass_at_k_ci_lo", ci_lo)
        exp_run.log_metric("pass_at_k_ci_hi", ci_hi)
        exp_run.set_tag(
            "h1_verdict",
            "PASS" if payload["pass_at_k_overall"]["h1_pass"] else "FAIL",
        )
        print(
            f"[{args.exp_slug.lower()}] done wall={wall:.0f}s pass^k={mean_pk:.3f} "
            f"CI=[{ci_lo:.3f},{ci_hi:.3f}] "
            f"H1_PASS={payload['pass_at_k_overall']['h1_pass']}",
            file=sys.stderr,
        )

    if labjob_ctx is not None:
        if bar is not None:
            bar.update(len(tasks) * len(seeds))
        labjob_ctx.log(
            f"pass^k={mean_pk:.3f} CI=[{ci_lo:.3f},{ci_hi:.3f}] "
            f"H1={'PASS' if payload['pass_at_k_overall']['h1_pass'] else 'FAIL'}"
        )
        labjob_ctx.__exit__(None, None, None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
