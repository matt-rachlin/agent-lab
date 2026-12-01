"""Executable policy proofs for the standard-domain-only ONNX validator."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

# onnx is an optional dep (not in the base .venv); skip cleanly rather than
# erroring the whole lab-platform collection when it's absent.
onnx = pytest.importorskip("onnx")
from onnx import TensorProto, helper  # type: ignore[import-not-found]  # noqa: E402

from lab.platform.onnx_validator import validate_onnx  # noqa: E402


def _save(path: Path, node: Any, *, opsets: list[Any]) -> Path:
    x = helper.make_tensor_value_info("x", TensorProto.FLOAT, [1])
    y = helper.make_tensor_value_info("y", TensorProto.FLOAT, [1])
    graph = helper.make_graph([node], "domain-policy", [x], [y])
    onnx.save_model(helper.make_model(graph, opset_imports=opsets), path)
    return path


def test_standard_domains_are_allowed(tmp_path: Path) -> None:
    default_path = _save(
        tmp_path / "default.onnx",
        helper.make_node("Identity", ["x"], ["y"]),
        opsets=[helper.make_opsetid("", 21)],
    )
    core_path = _save(
        tmp_path / "core.onnx",
        helper.make_node("Identity", ["x"], ["y"], domain="ai.onnx"),
        opsets=[helper.make_opsetid("ai.onnx", 21)],
    )
    ml_path = _save(
        tmp_path / "ml.onnx",
        helper.make_node("Scaler", ["x"], ["y"], domain="ai.onnx.ml"),
        opsets=[helper.make_opsetid("ai.onnx.ml", 5)],
    )

    validate_onnx(default_path)
    validate_onnx(core_path)
    validate_onnx(ml_path)
    print("validated_domains=['', 'ai.onnx', 'ai.onnx.ml']")


def test_custom_domain_is_rejected_with_required_message(tmp_path: Path) -> None:
    path = _save(
        tmp_path / "custom_op.onnx",
        helper.make_node("Warp", ["x"], ["y"], domain="vendor.cuda"),
        opsets=[helper.make_opsetid("vendor.cuda", 1)],
    )

    with pytest.raises(ValueError, match="custom domain") as caught:
        validate_onnx(path)
    assert "vendor.cuda::Warp" in str(caught.value)
    print(f"rejected={caught.value}")


def test_custom_domain_in_nested_subgraph_is_rejected(tmp_path: Path) -> None:
    x = helper.make_tensor_value_info("x", TensorProto.FLOAT, [1])
    y = helper.make_tensor_value_info("y", TensorProto.FLOAT, [1])
    custom = helper.make_node("Nested", ["x"], ["y"], domain="acme.ops")
    branch = helper.make_graph([custom], "branch", [x], [y])
    condition = helper.make_tensor("condition", TensorProto.BOOL, [], [True])
    node = helper.make_node("If", ["condition"], ["y"], then_branch=branch, else_branch=branch)
    graph = helper.make_graph([node], "nested", [x], [y], initializer=[condition])
    path = tmp_path / "nested.onnx"
    onnx.save_model(
        helper.make_model(
            graph,
            opset_imports=[helper.make_opsetid("", 21), helper.make_opsetid("acme.ops", 1)],
        ),
        path,
    )

    with pytest.raises(ValueError, match="custom domain"):
        validate_onnx(path)


def test_custom_domain_in_training_graph_is_rejected(tmp_path: Path) -> None:
    x = helper.make_tensor_value_info("x", TensorProto.FLOAT, [1])
    y = helper.make_tensor_value_info("y", TensorProto.FLOAT, [1])
    main = helper.make_graph([helper.make_node("Identity", ["x"], ["y"])], "main", [x], [y])
    training = helper.make_graph(
        [helper.make_node("Update", ["x"], ["y"], domain="trainer.ops")],
        "training",
        [x],
        [y],
    )
    training_info = onnx.TrainingInfoProto()
    training_info.algorithm.CopyFrom(training)
    model = helper.make_model(
        main,
        opset_imports=[helper.make_opsetid("", 21), helper.make_opsetid("trainer.ops", 1)],
    )
    model.training_info.append(training_info)
    path = tmp_path / "training.onnx"
    onnx.save_model(model, path)

    with pytest.raises(ValueError, match="custom domain"):
        validate_onnx(path)
