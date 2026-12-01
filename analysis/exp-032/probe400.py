import httpx

from lab.eval.judge import _read_litellm_key

key = _read_litellm_key()
for m in ["kimi-k2.5-cloud", "kimi-k2.7-code-cloud"]:
    for mt in [1, 64]:
        try:
            r = httpx.post(
                "http://localhost:4000/v1/chat/completions",
                headers={"Authorization": f"Bearer {key}"},
                json={
                    "model": m,
                    "messages": [{"role": "user", "content": "Reply with 1."}],
                    "max_tokens": mt,
                    "temperature": 0.0,
                },
                timeout=40,
            )
            body = r.text[:300]
            print(f"{m} mt={mt} -> {r.status_code} {body}")
        except Exception as e:
            print(f"{m} mt={mt} EXC {type(e).__name__}: {str(e)[:150]}")
