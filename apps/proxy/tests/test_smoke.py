"""Headless smoke tests for proxy."""

from __future__ import annotations

import pytest
from proxy import data
from proxy.app import ProxyApp


def test_collect_smoke():
    snap = data.collect()
    # At least llama-swap should be up
    assert snap.llama_swap.ok or snap.litellm.ok
    assert isinstance(snap.models, list)


def test_parse_counters():
    lines = [
        data.LogLine("litellm", 'INFO: 127.0.0.1:1 - "POST /v1/chat/completions HTTP/1.1" 200 OK'),
        data.LogLine("litellm", 'INFO: 127.0.0.1:1 - "POST /v1/chat/completions HTTP/1.1" 200 OK'),
        data.LogLine("llama-swap", '"GET /running HTTP/1.1" 200 14'),
        data.LogLine("litellm", '"GET /metrics HTTP/1.1" 404 NOT FOUND'),
    ]
    c = data.parse_counters(lines)
    assert c["litellm:chat_completions"] == 2
    assert c["litellm:errors"] >= 1


@pytest.mark.asyncio
async def test_app_starts():
    app = ProxyApp()
    async with app.run_test() as pilot:
        await pilot.pause()
        # Manual refresh works
        app.action_refresh()
        await pilot.pause()
        # Models table populated
        assert app.models_table.row_count > 0
