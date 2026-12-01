"""Policy validation for ONNX graphs admitted by ADR-074."""

from __future__ import annotations

from collections.abc import Iterator
from os import PathLike
from typing import Any

__all__ = ["ALLOWED_DOMAINS", "validate_onnx"]

ALLOWED_DOMAINS = frozenset({"", "ai.onnx", "ai.onnx.ml"})


def _nodes(container: Any) -> Iterator[Any]:
    """Yield every node, including nodes nested in graph-valued attributes."""

    for node in container.node:
        yield node
        for attribute in node.attribute:
            if attribute.HasField("g"):
                yield from _nodes(attribute.g)
            for graph in attribute.graphs:
                yield from _nodes(graph)


def validate_onnx(path: str | PathLike[str]) -> None:
    """Load ``path`` and reject nodes outside the standard ONNX domains.

    An empty domain is ONNX's canonical spelling for the core operator set.
    ``ai.onnx`` is accepted as its explicit equivalent, and ``ai.onnx.ml`` is
    the only standard extension admitted by the amendment.  Local functions
    and control-flow subgraphs are inspected as well as the top-level graph.
    """

    import onnx  # type: ignore[import-not-found]

    model = onnx.load_model(path, load_external_data=False)
    containers = [model.graph, *model.functions]
    for training_info in model.training_info:
        containers.extend((training_info.initialization, training_info.algorithm))
    for container in containers:
        for node in _nodes(container):
            domain = node.domain or ""
            if domain not in ALLOWED_DOMAINS:
                op_name = f"{domain}::{node.op_type}"
                raise ValueError(f"ONNX custom domain is forbidden by ADR-074: {op_name}")
