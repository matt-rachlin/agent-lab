# LABJOBS_EXEMPT: sub-second-per-call callability probe, not a sweep.
"""Probe EXP-032 judge callability through the lab litellm path (max_tokens=1)."""

from __future__ import annotations

import sys

from lab.core.settings import get_settings
from lab.eval.judge import _read_litellm_key
from lab.platform.litellm_client import lab_chat_completion

JUDGES = [
    "glm-5.1-cloud",
    "kimi-k2.5-cloud",
    "kimi-k2.6-cloud",
    "kimi-k2.7-code-cloud",
    "qwen3-coder-480b-cloud",
]


def main() -> int:
    settings = get_settings()
    key = _read_litellm_key()
    print(f"litellm_url={settings.litellm_url}")
    for jid in JUDGES:
        try:
            data, latency = lab_chat_completion(
                model=jid,
                messages=[{"role": "user", "content": "Reply with the single digit 1."}],
                actor="judge-panel-diverse-001",
                purpose="judge",
                temperature=0.0,
                max_tokens=1,
                timeout_sec=30,
                url=settings.litellm_url,
                api_key=key,
            )
            choices = data.get("choices") or [{}]
            msg = (choices[0] or {}).get("message", {}) or {}
            content = (msg.get("content") or msg.get("reasoning_content") or "").strip()
            print(f"OK   {jid}  latency_ms={latency}  content={content[:40]!r}")
        except Exception as exc:
            print(f"DEAD {jid}  {type(exc).__name__}: {str(exc)[:200]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
