---
doc_id: vision-toolbox-survey-2026-07-15-index
title: 'Vision/perception toolbox survey 2026-07-15 — parallel-agent research'
zone: lab
kind: guide
status: active
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
tags:
- lab
- research
- survey
- vision
- perception
---

# Vision / perception toolbox survey — 2026-07-15

11-agent sweep of the perception layer the diffusion domain was missing.
Trigger: `controlled_t2i.py` declares 13 ControlNet control types and the
codebase can produce NONE of them; the registry's 28 models were all
generative. Plan: `docs/plans/vision-toolbox-2026-07-15.md`.

- [Captioning, tagging, OCR](caption-tag-ocr.md)
- [ControlNet preprocessor stack — depth, normals, edges](depth-normal-edges.md)
- [Detection + open-vocab grounding (the honest counting instrument)](detection-bbox.md)
- [Integration + serving: 20+ small models on one shared 12GB card](integration-serving.md)
- [Matting + background removal](matting-bgremoval.md)
- [Pose, face, keypoints](pose-face-keypoints.md)
- [Relight, colorize, inpaint helpers, image-ops](relight-colorize-inpaint-aux.md)
- [Restoration, super-resolution, denoise, face-restore](restoration-upscale.md)
- [Segmentation (SAM 2.1, BiRefNet, ControlNet-seg palettes)](segmentation.md)
- [Video perception — interpolation, flow, tracking](video-flow-tracking.md)
