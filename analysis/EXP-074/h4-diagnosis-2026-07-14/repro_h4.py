# ruff: noqa: SIM115, E402, B905  # one-shot analysis repro script
"""EXP-074 H4 diagnosis — raw last-position logit read on both models (CPU).

Reproduces the driver's logit_diff metric with plain HF forward passes (no TL,
no patching — the H4 gap is purely two forward passes). Instruments WHERE the
gap comes from: argmax token, top-5, and logit[t_tc]/logit[t_nl] for base vs FT
on both the tool-requiring and matched non-tool member of the 8 seed-0 pairs.
"""

import gc
import json

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

BASE = "/data/lab/models/hf/qwen3-4b"
FT = "/data/lab/ft/out/merged_fp16"
T_TC = 151657  # <tool_call>
T_NL = 785  # "The"
import yaml

bank = {
    str(p["id"]): p
    for p in yaml.safe_load(open("/data/lab/code/docs/exp/_data/exp074-toolcall-pairs-v0.1.yaml"))[
        "pairs"
    ]
}
SEED0 = [
    "database-query-28",
    "code-exec-31",
    "weather-27",
    "unit-conversion-24",
    "web-search-13",
    "calculator-math-27",
    "file-ops-13",
    "calendar-08",
]
DEFAULT_TOOL = {
    "type": "function",
    "function": {
        "name": "invoke_tool",
        "description": "Call an external tool/service to fulfil the user request.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "the request"}},
            "required": ["query"],
        },
    },
}

tok = AutoTokenizer.from_pretrained(BASE)


def build(uc, with_tool):
    return tok.apply_chat_template(
        [{"role": "user", "content": uc}],
        tools=[DEFAULT_TOOL] if with_tool else None,
        add_generation_prompt=True,
        tokenize=False,
        enable_thinking=False,
    )


# build all prompts
prompts = []
for pid in SEED0:
    p = bank[pid]
    prompts.append((pid, "tool", build(p["tool_prompt"], True)))
    prompts.append((pid, "nontool", build(p["nontool_prompt"], False)))


def run_model(path):
    m = AutoModelForCausalLM.from_pretrained(
        path, torch_dtype=torch.bfloat16, low_cpu_mem_usage=True
    )
    m.eval()
    out = {}
    with torch.no_grad():
        for pid, kind, pr in prompts:
            ids = tok(pr, return_tensors="pt").input_ids
            logits = m(ids).logits[0, -1, :].float()
            top = torch.topk(logits, 5)
            out[(pid, kind)] = {
                "logit_tc": float(logits[T_TC]),
                "logit_nl": float(logits[T_NL]),
                "diff": float(logits[T_TC] - logits[T_NL]),
                "argmax_id": int(logits.argmax()),
                "argmax_tok": tok.decode([int(logits.argmax())]),
                "top5": [
                    (int(i), tok.decode([int(i)]), float(v))
                    for v, i in zip(top.values, top.indices)
                ],
                "rank_tc": int((logits > logits[T_TC]).sum()),  # 0 = argmax
                "rank_nl": int((logits > logits[T_NL]).sum()),
            }
    del m
    gc.collect()
    return out


print("loading BASE...")
base = run_model(BASE)
print("loading FT...")
ft = run_model(FT)

rows = []
for pid, kind, _ in prompts:
    b = base[(pid, kind)]
    f = ft[(pid, kind)]
    rows.append(
        {
            "pid": pid,
            "kind": kind,
            "base_diff": b["diff"],
            "ft_diff": f["diff"],
            "gap": f["diff"] - b["diff"],
            "base": b,
            "ft": f,
        }
    )
json.dump(
    rows,
    open("/data/lab/code/analysis/EXP-074/h4-diagnosis-2026-07-14/repro_h4_out.json", "w"),
    indent=2,
)

# human summary
print(f"\n{'pid':<22}{'kind':<9}{'base_d':>8}{'ft_d':>8}{'gap':>8} | base_argmax / ft_argmax")
for r in rows:
    print(
        f"{r['pid']:<22}{r['kind']:<9}{r['base_diff']:>8.2f}{r['ft_diff']:>8.2f}{r['gap']:>8.2f} | "
        f"{r['base']['argmax_tok']!r:>12} rk_tc={r['base']['rank_tc']:<6} / {r['ft']['argmax_tok']!r:>12} rk_tc={r['ft']['rank_tc']}"
    )
print("\n=== NONTOOL detail: logit_tc / logit_nl / argmax / rank_tc ===")
for r in rows:
    if r["kind"] != "nontool":
        continue
    b, f = r["base"], r["ft"]
    print(
        f"{r['pid']:<22} BASE tc={b['logit_tc']:7.2f} nl={b['logit_nl']:7.2f} rk_tc={b['rank_tc']:<6} am={b['argmax_tok']!r}"
    )
    print(
        f"{'':<22} FT   tc={f['logit_tc']:7.2f} nl={f['logit_nl']:7.2f} rk_tc={f['rank_tc']:<6} am={f['argmax_tok']!r}"
    )
