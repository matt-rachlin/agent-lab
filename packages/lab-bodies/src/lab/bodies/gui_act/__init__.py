"""lab.bodies.gui_act — GUI-Owl-7B-backed screenshot-grounded GUI action body.

GUI-Owl-7B (arXiv 2508.15144) at bf16 on the lab's single RTX 3080 Ti
(12 GB). Model is loaded lazily at first call from
``/data/lab/models/gui-owl-7b-bf16/`` (HF ``mPLUG/GUI-Owl-7B`` rev
``7c1644c0288da07435a485701d0fea0ac353f38a``).

The body is registered in :mod:`lab.bodies._verification_registry` as
``REQUIRED`` — :func:`gui_act` emits actions that can change real
system state and needs a downstream ``verifier_stage`` gate
(ADR-014 amendment 2026-06-18). The EXP-050 smoke gates verifier_stage
round-trip per the registry; the full N=8 matrix uses the LLM-judge
pinned in ``conf/sweep/exp-050-gui-owl-deploy-smoke.yaml``.

Pre-reg: ``docs/exp/EXP-050-gui-owl-deploy-smoke.md``.
"""

from lab.bodies.gui_act.gui_act import Action, ActionType, gui_act

__all__ = [
    "Action",
    "ActionType",
    "gui_act",
]
