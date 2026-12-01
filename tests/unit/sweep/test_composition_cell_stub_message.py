"""Pins the composition_cell stub message per 2026-06-15 audit P7.11/A1 F12."""

from typing import Any, cast

import pytest

from lab.sweep.runner.composition_cell import _stub_factory


def test_stub_factory_message_stable() -> None:
    factory = _stub_factory("retrieval")
    # _stub_factory returns a StageFactory that takes (cell, litellm_key) and
    # returns a Stage; the Stage is what raises. The cell argument is opaque to
    # the stub, so a sentinel works.
    cell = cast(Any, object())
    with pytest.raises(NotImplementedError, match="body→stage adapter not implemented"):
        factory(cell, "litellm-key")
