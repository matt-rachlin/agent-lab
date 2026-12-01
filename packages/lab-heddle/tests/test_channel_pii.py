"""Tests for the PII-redaction Channel filters (Wave-4 §56).

Offline throughout — the redactor is pure and the routing path is exercised with
a :class:`CallableRunner` / stand-in runner, so no Postgres and no network. The
headline proofs: a message carrying PII is redacted BEFORE the agent sees it
(ingress) and BEFORE the reply leaves the box (egress), a clean message is passed
through byte-for-byte, and the specific PII tokens are gone from the transformed
text. A recall test reuses the boundary's leakage-probe harness
(:func:`redaction_recall`) to prove the reused detector fully covers labelled PII.
"""

from __future__ import annotations

import pytest
from lab.heddle.channel import (
    AgentResponse,
    CallableRunner,
    EchoChannel,
    EchoInbound,
    EgressFilter,
    IngressFilter,
    NormalizedMessage,
    PiiEgressFilter,
    PiiIngressFilter,
    PiiPolicy,
    PiiRedactor,
    RedactionStyle,
    Router,
)

from lab.platform.result_boundary.leakage_probe import LabelledSpan, redaction_recall

# --------------------------------------------------------------------------- #
# Sample PII — one of each kind the composed detector covers.
# --------------------------------------------------------------------------- #

_EMAIL = "alice@example.com"
_PHONE = "+1 415-555-0199"
_SSN = "123-45-6789"
_CARD = "4111 1111 1111 1111"
_API_KEY = "sk-ant-abcdef0123456789ABCDEF"

_DIRTY = f"email {_EMAIL}, call {_PHONE}, ssn {_SSN}, card {_CARD}, key {_API_KEY}"
_PII_TOKENS = (_EMAIL, _PHONE, _SSN, _CARD, _API_KEY)


class _CountingRunner:
    """Records the (post-ingress) message the agent run actually received."""

    def __init__(self) -> None:
        self.calls: list[NormalizedMessage] = []

    def __call__(self, message: NormalizedMessage) -> AgentResponse:
        self.calls.append(message)
        return AgentResponse(text=f"ran: {message.text}", in_reply_to=message, status="finished")


# --------------------------------------------------------------------------- #
# The redactor — detection + mask/drop substitution
# --------------------------------------------------------------------------- #


def test_redactor_masks_every_pii_kind() -> None:
    result = PiiRedactor().redact(_DIRTY)
    assert result.any_pii
    # every raw PII value is gone from the redacted text
    for tok in _PII_TOKENS:
        assert tok not in result.redacted
    # and the typed masks are present
    for kind in ("EMAIL", "PHONE", "SSN", "CARD", "API_KEY"):
        assert f"[{kind}]" in result.redacted
    assert result.summary == {"EMAIL": 1, "PHONE": 1, "SSN": 1, "CARD": 1, "API_KEY": 1}


def test_redactor_leaves_clean_text_untouched() -> None:
    clean = "the meeting is at noon in room 12 about the roadmap"
    result = PiiRedactor().redact(clean)
    assert not result.any_pii
    assert result.redacted == clean
    assert result.spans == ()


def test_drop_style_removes_the_span_entirely() -> None:
    redactor = PiiRedactor(policy=PiiPolicy(style=RedactionStyle.DROP))
    result = redactor.redact(f"reach me at {_EMAIL} thanks")
    assert _EMAIL not in result.redacted
    assert "[EMAIL]" not in result.redacted  # DROP leaves no placeholder
    assert result.redacted == "reach me at  thanks"


def test_policy_restricts_which_kinds_are_redacted() -> None:
    # redact only EMAIL — the phone number must survive verbatim
    redactor = PiiRedactor(policy=PiiPolicy(kinds=frozenset({"EMAIL"})))
    result = redactor.redact(f"{_EMAIL} / {_PHONE}")
    assert _EMAIL not in result.redacted
    assert _PHONE in result.redacted
    assert result.summary == {"EMAIL": 1}


def test_secret_layer_detects_api_keys() -> None:
    """The one detection gap the boundary pattern layer leaves — API keys."""
    for key in (
        "sk-ant-abcdef0123456789ABCDEF",
        "AKIAABCDEFGHIJKLMNOP",
        "ghp_" + "a" * 36,
        "xoxb-123456789012-abcdefghijkl",
    ):
        result = PiiRedactor().redact(f"my token is {key}")
        assert key not in result.redacted
        assert "[API_KEY]" in result.redacted


# --------------------------------------------------------------------------- #
# Ingress filter — the agent sees the REDACTED message
# --------------------------------------------------------------------------- #


def test_ingress_filter_redacts_what_the_agent_sees() -> None:
    runner = _CountingRunner()
    router = Router(runner).add_ingress_filter(PiiIngressFilter())

    result = EchoChannel().deliver(router, EchoInbound(user="u", body=_DIRTY, conversation="C"))

    seen = runner.calls[0].text  # exactly what the agent run received
    for tok in _PII_TOKENS:
        assert tok not in seen
    assert "[EMAIL]" in seen
    assert "[SSN]" in seen
    assert result.ran_agent is True  # transform, not block
    assert not result.blocked
    assert result.ingress_trace[0].filter_name == "pii-redact-ingress"
    assert result.ingress_trace[0].transformed is True


def test_ingress_filter_passes_clean_message_unchanged() -> None:
    runner = _CountingRunner()
    router = Router(runner).add_ingress_filter(PiiIngressFilter())
    clean = "what's on the roadmap for next week"

    result = EchoChannel().deliver(router, EchoInbound(user="u", body=clean, conversation="C"))

    assert runner.calls[0].text == clean  # byte-for-byte
    assert result.ingress_trace[0].transformed is False


# --------------------------------------------------------------------------- #
# Egress filter — no PII reaches the wire
# --------------------------------------------------------------------------- #


def test_egress_filter_redacts_the_reply_before_it_leaves() -> None:
    # the agent leaks PII in its reply; the egress filter must scrub it
    runner = CallableRunner(lambda _text: f"sure — his ssn is {_SSN} and card {_CARD}")
    router = Router(runner).add_egress_filter(PiiEgressFilter())

    result = EchoChannel().deliver(router, EchoInbound(user="u", body="q", conversation="C"))

    assert _SSN not in result.response.text
    assert _CARD not in result.response.text
    assert "[SSN]" in result.response.text
    assert "[CARD]" in result.response.text
    # what the transport actually put on the wire is the redacted form
    assert _SSN not in result.payload.text
    assert _SSN not in result.payload.wire
    assert result.egress_trace[0].filter_name == "pii-redact-egress"
    assert result.egress_trace[0].transformed is True
    assert result.blocked is False  # transform, not block


def test_egress_filter_passes_clean_reply_unchanged() -> None:
    runner = CallableRunner(lambda _text: "happy to help — see you at noon")
    router = Router(runner).add_egress_filter(PiiEgressFilter())

    result = EchoChannel().deliver(router, EchoInbound(user="u", body="q", conversation="C"))

    assert result.response.text == "happy to help — see you at noon"
    assert result.egress_trace[0].transformed is False


# --------------------------------------------------------------------------- #
# Ingress + egress together on the real routing seam
# --------------------------------------------------------------------------- #


def test_ingress_and_egress_both_scrub_end_to_end() -> None:
    runner = _CountingRunner()  # echoes the (already ingress-redacted) input back
    router = (
        Router(runner).add_ingress_filter(PiiIngressFilter()).add_egress_filter(PiiEgressFilter())
    )

    result = EchoChannel().deliver(
        router, EchoInbound(user="u", body=f"contact {_EMAIL}", conversation="C")
    )

    assert _EMAIL not in runner.calls[0].text  # agent never saw it (ingress)
    assert _EMAIL not in result.payload.wire  # nor did the wire (egress)
    assert result.ingress_trace[0].transformed is True


# --------------------------------------------------------------------------- #
# The filters satisfy the SDK's structural filter protocols
# --------------------------------------------------------------------------- #


def test_filters_satisfy_the_sdk_protocols() -> None:
    assert isinstance(PiiIngressFilter(), IngressFilter)
    assert isinstance(PiiEgressFilter(), EgressFilter)


# --------------------------------------------------------------------------- #
# Reuse: the boundary's leakage-probe recall harness over the reused detector
# --------------------------------------------------------------------------- #


def test_reused_detector_has_full_recall_on_labelled_pii() -> None:
    """redaction_recall (leakage_probe) proves the reused + secret-augmented
    detector fully covers every labelled PII span — the boundary tie is real."""
    detector = PiiRedactor().detector
    spans = [
        LabelledSpan(text=f"reach {_EMAIL} now", start=6, end=6 + len(_EMAIL), entity_type="EMAIL"),
        LabelledSpan(text=f"ssn {_SSN}", start=4, end=4 + len(_SSN), entity_type="SSN"),
        LabelledSpan(text=f"card {_CARD}", start=5, end=5 + len(_CARD), entity_type="CARD"),
        LabelledSpan(text=f"key {_API_KEY}", start=4, end=4 + len(_API_KEY), entity_type="API_KEY"),
    ]
    result = redaction_recall(detector, spans, n_boot=200, seed=0)
    assert result.recall == pytest.approx(1.0)
    assert result.n_recalled == result.n == 4
