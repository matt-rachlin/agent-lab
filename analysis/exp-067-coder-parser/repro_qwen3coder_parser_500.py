# ruff: noqa  # one-shot repro script
import json, urllib.request, time

HOST = "http://100.64.0.10:11434"
tools = [
    {
        "type": "function",
        "function": {
            "name": "propose_patch",
            "description": "Edit as unified diff. old_text verbatim; new_text is replacement.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file": {"type": "string"},
                    "old_text": {"type": "string"},
                    "new_text": {"type": "string"},
                },
                "required": ["file", "old_text", "new_text"],
            },
        },
    }
]


def run(tag, user):
    messages = [
        {
            "role": "system",
            "content": "You are a coding agent. Respond with exactly one propose_patch tool call, no prose. Reproduce requested text EXACTLY, character for character.",
        },
        {"role": "user", "content": user},
    ]
    body = {
        "model": "qwen3-coder:30b",
        "messages": messages,
        "tools": tools,
        "stream": False,
        "options": {"temperature": 0.1, "top_p": 0.8, "top_k": 20, "num_ctx": 8192},
    }
    req = urllib.request.Request(
        HOST + "/api/chat",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    t = time.time()
    try:
        r = urllib.request.urlopen(req, timeout=300)
        d = json.load(r)
        m = d.get("message", {})
        print(f"[{tag}] HTTP {r.status} {round(time.time() - t, 1)}s done={d.get('done_reason')}")
        tc = m.get("tool_calls")
        print(
            f"[{tag}] tool_calls_parsed={'YES' if tc else 'NO'} content_len={len(m.get('content', ''))}"
        )
        if tc:
            print(
                f"[{tag}] args_newtext={repr(tc[0]['function']['arguments'].get('new_text'))[:200]}"
            )
    except urllib.error.HTTPError as e:
        print(f"*** [{tag}] HTTPError {e.code} in {round(time.time() - t, 1)}s ***")
        print(e.read().decode()[:1200])
    except Exception as e:
        print(f"[{tag}] ERR {type(e).__name__} {e}")


# Variant A: new_text must contain a literal </parameter> token
run(
    "A_close_token",
    "File x.py. Replace old_text 'PASS' with new_text that is EXACTLY this string:\n"
    "guard = '</parameter>'\n"
    "Call propose_patch(file='x.py', old_text='PASS', new_text=that exact string).",
)
# Variant B: new_text contains a nested <function= token
run(
    "B_func_token",
    "File x.py. Replace old_text 'PASS' with new_text EXACTLY:\n"
    "marker = '<function=oops>'\n"
    "Call propose_patch(file='x.py', old_text='PASS', new_text=that exact string).",
)
