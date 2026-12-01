"""Materialize source-supplied BFCL non-live AST scores with provenance."""
# LAB_GATES: exempt=labjobs,persistence reason=one-shot published-baseline fetcher, not a sweep (no cell loop)

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

BFCL_REVISION = "61fc0608cfd831fcfbbaa676ebdfef0ed963eeda"
CATEGORIES = ("simple", "multiple", "parallel", "parallel_multiple")


def _key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.lower())


ALIASES = {
    "model": {"model", "modelname"},
    "overall": {"overall", "overallacc", "nonliveoverallacc", "nonliveastacc"},
    "simple": {"simple", "simpleacc", "simplepython", "simplepythonacc"},
    "multiple": {"multiple", "multipleacc"},
    "parallel": {"parallel", "parallelacc"},
    "parallel_multiple": {
        "parallelmultiple",
        "parallelmultipleacc",
        "multipleparallel",
        "multipleparallelacc",
    },
}


def _score(value: Any) -> float:
    text = str(value).strip().rstrip("%")
    score = float(text)
    if "%" in str(value) or score > 1.0:
        score /= 100.0
    if not 0.0 <= score <= 1.0:
        raise ValueError(f"accuracy outside [0, 1]: {value!r}")
    return score


def _field(row: dict[str, Any], name: str) -> Any:
    matches = [value for key, value in row.items() if _key(str(key)) in ALIASES[name]]
    if len(matches) != 1:
        raise ValueError(f"row needs exactly one {name!r} column; found {len(matches)}")
    return matches[0]


def _normalise_rows(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    models: dict[str, dict[str, Any]] = {}
    for row in rows:
        name = str(_field(row, "model")).strip()
        if not name:
            continue
        per_category = {category: _score(_field(row, category)) for category in CATEGORIES}
        models[name] = {"overall": _score(_field(row, "overall")), "per_category": per_category}
    if not models:
        raise ValueError("source contains no BFCL model rows")
    return models


def _parse_source(body: bytes, label: str) -> dict[str, dict[str, Any]]:
    text = body.decode("utf-8-sig")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        rows = list(csv.DictReader(io.StringIO(text)))
        if not rows:
            raise ValueError(
                f"{label} is neither JSON nor CSV. The live leaderboard is JS-rendered; "
                "provide a cached data_non_live.csv or normalized JSON snapshot with --source."
            ) from None
        return _normalise_rows(rows)
    if isinstance(data, dict) and isinstance(data.get("models"), dict):
        out: dict[str, dict[str, Any]] = {}
        for name, entry in data["models"].items():
            if not isinstance(entry, dict):
                continue
            if isinstance(entry.get("per_category"), dict):
                row = {"model": name, "overall": entry["overall"], **entry["per_category"]}
                out.update(_normalise_rows([row]))
            else:
                out.update(_normalise_rows([{"model": name, **entry}]))
        if not out:
            raise ValueError("JSON models object contains no complete BFCL AST rows")
        return out
    rows = data if isinstance(data, list) else data.get("rows") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ValueError("JSON source must contain a model list or a models/rows object")
    return _normalise_rows([row for row in rows if isinstance(row, dict)])


def _read(source: str) -> tuple[bytes, dict[str, str]]:
    if source.startswith(("http://", "https://")):
        with urllib.request.urlopen(source, timeout=30) as response:
            return response.read(), {"kind": "live-url", "source": source}
    path = Path(source).expanduser().resolve()
    return path.read_bytes(), {"kind": "cached-file", "source": str(path)}


def _model_map(items: list[str]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for item in items:
        published, sep, lab = item.partition("=")
        mapping[published] = lab if sep else published
    return mapping


def materialize(
    *, source: str, output: Path, mappings: dict[str, str], snapshot_url: str | None = None
) -> dict[str, Any]:
    body, provenance = _read(source)
    parsed = _parse_source(body, source)
    if mappings:
        selected = {name: parsed[name] for name in mappings if name in parsed}
        unmatched = sorted(set(mappings) - set(selected))
    else:
        selected, unmatched = parsed, []
    models = {
        name: {**entry, "lab_model_id": mappings.get(name) if mappings else None}
        for name, entry in selected.items()
    }
    payload = {
        "captured_date": datetime.now(UTC).date().isoformat(),
        "leaderboard_snapshot_url": snapshot_url or provenance["source"],
        "bfcl_dataset_revision": BFCL_REVISION,
        "data_source": provenance,
        "models": models,
        "unmatched_lab_models": [mappings[name] for name in unmatched],
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return payload


def comparison_rows(
    baseline: dict[str, Any], lab_rows: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    published = {
        entry.get("lab_model_id"): entry.get("overall")
        for entry in baseline["models"].values()
        if entry.get("lab_model_id")
    }
    rows: list[dict[str, Any]] = []
    for lab in lab_rows:
        model = str(lab["model"])
        lab_acc = float(lab["lab_acc"])
        published_acc = published.get(model)
        delta = lab_acc - float(published_acc) if published_acc is not None else None
        seed_values = [float(value) for value in lab.get("seed_acc", [])]
        rows.append(
            {
                "model": model,
                "lab_acc": lab_acc,
                "lab_ci_lo": float(lab["lab_ci_lo"]),
                "lab_ci_hi": float(lab["lab_ci_hi"]),
                "published_acc": published_acc,
                "delta": delta,
                "within_15pp": abs(delta) < 0.15 if delta is not None else None,
                "seed_spread": max(seed_values) - min(seed_values) if seed_values else None,
                "tool_choice": lab["tool_choice"],
                "preflight": lab["preflight"],
                "bfcl_dataset_revision": baseline["bfcl_dataset_revision"],
            }
        )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, help="BFCL v3 snapshot URL or cached JSON/CSV")
    parser.add_argument("--snapshot-url", help="permalink/Wayback URL for a cached source")
    parser.add_argument(
        "--map",
        action="append",
        default=[],
        metavar="PUBLISHED=LAB_ID",
        help="select and map a published model (repeatable)",
    )
    parser.add_argument(
        "--out", type=Path, default=Path("analysis/exp-058/published-baseline.json")
    )
    parser.add_argument("--lab-results", type=Path, help="JSON list used to render §3.4")
    parser.add_argument("--comparison-out", type=Path, help="default: comparison-table.json")
    args = parser.parse_args()
    payload = materialize(
        source=args.source,
        output=args.out,
        mappings=_model_map(args.map),
        snapshot_url=args.snapshot_url,
    )
    print(f"wrote {args.out} ({len(payload['models'])} published model rows)")
    if args.lab_results:
        lab_rows = json.loads(args.lab_results.read_text(encoding="utf-8"))
        if not isinstance(lab_rows, list):
            raise ValueError("--lab-results must be a JSON list")
        comparison_out = args.comparison_out or args.out.with_name("comparison-table.json")
        comparison_out.write_text(
            json.dumps(comparison_rows(payload, lab_rows), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(f"wrote {comparison_out} ({len(lab_rows)} cohort rows)")


if __name__ == "__main__":
    main()
