"""``lab.platform.result_boundary`` — the result-minimization boundary core.

The typed, minimized, logged interface between a Privileged Core vertical's
orchestration tier and its sandboxed local tier (ADR-066 G1). Spec of record:
``docs/plans/plan-result-minimization-boundary-2026-07-12.md``.

This package is **WS1-M1 + WS1-M2**: the crossing contract, the run-scoped vault,
the pattern-layer tokenizer, the append-only provenance log, and
``ResultBoundary.cross`` (validate → tokenize → structured-return-enforce → log →
fail-closed). The NER + domain-rule detector layers (WS1-M3), the canary leakage
probe (WS1-M4), and the Loom orchestration wiring / build-time lint (WS1-M5) are
out of scope here; each has a documented extension seam:

- ``tokenizer.EntityDetector`` / ``CompositeEntityDetector`` — WS1-M3 layers.
- ``provenance.ProvenanceSink`` — WS1-M5 Loom event-backbone sink.
- ``boundary.wiring_check`` — the runtime form of the WS1-M5 build lint.
"""

from __future__ import annotations

from lab.platform.result_boundary.boundary import (
    BoundaryLeakError,
    CrossContext,
    ResultBoundary,
    WiringCheckResult,
    wiring_check,
)
from lab.platform.result_boundary.domain_rules import (
    DomainRule,
    DomainRuleDetector,
    Matcher,
    SpanMatcher,
    clear_domain_rules,
    get_domain_rules,
    register_domain_rules,
)
from lab.platform.result_boundary.envelope import (
    MAX_BOUNDED_STR_LEN,
    BoundedStr,
    Crossing,
    CrossingSchema,
    CrossingStatus,
    CrossVal,
    EnumVal,
    EvidenceRef,
    FieldSpec,
    FieldType,
    FieldViolation,
    SchemaValidation,
    Token,
    ViolationReason,
)
from lab.platform.result_boundary.leakage_probe import (
    CrossingPipeline,
    LabelledSpan,
    LeakageHit,
    LeakageProbe,
    LeakageReport,
    RecallResult,
    canary_domain_rules,
    redaction_recall,
)
from lab.platform.result_boundary.provenance import (
    Decision,
    InMemoryProvenanceSink,
    JsonlProvenanceSink,
    ProvenanceLog,
    ProvenanceRecord,
    ProvenanceSink,
    utc_now_iso,
)
from lab.platform.result_boundary.tokenizer import (
    CompositeEntityDetector,
    EntityDetector,
    EntitySpan,
    PatternEntityDetector,
    Tokenizer,
    TokenizeResult,
)
from lab.platform.result_boundary.vault import (
    InMemoryVaultSink,
    Vault,
    VaultMiss,
    VaultSink,
)

__all__ = [
    "MAX_BOUNDED_STR_LEN",
    "BoundaryLeakError",
    "BoundedStr",
    "CompositeEntityDetector",
    "CrossContext",
    "CrossVal",
    "Crossing",
    "CrossingPipeline",
    "CrossingSchema",
    "CrossingStatus",
    "Decision",
    "DomainRule",
    "DomainRuleDetector",
    "EntityDetector",
    "EntitySpan",
    "EnumVal",
    "EvidenceRef",
    "FieldSpec",
    "FieldType",
    "FieldViolation",
    "InMemoryProvenanceSink",
    "InMemoryVaultSink",
    "JsonlProvenanceSink",
    "LabelledSpan",
    "LeakageHit",
    "LeakageProbe",
    "LeakageReport",
    "Matcher",
    "PatternEntityDetector",
    "ProvenanceLog",
    "ProvenanceRecord",
    "ProvenanceSink",
    "RecallResult",
    "ResultBoundary",
    "SchemaValidation",
    "SpanMatcher",
    "Token",
    "TokenizeResult",
    "Tokenizer",
    "Vault",
    "VaultMiss",
    "VaultSink",
    "ViolationReason",
    "WiringCheckResult",
    "canary_domain_rules",
    "clear_domain_rules",
    "get_domain_rules",
    "redaction_recall",
    "register_domain_rules",
    "utc_now_iso",
    "wiring_check",
]
