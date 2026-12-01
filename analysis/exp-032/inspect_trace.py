import json
import sys

from lab.core.minio_io import get_settings, make_minio_client

run_id = sys.argv[1]
key = sys.argv[2]  # e.g. runs/2026-06/16/<id>/trace.jsonl
cli = make_minio_client()
bucket = get_settings().s3_bucket
obj = cli.get_object(bucket, key)
data = obj.read().decode("utf-8", "replace")
# trace.jsonl — one or more json lines
for i, line in enumerate(data.splitlines()):
    if not line.strip():
        continue
    try:
        d = json.loads(line)
    except Exception as e:
        print("line", i, "parse-err", e)
        continue
    print("=== line", i, "top keys:", list(d.keys()))
    rr = d.get("raw_response") or {}
    print("raw_response keys:", list(rr.keys()) if isinstance(rr, dict) else type(rr))
    so = None
    if isinstance(rr, dict):
        so = rr.get("stage_outputs") or rr.get("stages")
    print("has stage_outputs:", bool(so), "type", type(so))
    if isinstance(so, list):
        for j, s in enumerate(so):
            if isinstance(s, dict):
                print(f"  stage[{j}] keys:", list(s.keys()))

    # dump a shallow map of where 'answer' appears
    def walk(o, p=""):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in ("answer", "verified_answer", "stage", "stage_name", "role") and isinstance(
                    v, (str,)
                ):
                    print(f"  {p}/{k} = {v[:80]!r}")
                walk(v, p + "/" + k)
        elif isinstance(o, list):
            for idx, v in enumerate(o[:3]):
                walk(v, p + f"[{idx}]")

    walk(d)
    break
