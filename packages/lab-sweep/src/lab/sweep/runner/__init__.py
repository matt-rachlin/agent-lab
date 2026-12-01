"""runner package — façade re-exporting every name the old runner.py exposed.

All callers that do ``from lab.sweep.runner import X`` or
``import lab.sweep.runner`` continue to work unchanged.

NOTE: some names are imported here purely so that test monkeypatching via
``monkeypatch.setattr(runner_mod, "X", ...)`` resolves to the attribute on
this module.  The sub-modules look up those names through ``sys.modules``
at call time (see each sub-module's ``_r()`` helper) so the patch propagates.
"""

from __future__ import annotations

import psycopg

from lab.core.gpu_lease import gpu_lease
from lab.core.manifest import capture as capture_manifest
from lab.core.settings import get_settings
from lab.platform.model_pool import ModelPool, plan_for_cell
from lab.sweep.config import (
    RunConfig,  # re-exported for callers that do from lab.sweep.runner import RunConfig
)
from lab.sweep.runner.agent_cell import _execute_agent_cell
from lab.sweep.runner.bfcl_cell import _execute_bfcl_cell
from lab.sweep.runner.cells import (
    _execute_single_turn,
    _is_agent_cell,
    _is_bfcl_cell,
    execute_cell,
)
from lab.sweep.runner.composition_cell import (
    STAGE_REGISTRY,
    UnknownStageError,
    _execute_composition_cell,
    _is_composition_cell,
)
from lab.sweep.runner.judge_panel_cell import (
    JUDGE_PANEL_SCAFFOLD,
    _execute_judge_panel_cell,
    _is_judge_panel_cell,
)
from lab.sweep.runner.orchestrator import (
    _model_defaults_for,
    _run_resident_batch,
    main,
    run_sweep,
)
from lab.sweep.runner.persistence import (
    _advance_agent_validity,
    _advance_bfcl_validity,
    _advance_single_turn_validity,
    _insert_run,
    _mirror_cell_to_mlflow,
    _mirror_scoreboard_tags_to_mlflow,
    _persist_bfcl_eval_result,
    _persist_trace,
)
from lab.sweep.runner.reconcile import (
    CellState,
    Reconciliation,
    reconcile_sweep,
)
from lab.sweep.runner.runtime import (
    _SANDBOX_IMAGE_HASH_PATH,
    PIDFILE_DIR,
    ImageHashDriftError,
    _clear_pidfile,
    _install_signal_handlers,
    _read_sandbox_image_hash,
    _write_pidfile,
    read_pidfile,
)
from lab.sweep.runner.schedule import (
    SLOW_MODEL_CAPABILITY,
    Cell,
    CellResult,
    SlowModelGateError,
    _done_run_ids,
    _ensure_experiment,
    _models_lookup,
    _slow_models_in,
    expand_matrix,
)
from lab.sweep.runner.status import (
    SweepStatus,
    cancel_sweep,
    get_sweep_status,
    preflight_litellm_keep_alive_or_raise,
)
from lab.sweep.runner.transport import (
    _LOCAL_BACKENDS,
    _RESIDENT_BATCH_BACKENDS,
    _build_messages,
    _call_litellm,
    _call_litellm_with_tools,
    _is_local_backend,
    _request_record,
    _resident_batch_model,
)

__all__ = [
    "JUDGE_PANEL_SCAFFOLD",
    "PIDFILE_DIR",
    "SLOW_MODEL_CAPABILITY",
    # composition (ADR-014, EXP-018)
    "STAGE_REGISTRY",
    # transport
    "_LOCAL_BACKENDS",
    "_RESIDENT_BATCH_BACKENDS",
    # runtime
    "_SANDBOX_IMAGE_HASH_PATH",
    # schedule
    "Cell",
    "CellResult",
    "CellState",
    "ImageHashDriftError",
    # core imports exposed for test monkeypatching
    "ModelPool",
    "Reconciliation",
    "RunConfig",
    "SlowModelGateError",
    "SweepStatus",
    "UnknownStageError",
    # persistence
    "_advance_agent_validity",
    "_advance_bfcl_validity",
    "_advance_single_turn_validity",
    "_build_messages",
    "_call_litellm",
    "_call_litellm_with_tools",
    "_clear_pidfile",
    "_done_run_ids",
    "_ensure_experiment",
    # agent_cell
    "_execute_agent_cell",
    # cells
    "_execute_bfcl_cell",
    "_execute_composition_cell",
    "_execute_judge_panel_cell",
    "_execute_single_turn",
    "_insert_run",
    "_install_signal_handlers",
    "_is_agent_cell",
    "_is_bfcl_cell",
    "_is_composition_cell",
    "_is_judge_panel_cell",
    "_is_local_backend",
    "_mirror_cell_to_mlflow",
    "_mirror_scoreboard_tags_to_mlflow",
    # orchestrator
    "_model_defaults_for",
    "_models_lookup",
    "_persist_bfcl_eval_result",
    "_persist_trace",
    "_read_sandbox_image_hash",
    "_request_record",
    "_resident_batch_model",
    "_run_resident_batch",
    "_slow_models_in",
    "_write_pidfile",
    "cancel_sweep",
    # re-exported from third-party packages for test monkeypatching
    "capture_manifest",
    "execute_cell",
    "expand_matrix",
    "get_settings",
    "get_sweep_status",
    "gpu_lease",
    "main",
    "plan_for_cell",
    "preflight_litellm_keep_alive_or_raise",
    "psycopg",
    "read_pidfile",
    "reconcile_sweep",
    "run_sweep",
]
