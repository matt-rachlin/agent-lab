"""Pin Hugging Face consumers to the dedicated model cache before any HF import.

CRITICAL ENV FACT (m-box): the box default HF cache ``~/.cache/huggingface`` is a
**symlink onto /data RAID0**. Diffusion weights instead live in a dedicated cache
on /home (``~/.cache/huggingface-diffusion/hub``, settings key
``diffusion_hf_cache``). ``huggingface_hub`` and ``diffusers`` read
``HF_HOME`` / ``HF_HUB_CACHE`` **at import time** to resolve cache paths, so the
env must be pinned *before* the first such import — not after.

:func:`pin_hf_cache` is therefore called as the very first line of every process
that will load a model (``worker.py``, ``service.py``, the backend's own load
path as a belt-and-suspenders guard). It is pure stdlib + ``lab.core.settings``
— no torch, no huggingface import — so importing this module is safe in the
torch-less gate venv and cannot itself trigger the path resolution it guards
against.

Idempotent and non-clobbering by default: if ``HF_HOME`` is already set to a
non-/data path the caller has chosen deliberately, we respect it; only a /data
symlink target (or an unset var) is repointed at the diffusion cache.

**Env alone is not enough once the libraries are imported.** ``huggingface_hub``
freezes each cache path into a *module constant* at its own import
(``huggingface_hub.constants.HF_HUB_CACHE`` and friends), and ``diffusers`` /
``transformers`` re-export or re-derive some of them. Setting the env var after
that point changes nothing the loaders read — :func:`pin_hf_cache` was a silent
no-op in exactly the case it exists to prevent (2026-07-15: every video load
resolved against the /data RAID0 symlink, an ADR-074 rule 6 violation that hid
behind duplicate Wan copies happening to live there). So :func:`pin_hf_cache`
also **re-pins the already-imported constants** — see
:func:`_repin_imported_constants`. Calling it before the imports is still the
right order; the re-pin is what makes a late call correct rather than silent.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

__all__ = ["diffusion_cache_root", "pin_hf_cache"]

_log = logging.getLogger("lab.platform.hf_env")

#: The box's default HF home — where ``huggingface-cli login`` put the token.
#: Repointing ``HF_HOME`` at the diffusion cache moves ``HF_TOKEN_PATH`` with it
#: (huggingface_hub derives it as ``$HF_HOME/token`` at import), which would
#: orphan that token and 401 every *gated* repo — FLUX.1-dev being the first one
#: the domain loads. :func:`pin_hf_cache` therefore re-points ``HF_TOKEN_PATH``
#: back here. We reference the token file, never copy the secret.
_DEFAULT_HF_HOME = Path("~/.cache/huggingface").expanduser()


def diffusion_cache_root() -> Path:
    """The dedicated diffusion HF cache root (``settings.diffusion_hf_cache``)."""
    from lab.core.settings import get_settings

    return Path(get_settings().diffusion_hf_cache).expanduser()


def _resolves_onto_data(value: str | None) -> bool:
    """True if ``value`` is unset/empty or its realpath lands under /data RAID0."""
    if not value:
        return True
    try:
        return os.path.realpath(os.path.expanduser(value)).startswith("/data")
    except OSError:  # pragma: no cover - defensive; realpath rarely raises here
        return True


#: Packages that freeze an HF cache path into a module-level constant at import.
#: ``huggingface_hub`` owns the originals; ``diffusers`` and ``transformers``
#: each ``from huggingface_hub.constants import HF_HOME`` (a *copy* the re-pin
#: must reach) and re-derive ``HF_MODULES_CACHE`` from it.
_CACHE_CONSTANT_PACKAGES: tuple[str, ...] = ("huggingface_hub", "diffusers", "transformers")


def _cache_constant_values(root: Path) -> dict[str, str]:
    """The frozen-constant name → correct value map for a diffusion cache ``root``.

    Mirrors how ``huggingface_hub.constants`` derives each path from ``HF_HOME``,
    so a constant already imported elsewhere lands on the same value a fresh
    import would compute. ``default_cache_path`` / ``HUGGINGFACE_*`` are the
    legacy aliases that module still defines and some callers still read.
    """
    hub = root / "hub"
    assets = root / "assets"
    return {
        "HF_HOME": str(root),
        "HF_HUB_CACHE": str(hub),
        "HUGGINGFACE_HUB_CACHE": str(hub),
        "default_cache_path": str(hub),
        "HF_ASSETS_CACHE": str(assets),
        "HUGGINGFACE_ASSETS_CACHE": str(assets),
        "HF_XET_CACHE": str(root / "xet"),
        "HF_MODULES_CACHE": str(root / "modules"),
    }


def _is_cache_constant_module(name: str) -> bool:
    """True for a module inside one of :data:`_CACHE_CONSTANT_PACKAGES`.

    Matches on the package boundary (``transformers`` / ``transformers.utils.hub``)
    so an unrelated ``transformers_foo`` is never rewritten.
    """
    return any(name == pkg or name.startswith(f"{pkg}.") for pkg in _CACHE_CONSTANT_PACKAGES)


def _repin_imported_constants(root: Path, *, force: bool) -> list[str]:
    """Rewrite HF cache constants already frozen into imported modules; return them.

    This is what makes :func:`pin_hf_cache` work when ``huggingface_hub`` (or
    ``diffusers``, which imports it) got imported first — the env var is read only
    at *their* import, so without this the pin is a silent no-op and every load
    resolves against the box-default cache on the /data RAID0 symlink.

    Rewrites both the originals (``huggingface_hub.constants``, read by the
    download path as ``constants.HF_HUB_CACHE`` at call time) and the
    ``from ... import`` **copies** that a module-attribute rewrite of ``constants``
    alone would miss (``huggingface_hub.utils._cache_manager.HF_HUB_CACHE``,
    ``huggingface_hub.utils._cache_assets.HF_ASSETS_CACHE``,
    ``diffusers.utils.constants.HF_HOME``).

    Applies the same non-clobbering rule as the env: a constant is repinned only
    when its current value resolves onto /data (the box default we are fixing) or
    ``force`` is set — a deliberate non-/data value is left alone.

    Reads each module's ``__dict__`` directly rather than via :func:`getattr`, and
    that is load-bearing, not style: ``transformers`` and ``diffusers`` are
    ``_LazyModule``\\s whose ``__getattr__`` **imports a submodule** to resolve an
    unknown name. Probing them with ``getattr`` therefore drags in the entire model
    zoo as a side effect of *pinning a cache path* — on this box that surfaced
    immediately as an unrelated ``timm``/``transformers`` incompatibility crashing
    the pin (2026-07-15). ``__dict__`` sees exactly the already-bound globals,
    which is precisely the set that can hold a frozen copy. So this stays pure
    ``sys.modules`` inspection: it imports nothing, triggers no lazy resolution,
    and is safe in the torch-less gate.
    """
    values = _cache_constant_values(root)
    repinned: list[str] = []
    for mod_name, module in list(sys.modules.items()):
        if module is None or not _is_cache_constant_module(mod_name):
            continue
        namespace = getattr(module, "__dict__", None)
        if not isinstance(namespace, dict):  # pragma: no cover - exotic module object
            continue
        for const_name, new_value in values.items():
            current = namespace.get(const_name)
            if not isinstance(current, str) or current == new_value:
                continue
            if not (force or _resolves_onto_data(current)):
                continue  # a deliberate non-/data value — respect it
            namespace[const_name] = new_value  # rebind in place (no __setattr__ hooks)
            repinned.append(f"{mod_name}.{const_name}")
    return repinned


def pin_hf_cache(*, force: bool = False) -> Path:
    """Point ``HF_HOME`` / ``HF_HUB_CACHE`` at the diffusion cache on /home.

    Sets, in ``os.environ``:

    * ``HF_HOME``           → ``<diffusion_hf_cache>``
    * ``HF_HUB_CACHE``      → ``<diffusion_hf_cache>/hub``
    * ``HF_ASSETS_CACHE``   → ``<diffusion_hf_cache>/assets``

    …and then re-pins the same paths in any **already-imported**
    ``huggingface_hub`` / ``diffusers`` / ``transformers`` module, because those
    freeze the value at *their* import time and would otherwise ignore the env
    entirely (see the module docstring and :func:`_repin_imported_constants`).

    Call this **before importing diffusers or huggingface_hub** in any process
    that loads a model — the re-pin makes a late call correct, but an early call
    keeps the whole thing simple. Returns the resolved cache root.

    Args:
        force: when True, overwrite any existing HF env values *and* constants.
            When False (default) an existing value that does *not* resolve onto
            /data is respected (a deliberate caller override), while an unset
            value or one that resolves onto the /data symlink is repointed at the
            /home cache.
    """
    root = diffusion_cache_root()
    hub = root / "hub"

    # Resolve the token BEFORE repointing HF_HOME — the old value is what tells us
    # where the login token lives.
    token_path = _discoverable_token_path(root)

    if force or _resolves_onto_data(os.environ.get("HF_HOME")):
        os.environ["HF_HOME"] = str(root)
    if force or _resolves_onto_data(os.environ.get("HF_HUB_CACHE")):
        os.environ["HF_HUB_CACHE"] = str(hub)
    if force or _resolves_onto_data(os.environ.get("HF_ASSETS_CACHE")):
        os.environ["HF_ASSETS_CACHE"] = str(root / "assets")

    # Keep gated-repo auth working across the HF_HOME move (see _DEFAULT_HF_HOME).
    # Never clobber an explicit caller choice, and never touch HF_TOKEN itself.
    if token_path is not None and not os.environ.get("HF_TOKEN"):
        os.environ.setdefault("HF_TOKEN_PATH", str(token_path))

    repinned = _repin_imported_constants(root, force=force)
    # The token path is exempt from the /data rule the other constants follow: the
    # login token legitimately lives at the box-default HF home (on /data), and
    # pointing at it is the whole reason HF_TOKEN_PATH is set. Sync it from the env
    # we just resolved rather than from the cache root.
    env_token_path = os.environ.get("HF_TOKEN_PATH")
    hub_constants = sys.modules.get("huggingface_hub.constants")
    if (
        env_token_path
        and hub_constants is not None
        and getattr(hub_constants, "HF_TOKEN_PATH", None) != env_token_path
    ):
        setattr(hub_constants, "HF_TOKEN_PATH", env_token_path)  # noqa: B010 - dynamic name
        repinned.append("huggingface_hub.constants.HF_TOKEN_PATH")

    _log.debug("pin_hf_cache: root=%s repinned=%s", root, repinned)
    return root


def _discoverable_token_path(root: Path) -> Path | None:
    """The token file to keep pointing at after ``HF_HOME`` moves, if any exists.

    Preference order: a token already inside the diffusion cache (nothing to fix)
    → the token under the caller's current ``HF_HOME`` → the box default
    ``~/.cache/huggingface/token``. Returns ``None`` when no token file exists,
    in which case gated repos simply stay unauthenticated (public ones are fine)
    and we leave the env alone rather than pointing at a non-existent path.

    Only the token's *location* is read here; the secret is never opened.
    """
    candidates = [root / "token"]
    current_home = os.environ.get("HF_HOME")
    if current_home:
        candidates.append(Path(os.path.expanduser(current_home)) / "token")
    candidates.append(_DEFAULT_HF_HOME / "token")
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:  # pragma: no cover - defensive: unreadable dir on the path
            continue
    return None
