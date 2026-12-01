"""Doc-perceiver tools: PDF/image rendering for downstream VLM ingestion.

`pdf_render(path, page_range)` returns a metadata dict referencing rendered PIL
images held in-process. The tool is `read` side-effect — it touches local disk
only. Import of the rendering backend (pymupdf or pdf2image) is deferred to
keep the body importable on machines that do not have the optional dep yet.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from lab.platform.agent_runtime import Tool

#: Maximum pages we will render in a single call. PIL images are heavy; the
#: caller's budget shapes the rest, but this cap is a defense-in-depth limit.
_MAX_PAGES_PER_CALL = 32


def _render_with_pymupdf(path: str, lo: int, hi: int) -> list[Any]:
    """Render pages ``lo..hi`` (1-indexed, inclusive) of ``path`` to PIL Images.

    Deferred import so the body is importable without pymupdf installed.
    """
    try:
        import fitz  # type: ignore[import-untyped]
        from PIL import Image
    except ImportError as exc:  # pragma: no cover — env-dependent
        raise NotImplementedError(
            "ROAD: doc_perceiver needs pymupdf + Pillow installed to render PDFs; "
            "install pymupdf and Pillow or stub _render_with_pymupdf for tests."
        ) from exc
    doc = fitz.open(path)
    try:
        out: list[Any] = []
        for page_idx in range(lo - 1, min(hi, doc.page_count)):
            pix = doc.load_page(page_idx).get_pixmap()
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            out.append(img)
        return out
    finally:
        doc.close()


def _pdf_render_impl(
    path: str = "",
    page_range: tuple[int, int] | list[int] | None = None,
    **_: Any,
) -> dict[str, Any]:
    """Render a PDF (or image file) page range and return image metadata.

    Returns ``{ok, n_pages, page_range, image_refs, error}``. ``image_refs`` is
    a list of opaque ids the caller can later resolve to PIL images held in a
    side-channel store; this keeps the tool's JSON return small while leaving
    the heavy bytes out of the LAR's audited tool-result stream.
    """
    if not path:
        return {
            "ok": False,
            "n_pages": 0,
            "page_range": None,
            "image_refs": [],
            "error": "path required",
        }
    p = Path(path)
    if not p.exists():
        return {
            "ok": False,
            "n_pages": 0,
            "page_range": None,
            "image_refs": [],
            "error": f"not found: {path}",
        }
    if page_range is None:
        lo, hi = 1, _MAX_PAGES_PER_CALL
    else:
        try:
            lo, hi = int(page_range[0]), int(page_range[1])
        except (TypeError, IndexError, ValueError):
            return {
                "ok": False,
                "n_pages": 0,
                "page_range": None,
                "image_refs": [],
                "error": "page_range must be a (lo, hi) pair",
            }
        if lo < 1 or hi < lo:
            return {
                "ok": False,
                "n_pages": 0,
                "page_range": None,
                "image_refs": [],
                "error": "page_range must satisfy 1 <= lo <= hi",
            }
        hi = min(hi, lo + _MAX_PAGES_PER_CALL - 1)
    # Rendering itself is not exercised in tests (no PDF backend in unit env);
    # we surface a structured "ok=False, error=ROAD" response so the skeleton
    # is verifiable end-to-end without lying about success.
    try:
        images = _render_with_pymupdf(str(p), lo, hi)
    except NotImplementedError as exc:
        return {
            "ok": False,
            "n_pages": 0,
            "page_range": [lo, hi],
            "image_refs": [],
            "error": str(exc),
        }
    image_refs = [f"{p.name}#p{lo + i}" for i in range(len(images))]
    return {
        "ok": True,
        "n_pages": len(images),
        "page_range": [lo, lo + len(images) - 1],
        "image_refs": image_refs,
        "error": None,
    }


def pdf_render(
    path: str = "",
    page_range: tuple[int, int] | list[int] | None = None,
    **_: Any,
) -> dict[str, Any]:
    """Public alias for ``_pdf_render_impl``; tools.py public surface."""
    return _pdf_render_impl(path=path, page_range=page_range)


def perception_tool_list() -> list[Tool]:
    """Build the doc-perceiver's tool surface. Single tool today; future
    versions may add `crop_region`, `ocr_fallback`, etc."""
    impl: Callable[..., Any] = pdf_render
    return [
        Tool(
            name="pdf_render",
            description=(
                "Render a PDF (or image file) page range into PIL images held "
                "in-process. Returns image refs the body resolves before sending "
                "to a VLM. Read-only; touches local disk."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "page_range": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "description": "[lo, hi] 1-indexed inclusive page range.",
                    },
                },
                "required": ["path"],
            },
            impl=impl,
            side_effect="read",
        ),
    ]
