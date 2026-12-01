"""lab.bodies.chain_of_agents — Chain-of-Agents (Zhang & Zhang NeurIPS 2024).

Long-context workers process input chunks sequentially. Each worker
receives the running summary from the previous worker plus its chunk;
the worker emits an updated summary. A final manager LAR synthesizes
the answer from the chunk summaries.

Empirical claim (Zhang & Zhang arXiv:2406.02818): beats RAG and full-
context baselines by up to 10% on NarrativeQA / MuSiQue. The lab uses
this for long documents that exceed any single body's context budget.

Tier per ADR-026: worker_model + manager_model are independent.
Actor names: ``chain_of_agents_worker``, ``chain_of_agents_manager``.
"""

from lab.bodies.chain_of_agents.body import (
    ChainOfAgentsAnswer,
    chain_of_agents,
)

__all__ = ["ChainOfAgentsAnswer", "chain_of_agents"]
