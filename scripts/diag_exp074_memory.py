#!/usr/bin/env python3
"""Localize EXP-074's unexplained host-RAM retention (~27 GiB) — diagnostic, not an EXP.

EXP-074 OOMs at >50 GiB. Measurement so far accounts for only part of it:

  * two live activation caches = 17.1 GiB (96 pairs x 108 hooks x 0.84 MB, prompts
    measured at 173 chat-templated tokens) — real and by design;
  * ~27 GiB unexplained.

Three hypotheses were tested and DISPROVEN:
  * glibc arena retention  -> malloc_trim released 0.1 GiB of 24, 0.2 of 46;
  * handle doesn't free its model -> gpt2 load/close x3 returns to baseline exactly;
  * ``.to("cpu")`` retaining oversized storage -> storage/logical ratio is 1.00x.

The one UNTESTED path is ``load_ft_handle``: unlike the base path (which goes through
``install_activation_cache``, proven clean), it builds an HF ``AutoModelForCausalLM``
first and passes it into ``from_pretrained_no_processing(hf_model=...)``, then relies on
``del hf_model`` + gc. This probe walks that path with the REAL 4B model and reports RSS
at every step, repeated, so accumulation is localized rather than inferred.

Run detached + capped, on a FREE GPU (it loads a 4B model):

    systemd-run --user -p MemoryMax=40G -p MemorySwapMax=0 --unit diag074 --collect \\
      bash -c 'cd /data/lab/code && .venv-interp/bin/python scripts/diag_exp074_memory.py'

# LAB_GATES: exempt=persistence reason=diagnostic probe, not an ExpRun cell-loop; loads a 4B model so it registers a labjobs card
"""

from __future__ import annotations

import ctypes
import gc
import sys
from contextlib import suppress
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))


def rss_gb() -> float:
    """Resident set size in GiB — what cgroup memory accounting acts on."""
    try:
        with open("/proc/self/statm") as fh:
            return int(fh.read().split()[1]) * 4096 / 1024**3
    except (OSError, IndexError, ValueError):
        return -1.0


def trim() -> None:
    with suppress(OSError, AttributeError):
        ctypes.CDLL("libc.so.6").malloc_trim(0)


def mark(label: str) -> float:
    r = rss_gb()
    print(f"    {label:<44} RSS {r:6.2f} GiB", flush=True)
    return r


def main() -> int:
    import exp074_toolcall_ft_mech_diff as ex
    import torch  # pyright: ignore[reportMissingImports]

    from lab.platform.labjobs import Job

    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"device={device} torch={torch.__version__}", flush=True)

    # It loads the real 4B model four times onto the GPU — real VRAM work — so it
    # registers a labjobs card (ADR-077). Not an ExpRun sweep: it's a diagnostic.
    with Job.submit(
        title="EXP-074 memory-retention probe",
        kind="diagnostic",
        description=(
            "Localize EXP-074's ~27 GiB host-RAM retention by walking the FT vs "
            "base loader on the real 4B model, reporting RSS at every step."
        ),
        links={"exp": "EXP-074"},
    ) as job:
        cycle_bar = job.bar("load_free_cycles", total=4)
        base = mark("baseline (torch imported)")

        # --- Path A: the FT loader (HF model -> TL), the untested one ---------
        for i in range(2):
            print(f"\n[A] load_ft_handle iteration {i}", flush=True)
            with ex.load_ft_handle(device) as h:
                mark("  inside with-block (model live)")
                with (
                    torch.no_grad()
                ):  # else the forward retains a backward graph and OOMs the 12 GB card
                    h.forward("hello world", names_filter=["blocks.0.hook_resid_post"])
                mark("  after one forward")
            after_close = mark("  after __exit__")
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
            trim()
            rel = mark("  after gc+empty_cache+trim")
            print(f"  >>> retained vs baseline: {rel - base:+.2f} GiB", flush=True)
            cycle_bar.advance(message=f"A[{i}] retained {rel - base:+.2f} GiB")
            del after_close

        # --- Path B: base loader (proven clean at gpt2 scale, confirm at 4B) --
        for i in range(2):
            print(f"\n[B] load_base_handle iteration {i}", flush=True)
            with ex.load_base_handle(device) as h:
                mark("  inside with-block (model live)")
                with (
                    torch.no_grad()
                ):  # else the forward retains a backward graph and OOMs the 12 GB card
                    h.forward("hello world", names_filter=["blocks.0.hook_resid_post"])
                mark("  after one forward")
            mark("  after __exit__")
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
            trim()
            rel = mark("  after gc+empty_cache+trim")
            print(f"  >>> retained vs baseline: {rel - base:+.2f} GiB", flush=True)
            cycle_bar.advance(message=f"B[{i}] retained {rel - base:+.2f} GiB")

        final = rss_gb()
        print(
            f"\nVERDICT: baseline {base:.2f} -> final {final:.2f} GiB "
            f"(net retained {final - base:+.2f} GiB after 4 load/free cycles)",
            flush=True,
        )
        print(
            "If [A] accumulates and [B] does not, the FT loader's hf_model handoff is the "
            "leak. If NEITHER accumulates, the 27 GiB is live cache//peak-transient, not a "
            "leak, and the disk-spill fix is the whole answer.",
            flush=True,
        )
        job.log(f"net retained {final - base:+.2f} GiB after 4 cycles")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
