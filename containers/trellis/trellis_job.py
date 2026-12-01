"""Container entrypoint for one TRELLIS image-to-3D job.

Host contract is deliberately dead simple, mirroring media_worker's
process-per-job shape::

    podman run ... localhost/lab-trellis:pinned <image-in> <out-path> [--output glb|gaussian]

Reads one image, writes one .glb (textured mesh) or one .ply (Gaussian splat),
prints a one-line JSON receipt on stdout for the host adapter to parse. Runs
inside the image built by this directory's Containerfile; it is not importable
on the host (no ``trellis``, no torch 2.4) and is not part of the ``lab.*``
packages.

Env (baked into the image, not the caller's problem): SPCONV_ALGO=native,
ATTN_BACKEND=xformers, HF_HOME=/models, HF_HUB_OFFLINE=1.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

# TRELLIS reads these at MODULE IMPORT (trellis/modules/sparse/__init__.py and
# trellis/modules/attention/__init__.py both run a __from_env() at import time),
# so they must be set before the first `import trellis`. The image already sets
# them; this setdefault is the belt to that braces, for a bare `python
# trellis_job.py` inside an exec'd shell.
os.environ.setdefault("SPCONV_ALGO", "native")
os.environ.setdefault("ATTN_BACKEND", "xformers")


def main() -> int:
    parser = argparse.ArgumentParser(description="TRELLIS image-to-3D, one job.")
    parser.add_argument("image", help="input image path (inside the container)")
    parser.add_argument("out", help="output path: .glb mesh or .ply gaussian splat")
    parser.add_argument("--output", choices=("glb", "gaussian"), default="glb")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--model", default="microsoft/TRELLIS-image-large", help="HF repo id (resolved from cache)"
    )
    parser.add_argument(
        "--simplify", type=float, default=0.95, help="GLB triangle-decimation ratio"
    )
    parser.add_argument("--texture-size", type=int, default=1024, help="GLB texture resolution")
    args = parser.parse_args()

    from PIL import Image
    from trellis.pipelines import TrellisImageTo3DPipeline
    from trellis.utils import postprocessing_utils

    image = Image.open(args.image)

    # Decode ONLY the formats this job actually needs. TRELLIS's run() defaults to
    # formats=['mesh','gaussian','radiance_field'], but to_glb() consumes just
    # gaussian+mesh — the radiance field is computed, held in VRAM, and thrown away.
    # On a 12 GB card that waste is not academic: with the default formats this OOMs
    # at the FlexiCubes extraction ("tried to allocate 512 MiB, 280 MiB free", peak
    # 11.6/11.6 GiB). Measured on an RTX 3080 Ti.
    formats = ["mesh", "gaussian"] if args.output == "glb" else ["gaussian"]

    pipeline = TrellisImageTo3DPipeline.from_pretrained(args.model)

    # Drop decoders we will never call BEFORE .cuda(), so their weights are never
    # uploaded at all. decode_slat only touches a decoder when its format is
    # requested, so removing them is safe — and .cuda() blindly moves everything in
    # pipeline.models, which is what would otherwise put the unused RF decoder on the
    # GPU for the whole run.
    _decoder_for = {
        "mesh": "slat_decoder_mesh",
        "gaussian": "slat_decoder_gs",
        "radiance_field": "slat_decoder_rf",
    }
    for fmt, key in _decoder_for.items():
        if fmt not in formats and key in pipeline.models:
            del pipeline.models[key]

    pipeline.cuda()

    outputs = pipeline.run(image, seed=args.seed, formats=formats)

    if args.output == "gaussian":
        outputs["gaussian"][0].save_ply(args.out)
        fmt = "ply"
    else:
        glb = postprocessing_utils.to_glb(
            outputs["gaussian"][0],
            outputs["mesh"][0],
            simplify=args.simplify,
            texture_size=args.texture_size,
        )
        glb.export(args.out)
        fmt = "glb"

    # Report what we actually produced, not just that we finished. A GLB with 0
    # vertices is a failure that a "file exists / file is big" check waves through.
    #
    # These counts are the RAW FlexiCubes mesh, BEFORE to_glb's simplify + hole-fill
    # (e.g. ~458k raw verts -> ~6k in the exported GLB). Named so nobody mistakes them
    # for the GLB's own geometry — parse the GLB if you want that.
    receipt: dict[str, object] = {"path": args.out, "format": fmt, "seed": args.seed}
    try:
        mesh = outputs["mesh"][0]
        receipt["raw_mesh_vertices_pre_simplify"] = int(mesh.vertices.shape[0])
        receipt["raw_mesh_faces_pre_simplify"] = int(mesh.faces.shape[0])
    except Exception as exc:  # stats are diagnostic, never fatal to the job
        receipt["mesh_stats_error"] = repr(exc)
    receipt["bytes"] = os.path.getsize(args.out)
    print("TRELLIS_RECEIPT " + json.dumps(receipt))
    return 0


if __name__ == "__main__":
    sys.exit(main())
