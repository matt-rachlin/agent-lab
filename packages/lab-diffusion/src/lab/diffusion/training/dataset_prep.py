"""Image directory → LoRA training set (survey §4 dataset-prep conventions).

Turns a folder of raw concept/reference images into the exact on-disk shape an
ai-toolkit dataset folder expects: a flat directory of resized images, each with
a **sidecar ``<stem>.txt`` caption** file (the trainer reads sidecars, survey §4:
"one ``.txt`` per image; trainers read the sidecar files"). Three transforms:

1. **Dedupe** — exact (SHA-256 of the file bytes) then near-duplicate (a small
   perceptual average-hash with a Hamming threshold), so a burst of near-identical
   frames does not dominate the tiny 6-20 image set and overfit the LoRA.
2. **Resize policy** — a survey-grounded, aspect-ratio-preserving downscale to the
   training resolution (SDXL / Z-Image native 1024; 512/768 for the low-VRAM /
   faster tier). Never upscales by default (upscaling invents no detail and only
   inflates step time — survey §6: "512 vs 1024 ~ 4x activation cost").
3. **Captioning** — a **pluggable captioner callable** ``(image_path) -> str``.
   The default :class:`LitellmVLMCaptioner` calls the local Qwen2.5-VL alias over
   the lab LiteLLM proxy (mirrors :class:`lab.diffusion.refine.LitellmVLMCritic`);
   :class:`JoyCaptionCaptioner` is the survey's *default recommendation* but is
   stubbed behind a lazy import that raises a clear install message pointing at the
   Phase-6 bootstrap (JoyCaption Beta One is a tranche-2 download, not on-box yet).
   An optional ``trigger_word`` is prepended to every caption (the character/style
   token the LoRA binds to) and optional ``tag_hints`` are appended (survey §4:
   VLM natural-language caption + booru-tag grounding concatenated).

PIL is imported lazily inside the functions, so importing this module is safe in
the torch-less gate venv (Pillow is only guaranteed in ``.venv-diffusion`` and the
training bootstrap env — see the config-additions note in the ship report).
"""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field

if TYPE_CHECKING:  # pragma: no cover - typing only
    from PIL import Image as PILImage

__all__ = [
    "IMAGE_EXTS",
    "Captioner",
    "DatasetItem",
    "DatasetManifest",
    "JoyCaptionCaptioner",
    "LitellmVLMCaptioner",
    "ResizePolicy",
    "prepare_dataset",
]

#: Raster inputs the prep pass will consider. Pickle-class / vector formats are
#: intentionally excluded; the training set is raster-only.
IMAGE_EXTS: frozenset[str] = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp"})

#: Default caption model — the local Qwen2.5-VL alias over the LiteLLM proxy,
#: the same id :mod:`lab.diffusion.refine` uses for VLM critique.
DEFAULT_CAPTION_MODEL = "qwen2.5-vl-7b-local"

_CAPTION_SYSTEM = (
    "You write concise, factual training captions for a diffusion LoRA dataset. "
    "Describe only what is visible: the subject, its pose/expression, clothing or "
    "materials, the setting, lighting, and art style. One paragraph, no preamble, "
    "no lists, no markdown, no camera/quality boilerplate, no guesses about intent."
)
_CAPTION_INSTRUCTION = (
    "Caption this image for LoRA training as a single natural-language paragraph."
)


# ---------------------------------------------------------------------------
# Captioner protocol + adapters
# ---------------------------------------------------------------------------
@runtime_checkable
class Captioner(Protocol):
    """A pluggable captioner: ``(image_path) -> caption text``.

    Any callable object matching this signature is accepted by
    :func:`prepare_dataset`, so tests inject a deterministic stub and production
    injects a VLM adapter with no branching in the prep loop.
    """

    def __call__(self, image_path: Path) -> str: ...


class LitellmVLMCaptioner:
    """Default captioner — a local Qwen2.5-VL over the lab LiteLLM proxy.

    Sends the image (base64 data URL) + a captioning instruction and returns the
    model's single-paragraph reply. Deterministic (temperature 0) so re-running
    prep on the same set reproduces captions. The proxy url + key come from
    settings (host ``:14000`` socat forward), exactly as
    :class:`lab.diffusion.refine.LitellmVLMCritic`.
    """

    def __init__(
        self,
        *,
        model: str | None = None,
        max_tokens: int = 300,
        timeout_sec: int = 120,
        actor: str = "diffusion_dataset_prep",
    ) -> None:
        self.model = model or DEFAULT_CAPTION_MODEL
        self.max_tokens = max_tokens
        self.timeout_sec = timeout_sec
        self.actor = actor

    def __call__(self, image_path: Path) -> str:
        from lab.core.settings import get_settings
        from lab.platform.litellm_client import lab_chat_completion

        settings = get_settings()
        mime = _mime_for(image_path)
        b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
        data_url = f"data:image/{mime};base64,{b64}"
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": _CAPTION_SYSTEM},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": _CAPTION_INSTRUCTION},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            },
        ]
        data, _latency_ms = lab_chat_completion(
            model=self.model,
            messages=messages,
            actor=self.actor,
            purpose="lora_dataset_caption",
            temperature=0.0,
            max_tokens=self.max_tokens,
            timeout_sec=self.timeout_sec,
            url=settings.litellm_url,
            api_key=_litellm_key(),
        )
        message = ((data.get("choices") or [{}])[0]).get("message", {}) or {}
        content = message.get("content") or ""
        if not content.strip():
            content = message.get("reasoning_content") or ""
        return _clean_caption(str(content))


class JoyCaptionCaptioner:
    """JoyCaption Beta One adapter — the survey's default recommendation.

    Purpose-built, open/uncensored diffusion-caption model (CLIP + Llama-3.1-8B,
    ~8 B → runs quantized on 12 GB). **Not on-box yet**: the weights are a
    tranche-2 download and the runner is set up by the Phase-6 bootstrap script.
    Constructing the adapter is cheap; the model import is lazy so this class can
    be referenced and type-checked in the gate venv — it only raises when
    actually invoked, with an install message pointing at the bootstrap.
    """

    def __init__(self, *, model_dir: Path | None = None, trigger_word: str | None = None) -> None:
        self.model_dir = model_dir
        self.trigger_word = trigger_word

    def __call__(self, image_path: Path) -> str:
        try:  # pragma: no cover - exercised via the not-installed path in tests
            import joycaption  # type: ignore[import-not-found]  # noqa: F401
        except ImportError as exc:  # pragma: no cover - hit when JoyCaption absent
            raise NotImplementedError(
                "JoyCaption Beta One is not installed on this box. It is a tranche-2 "
                "download set up by scripts/diffusion_lora_env_bootstrap.sh (clones the "
                "captioner runner + fetches fpgaminer/joycaption Beta One into the "
                "diffusion HF cache). Until then, use the default LitellmVLMCaptioner "
                "(qwen2.5-vl-7b-local over the LiteLLM proxy)."
            ) from exc
        raise NotImplementedError(  # pragma: no cover - unreachable until wired
            "JoyCaption runner present but not wired in this build; use LitellmVLMCaptioner."
        )


# ---------------------------------------------------------------------------
# Resize policy + manifest types
# ---------------------------------------------------------------------------
class ResizePolicy(BaseModel):
    """Survey-grounded resize policy for a 12 GB LoRA training set.

    ``target_resolution`` is the training edge length (1024 for SDXL / Z-Image
    native, 512/768 for the faster low-VRAM tier). The image is downscaled with
    aspect ratio preserved so that its **longest side** equals ``target_resolution``
    (ai-toolkit does aspect-ratio bucketing downstream, so we do NOT hard-crop to a
    square here — we only bound the size). ``allow_upscale`` defaults False: a
    smaller source is left as-is rather than invented up.
    """

    model_config = {"frozen": True}

    target_resolution: int = Field(default=1024, gt=0)
    allow_upscale: bool = False
    output_format: Literal["png", "jpg"] = "png"
    jpg_quality: int = Field(default=95, ge=1, le=100)


@dataclass(slots=True)
class DatasetItem:
    """One prepared training pair: a resized image + its caption sidecar."""

    source_path: Path
    image_path: Path
    caption_path: Path
    sha256: str
    width: int
    height: int
    caption: str


@dataclass(slots=True)
class DatasetManifest:
    """The outcome of :func:`prepare_dataset` — kept items + what was dropped."""

    out_dir: Path
    items: list[DatasetItem] = field(default_factory=list)
    dropped_exact: list[Path] = field(default_factory=list)
    dropped_near: list[Path] = field(default_factory=list)
    skipped_unreadable: list[Path] = field(default_factory=list)

    @property
    def kept(self) -> int:
        return len(self.items)

    def to_json(self) -> str:
        """Serialize the manifest (paths as strings) for the training trace."""

        def _paths(seq: Sequence[Path]) -> list[str]:
            return [str(p) for p in seq]

        def _item(it: DatasetItem) -> dict[str, Any]:
            row = asdict(it)
            for key in ("source_path", "image_path", "caption_path"):
                row[key] = str(row[key])
            return row

        payload: dict[str, Any] = {
            "out_dir": str(self.out_dir),
            "kept": self.kept,
            "items": [_item(it) for it in self.items],
            "dropped_exact": _paths(self.dropped_exact),
            "dropped_near": _paths(self.dropped_near),
            "skipped_unreadable": _paths(self.skipped_unreadable),
        }
        return json.dumps(payload, indent=2, sort_keys=True)


# ---------------------------------------------------------------------------
# The prep pass
# ---------------------------------------------------------------------------
def prepare_dataset(
    src_dir: Path,
    out_dir: Path,
    *,
    captioner: Captioner | None = None,
    resize: ResizePolicy | None = None,
    trigger_word: str | None = None,
    tag_hints: Sequence[str] = (),
    near_dup_threshold: int = 4,
    recaption: bool = True,
) -> DatasetManifest:
    """Prepare an ai-toolkit-ready training set from ``src_dir`` into ``out_dir``.

    Args:
        src_dir: directory of raw images (recursively scanned for
            :data:`IMAGE_EXTS`).
        out_dir: flat output directory; created if absent. Resized images and
            ``<stem>.txt`` caption sidecars are written here side by side.
        captioner: a pluggable ``(image_path) -> str`` callable. Defaults to
            :class:`LitellmVLMCaptioner` (constructed lazily so no proxy call is
            made when ``recaption`` is False or the set is empty).
        resize: :class:`ResizePolicy`; defaults to 1024-longest-side, no upscale.
        trigger_word: optional token prepended to every caption (the LoRA's
            character/style trigger). Leading/trailing whitespace is normalized.
        tag_hints: optional booru-style tags appended to every caption (survey §4
            VLM-caption + tags concatenation).
        near_dup_threshold: max average-hash Hamming distance for two images to be
            treated as near-duplicates (0 disables near-dup dropping; exact
            SHA-256 dedupe always runs).
        recaption: when False, an existing ``<stem>.txt`` sidecar already present
            in ``src_dir`` for a kept image is copied through instead of calling
            the captioner (lets a human pre-caption and skip the VLM).

    Returns:
        A :class:`DatasetManifest` listing kept items and everything dropped.
    """
    policy = resize or ResizePolicy()
    out_dir.mkdir(parents=True, exist_ok=True)

    sources = sorted(_iter_image_files(src_dir))
    manifest = DatasetManifest(out_dir=out_dir)

    seen_sha: set[str] = set()
    kept_hashes: list[tuple[int, Path]] = []
    trigger = (trigger_word or "").strip()

    # Resolve the captioner once (only if we will actually caption something).
    active_captioner = captioner
    if active_captioner is None and recaption:
        active_captioner = LitellmVLMCaptioner()

    for src in sources:
        try:
            raw = src.read_bytes()
        except OSError:
            manifest.skipped_unreadable.append(src)
            continue
        sha = hashlib.sha256(raw).hexdigest()
        if sha in seen_sha:
            manifest.dropped_exact.append(src)
            continue

        img = _load_rgb(src)
        if img is None:
            manifest.skipped_unreadable.append(src)
            continue

        if near_dup_threshold > 0:
            ahash = _average_hash(img)
            if any(_hamming(ahash, h) <= near_dup_threshold for h, _ in kept_hashes):
                manifest.dropped_near.append(src)
                continue
            kept_hashes.append((ahash, src))

        seen_sha.add(sha)

        resized = _apply_resize(img, policy)
        stem = _safe_stem(src, taken=out_dir)
        image_path = out_dir / f"{stem}.{policy.output_format}"
        _save_image(resized, image_path, policy)
        width, height = int(resized.size[0]), int(resized.size[1])

        caption = _resolve_caption(
            src=src,
            image_path=image_path,
            captioner=active_captioner,
            recaption=recaption,
        )
        caption_body = _compose_caption(caption, trigger=trigger, tag_hints=tag_hints)
        caption_path = out_dir / f"{stem}.txt"
        caption_path.write_text(caption_body + "\n", encoding="utf-8")

        manifest.items.append(
            DatasetItem(
                source_path=src,
                image_path=image_path,
                caption_path=caption_path,
                sha256=sha,
                width=width,
                height=height,
                caption=caption_body,
            )
        )

    return manifest


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------
def _iter_image_files(src_dir: Path) -> list[Path]:
    if not src_dir.is_dir():
        raise NotADirectoryError(f"dataset source is not a directory: {src_dir}")
    return [p for p in src_dir.rglob("*") if p.is_file() and p.suffix.lower() in IMAGE_EXTS]


def _load_rgb(path: Path) -> PILImage.Image | None:
    """Open ``path`` as an RGB PIL image, or None if it can't be decoded."""
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(path) as im:
            return im.convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError):
        return None


def _apply_resize(img: PILImage.Image, policy: ResizePolicy) -> PILImage.Image:
    from PIL import Image

    w, h = int(img.size[0]), int(img.size[1])
    longest = max(w, h)
    if longest == policy.target_resolution:
        return img
    if longest < policy.target_resolution and not policy.allow_upscale:
        return img
    scale = policy.target_resolution / float(longest)
    new_w = max(1, round(w * scale))
    new_h = max(1, round(h * scale))
    return img.resize((new_w, new_h), Image.Resampling.LANCZOS)


def _save_image(img: PILImage.Image, path: Path, policy: ResizePolicy) -> None:
    if policy.output_format == "jpg":
        img.save(path, format="JPEG", quality=policy.jpg_quality)
    else:
        img.save(path, format="PNG")


def _average_hash(img: PILImage.Image, hash_size: int = 8) -> int:
    """A 64-bit perceptual average-hash (no external imagehash dependency)."""
    from PIL import Image

    small = img.convert("L").resize((hash_size, hash_size), Image.Resampling.BILINEAR)
    # Mode "L" → one byte per pixel; ``tobytes`` is the non-deprecated pixel read.
    pixels: list[int] = list(small.tobytes())
    avg = sum(pixels) / float(len(pixels))
    bits = 0
    for px in pixels:
        bits = (bits << 1) | (1 if px >= avg else 0)
    return bits


def _hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def _safe_stem(src: Path, *, taken: Path) -> str:
    """A filesystem-safe, collision-free output stem for ``src``."""
    base = "".join(c if (c.isalnum() or c in "-_") else "_" for c in src.stem) or "img"
    candidate = base
    i = 1
    while (taken / f"{candidate}.png").exists() or (taken / f"{candidate}.jpg").exists():
        candidate = f"{base}_{i}"
        i += 1
    return candidate


def _resolve_caption(
    *,
    src: Path,
    image_path: Path,
    captioner: Captioner | None,
    recaption: bool,
) -> str:
    if not recaption:
        sidecar = src.with_suffix(".txt")
        if sidecar.exists():
            return _clean_caption(sidecar.read_text(encoding="utf-8"))
    if captioner is None:
        return ""
    return _clean_caption(captioner(image_path))


def _compose_caption(caption: str, *, trigger: str, tag_hints: Sequence[str]) -> str:
    parts: list[str] = []
    if trigger:
        parts.append(trigger)
    body = caption.strip()
    if body:
        parts.append(body)
    tags = [t.strip() for t in tag_hints if t.strip()]
    if tags:
        parts.append(", ".join(tags))
    return ", ".join(parts).strip(", ").strip()


def _clean_caption(text: str) -> str:
    """Collapse whitespace and strip markdown/quote noise from a VLM caption."""
    cleaned = " ".join(text.replace("\r", " ").split())
    return cleaned.strip().strip('"').strip()


def _mime_for(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in {".jpg", ".jpeg"}:
        return "jpeg"
    if ext == ".webp":
        return "webp"
    if ext == ".bmp":
        return "bmp"
    return "png"


def _litellm_key() -> str:
    from lab.core.settings import get_settings

    settings = get_settings()
    if settings.litellm_key:
        return settings.litellm_key
    key_path = settings.services_root / "litellm-master-key"
    return key_path.read_text().strip() if key_path.exists() else ""
