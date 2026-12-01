"""Heddle — event-sourced lab agent platform (Slices 0-3 + Mode-B pipelines)."""

from lab.heddle.control_server import ControlSurface, build_server
from lab.heddle.runs.artifacts import ArtifactRef, ArtifactStore
from lab.heddle.runs.bus import Bus
from lab.heddle.runs.container import (
    build_pipeline_command,
    build_runtime_command,
    pipeline_image_tag,
    run_container_command,
)
from lab.heddle.runs.events import Event, EventType
from lab.heddle.runs.interaction import (
    InteractionRecord,
    InteractionSink,
    InteractionTrace,
    Usage,
    export_interaction,
    get_interaction,
    interaction_aggregates,
    interactions_for_run,
    list_interactions,
    project_interaction,
)
from lab.heddle.runs.pipeline import (
    CloudBudget,
    PipelineContext,
    PipelineRegistry,
    PipelineResult,
    PipelineSpec,
    PipelineStatus,
    Resources,
)
from lab.heddle.runs.pipeline_run import run_pipeline
from lab.heddle.runs.store import EventStore, RunState, RunStatus, RunSummary
from lab.heddle.runs.worker import AgentSpec, ListSink, LiteLLMClient, StubLLM, run_worker

__all__ = [
    "AgentSpec",
    "ArtifactRef",
    "ArtifactStore",
    "Bus",
    "CloudBudget",
    "ControlSurface",
    "Event",
    "EventStore",
    "EventType",
    "InteractionRecord",
    "InteractionSink",
    "InteractionTrace",
    "ListSink",
    "LiteLLMClient",
    "PipelineContext",
    "PipelineRegistry",
    "PipelineResult",
    "PipelineSpec",
    "PipelineStatus",
    "Resources",
    "RunState",
    "RunStatus",
    "RunSummary",
    "StubLLM",
    "Usage",
    "build_pipeline_command",
    "build_runtime_command",
    "build_server",
    "export_interaction",
    "get_interaction",
    "interaction_aggregates",
    "interactions_for_run",
    "list_interactions",
    "pipeline_image_tag",
    "project_interaction",
    "run_container_command",
    "run_pipeline",
    "run_worker",
]
