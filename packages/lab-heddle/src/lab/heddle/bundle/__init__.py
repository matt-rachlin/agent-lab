"""Agent-System Bundle (ASB) — Heddle's canonical deployable manifest (ADR-079).

The **Agent-System Bundle** is the pre-execution *identity* of a deployable agent system:
a versioned, content-addressed manifest binding one system to its body, tools/grants,
model/route policy, optional knowledge base, evaluation certificate, container digest, and
rollback/expiry policy. It is the charter's #1 highest-leverage gap (§3, §6.1).

Do not confuse this with :mod:`lab.heddle.runs.bundle` (``heddle-bundle/1``), which is a
*replay bundle* — post-run evidence (event log + artifact blobs) of what a run *did*. The
ASB is what *produces* runs; the replay bundle records them. They are linked by digest: a
run reports the ``asb_digest`` it executed under (ADR-079 §6).
"""

from __future__ import annotations

from lab.heddle.bundle._pg_store import PgBundleStore
from lab.heddle.bundle._store import BundleStore, FileBundleStore
from lab.heddle.bundle.capabilities import (
    BUILTIN_CAPABILITIES,
    ToolCapability,
    has_danger,
    reconcile,
)
from lab.heddle.bundle.certify import (
    SuiteRunner,
    SuiteRunReport,
    run_report_card,
)
from lab.heddle.bundle.fresh_eval import (
    BfclPassRate,
    FreshEvalSuiteRunner,
    compute_bfcl_pass_rate,
)
from lab.heddle.bundle.gate import (
    DEPLOYABLE_TIER,
    GATING_AXES,
    AxisStatus,
    Decision,
    ScoreboardAxis,
    ScoreboardResolver,
    ScoreboardRow,
    decide_ship,
    make_deploy_evaluator,
)
from lab.heddle.bundle.gate_adapter import (
    make_db_resolver,
    tierverdict_to_row,
)
from lab.heddle.bundle.knowledge import seal_knowledge_base
from lab.heddle.bundle.manifest import (
    BUNDLE_SCHEMA,
    AgentSystemBundle,
    BodyRef,
    BundleValidationError,
    Certificate,
    CompositionRef,
    ContainerRef,
    EgressPolicy,
    Expiry,
    KnowledgeBaseRef,
    ModelPolicy,
    Route,
    ToolGrant,
    compute_digest,
)
from lab.heddle.bundle.registry import (
    BundleRecord,
    BundleRegistry,
    BundleState,
    RegistryError,
    Transition,
    pg_bundle_registry,
)
from lab.heddle.bundle.report_card import (
    RunTrustRung,
    SuiteOutcome,
    TierStatus,
    attach_certificate,
    build_certificate,
    derive_verdict,
    map_trust_level,
)

__all__ = [
    "BUILTIN_CAPABILITIES",
    "BUNDLE_SCHEMA",
    "DEPLOYABLE_TIER",
    "GATING_AXES",
    "AgentSystemBundle",
    "AxisStatus",
    "BfclPassRate",
    "BodyRef",
    "BundleRecord",
    "BundleRegistry",
    "BundleState",
    "BundleStore",
    "BundleValidationError",
    "Certificate",
    "CompositionRef",
    "ContainerRef",
    "Decision",
    "EgressPolicy",
    "Expiry",
    "FileBundleStore",
    "FreshEvalSuiteRunner",
    "KnowledgeBaseRef",
    "ModelPolicy",
    "PgBundleStore",
    "RegistryError",
    "Route",
    "RunTrustRung",
    "ScoreboardAxis",
    "ScoreboardResolver",
    "ScoreboardRow",
    "SuiteOutcome",
    "SuiteRunReport",
    "SuiteRunner",
    "TierStatus",
    "ToolCapability",
    "ToolGrant",
    "Transition",
    "attach_certificate",
    "build_certificate",
    "compute_bfcl_pass_rate",
    "compute_digest",
    "decide_ship",
    "derive_verdict",
    "has_danger",
    "make_db_resolver",
    "make_deploy_evaluator",
    "map_trust_level",
    "pg_bundle_registry",
    "reconcile",
    "run_report_card",
    "seal_knowledge_base",
    "tierverdict_to_row",
]
