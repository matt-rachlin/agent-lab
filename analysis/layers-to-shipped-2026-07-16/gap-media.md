# Media Toolchain — gap to SHIPPED

Audit snapshot: 2026-07-16, against the live shared worktree. The governing definition is the seven-part universal bar in `docs/plans/plan-layers-to-shipped-2026-07-16.md:53-77`; the Media specialization is `docs/plans/plan-layers-to-shipped-2026-07-16.md:297-311`. The inventory was used only as a starting point; its durable conclusion that the layer is PARTIAL remains right, but its handoff counts are stale (`analysis/platform-charter-2026-07-16/inventory-b-knowledge-media.md:68-81`).

## 1. Current contract

### Committed generation domain

`lab-diffusion` exposes one validated `GenerationRequest`/`GenerationResult` contract for image, video, audio, mesh, and diffusion-text jobs, including controls, LoRAs, backend/model selection, intent, consent, artifact identities, per-seed attribution, GPU-lease time, and cost (`packages/lab-diffusion/src/lab/diffusion/request.py:1-12`, `packages/lab-diffusion/src/lab/diffusion/request.py:23-42`, `packages/lab-diffusion/src/lab/diffusion/request.py:86-113`, `packages/lab-diffusion/src/lab/diffusion/request.py:154-185`). Execution backends share the asynchronous `submit`/`poll`/`fetch` protocol (`packages/lab-diffusion/src/lab/diffusion/backends/base.py:1-14`, `packages/lab-diffusion/src/lab/diffusion/backends/base.py:41-65`). The committed domain contains real image/video/audio/mesh/dLLM/LoRA lanes; this is durable at commit `84616fa6`, not merely worktree intent (`analysis/platform-charter-2026-07-16/inventory-b-knowledge-media.md:68-69`, commit `84616fa6`). The package-level recipes export currently advertises only controlled T2I, cutout, T2I, and upscale, despite the broader module set (`packages/lab-diffusion/src/lab/diffusion/pipelines/__init__.py:1-16`).

ADR-074 defines the registry as the single structural format, provenance, licensing, and intent gate for every load (`docs/adr/ADR-074-diffusion-model-registry-licensing.md:62-86`). The live worktree has moved the policy implementation into `lab.platform.model_registry`, where `ModelEntry` carries the required license fields and load checks, and has left `lab.diffusion.registry` as a compatibility wrapper (`packages/lab-platform/src/lab/platform/model_registry.py:1-31`, `packages/lab-platform/src/lab/platform/model_registry.py:97-158`, `packages/lab-platform/src/lab/platform/model_registry.py:191-229`, `packages/lab-diffusion/src/lab/diffusion/registry.py:1-37`). Neither file is yet a complete committed cross-package extraction: the shared implementation is untracked at this snapshot, while the shim and dependency metadata are worktree modifications; the durable handoff likewise says nothing in `lab-vision` was committed (`docs/log/2026-07-15.md:264-279`).

### `media_generator` body and container boundary

The body publicly claims a seven-operation image loop—generate, edit, critique, score, upscale, cutout, refine—runs it through `run_agent`, and returns all produced artifact SHAs (`packages/lab-bodies/src/lab/bodies/media_generator/body.py:1-17`, `packages/lab-bodies/src/lab/bodies/media_generator/body.py:46-53`, `packages/lab-bodies/src/lab/bodies/media_generator/body.py:89-120`, `packages/lab-bodies/src/lab/bodies/media_generator/body.py:128-154`). Its tool factory actually registers those seven operations with typed side effects/capabilities (`packages/lab-bodies/src/lab/bodies/media_generator/tools.py:87-96`, `packages/lab-bodies/src/lab/bodies/media_generator/tools.py:583-647`). Video, audio, mesh, dLLM, and LoRA are domain APIs, not body tools; the charter records the body as image-only (`docs/charter.md:158-169`).

There are two body backends. The host subprocess worker dispatches generate/edit/upscale/cutout/score to real domain APIs and leaves critique/refine in the caller (`packages/lab-diffusion/src/lab/diffusion/media_worker.py:1-32`, `packages/lab-diffusion/src/lab/diffusion/media_worker.py:54-69`, `packages/lab-diffusion/src/lab/diffusion/media_worker.py:113-171`). The required ADR-039 container path instead mounts only the host diffusion UDS and deliberately gives the body no GPU (`conf/agents/diffusion-tools.yaml:1-16`, `conf/agents/diffusion-tools.yaml:80-114`; ADR-039). On that path, generate/critique/refine work, while edit/upscale/cutout/score explicitly raise `HostRouteUnavailable` (`packages/lab-bodies/src/lab/bodies/media_generator/tools.py:16-24`, `packages/lab-bodies/src/lab/bodies/media_generator/tools.py:260-267`, `packages/lab-bodies/src/lab/bodies/media_generator/tools.py:285-325`). The host service confirms the mismatch: its HTTP/UDS handler supports `GET /health|poll|fetch|artifact` and only `POST /submit` (`packages/lab-diffusion/src/lab/diffusion/service.py:304-347`). Current unit tests use a fake backend and invoke only generate/critique/refine, and the service tests use a fake runner (`tests/unit/bodies/test_media_generator_body.py:1-7`, `tests/unit/bodies/test_media_generator_body.py:34-77`, `tests/unit/bodies/test_media_generator_body.py:100-114`, `packages/lab-diffusion/tests/test_diffusion_service.py:1-18`, `packages/lab-diffusion/tests/test_diffusion_service.py:32-56`). The current container E2E direct mode also exercises only generate plus critique (`scripts/media_generator_e2e.py:1-24`, `scripts/media_generator_e2e.py:50-73`).

### Safety and provenance

ADR-075 requires hard prompt- and output-stage refusal for CSAM and non-consensual sexual deepfakes, a real-person consent gate, log-only violence, and no generic adult-content filter (`docs/adr/ADR-075-diffusion-content-safety-provenance.md:53-73`). Prompt-side heuristics exist, but the output classifier is deliberately absent by default and both “no classifier” and classifier abstention become ALLOW (`packages/lab-diffusion/src/lab/diffusion/safety.py:1-27`, `packages/lab-diffusion/src/lab/diffusion/safety.py:348-382`). Tests lock that no-op/abstain-as-allow behavior in (`packages/lab-diffusion/tests/test_safety.py:156-180`). Image persistence does invoke safety before storing, then invokes provenance (`packages/lab-diffusion/src/lab/diffusion/pipelines/_common.py:1-7`, `packages/lab-diffusion/src/lab/diffusion/pipelines/_common.py:32-78`). Video, audio, and mesh paths currently pass metadata dictionaries, not the produced content, into `check_output` (`packages/lab-diffusion/src/lab/diffusion/pipelines/t2v.py:298-304`, `packages/lab-diffusion/src/lab/diffusion/pipelines/foley.py:238-244`, `packages/lab-diffusion/src/lab/diffusion/pipelines/song.py:405-410`, `packages/lab-diffusion/src/lab/diffusion/pipelines/sfx.py:380-386`, `packages/lab-diffusion/src/lab/diffusion/pipelines/tts.py:448-454`, `packages/lab-diffusion/src/lab/diffusion/pipelines/mesh.py:509-515`).

ADR-075 says every persisted asset is C2PA-signed and invisibly watermarked and says the gate must assert both (`docs/adr/ADR-075-diffusion-content-safety-provenance.md:75-87`). The implementation instead documents best effort: it falls back to a signed sidecar and skips the watermark when dependencies or processing fail (`packages/lab-diffusion/src/lab/diffusion/provenance.py:1-25`, `packages/lab-diffusion/src/lab/diffusion/provenance.py:440-486`, `packages/lab-diffusion/src/lab/diffusion/provenance.py:492-543`). `persist_image` discards the returned `ProvenanceResult`, so the degradation is not surfaced in its public result (`packages/lab-diffusion/src/lab/diffusion/pipelines/_common.py:43-78`). Tests intentionally force embedding/watermark dependencies absent and accept sidecar plus `watermarked=False` (`packages/lab-diffusion/tests/test_provenance.py:1-7`, `packages/lab-diffusion/tests/test_provenance.py:70-104`). Therefore the true current contract is “all image assets traverse the hooks; output classification may no-op; provenance may be sidecar-only and unwatermarked,” not the unconditional ADR/body claim (`packages/lab-bodies/src/lab/bodies/media_generator/body.py:14-17`).

### Live, uncommitted perception package

The worktree `lab-vision` surface is substantial: a stdlib AF_UNIX `VisionClient` exposes health, segmentation, open/closed detection, measurement, and depth (`packages/lab-vision/src/lab/vision/client.py:1-16`, `packages/lab-vision/src/lab/vision/client.py:46-95`, `packages/lab-vision/src/lab/vision/client.py:97-183`); route plugins add background removal, neural upscale, caption/OCR/tag, and video track/scenes/flow (`packages/lab-vision/src/lab/vision/routes/enhancement_routes.py:1-14`, `packages/lab-vision/src/lab/vision/routes/enhancement_routes.py:58-113`, `packages/lab-vision/src/lab/vision/routes/understanding_routes.py:1-13`, `packages/lab-vision/src/lab/vision/routes/understanding_routes.py:51-107`, `packages/lab-vision/src/lab/vision/routes/video_routes.py:1-14`, `packages/lab-vision/src/lab/vision/routes/video_routes.py:72-110`). Its service preloads models on CPU, serializes calls, leases and moves one model to CUDA, forks CUDA work so the parent returns to zero VRAM, and exposes health/route metrics (`packages/lab-vision/src/lab/vision/service.py:35-45`, `packages/lab-vision/src/lab/vision/service.py:66-92`, `packages/lab-vision/src/lab/vision/service.py:139-202`, `packages/lab-vision/src/lab/vision/service.py:234-312`, `packages/lab-vision/src/lab/vision/service.py:409-431`; ADR-076).

This is not a shipped public package. At the audit snapshot `git ls-files packages/lab-vision` returns zero, consistent with the handoff’s “NOTHING ... is committed” (`docs/log/2026-07-15.md:264-279`). Workspace discovery already uses `packages/lab-*`, and source registration was added, but the root dependency list still omits `lab-vision` (`pyproject.toml:10-28`, `pyproject.toml:161-195`). The proposed import layer puts `lab.vision` below `lab.diffusion` (`.importlinter:19-36`), yet loaders import upward from `lab.diffusion.hf_env` instead of depending only on core/platform (`packages/lab-vision/src/lab/vision/loaders/sam2.py:113-123`, `packages/lab-vision/src/lab/vision/loaders/gdino.py:114-123`); this contradicts the approved package design (`docs/plans/vision-toolbox-2026-07-15.md:285-302`, `docs/plans/vision-toolbox-2026-07-15.md:708-714`).

The inventory’s old “250 mypy errors and six tests failing” numbers are stale, but the package is still not gate-clean (`analysis/platform-charter-2026-07-16/inventory-b-knowledge-media.md:79`). A read-only snapshot audit with `uv run --no-sync mypy packages/lab-vision/src packages/lab-vision/tests` found 21 errors in 10 files, including missing `scenedetect` typing/import handling, an incompatible loader alias, and untyped verification helpers (`packages/lab-vision/src/lab/vision/video/scenedetect.py:38-54`, `packages/lab-vision/src/lab/vision/upscale.py:168-186`, `packages/lab-vision/tests/test_sidecar.py:83-102`, `packages/lab-vision/src/lab/vision/_bench_load_cost.py:88-103`). The configured blanket `ignore_errors=True` for all vision loaders is also broader than the handoff’s required per-vendored-module exception (`mypy.ini:129-135`, `docs/log/2026-07-15.md:273-276`). A read-only default pytest run was green at 45 passed/9 deselected, but root pytest excludes integration tests and exactly nine vision tests carry that marker (`pyproject.toml:209-224`, `packages/lab-vision/tests/test_scenedetect.py:31-52`, `packages/lab-vision/tests/test_understanding.py:53-80`, `packages/lab-vision/tests/test_enhancement.py:48-98`, `packages/lab-vision/tests/test_video_track.py:177-181`). Much of the sidecar unit path uses fake adapters, a fake lease, and fake CUDA (`packages/lab-vision/tests/test_sidecar.py:76-102`).

The vision model YAMLs do not yet implement the shared `ModelEntry` contract: for example, SAM2 contains only architecture/checkpoint/revision/format and lacks the required license, intent, provenance, path, and VRAM fields (`packages/lab-vision/src/lab/vision/models/sam2_1_hiera_tiny.yaml:1-6`, compare `packages/lab-platform/src/lab/platform/model_registry.py:97-158`). Loaders use hard-coded IDs/revisions and call `from_pretrained` directly, never the shared gate (`packages/lab-vision/src/lab/vision/loaders/sam2.py:13-17`, `packages/lab-vision/src/lab/vision/loaders/sam2.py:113-139`, `packages/lab-vision/src/lab/vision/loaders/gdino.py:114-137`). There are also duplicate control implementations and duplicate Florence/GDINO/Swin2SR YAML identities that must be resolved before a durable contract exists (`packages/lab-vision/src/lab/vision/control.py:1-20`, `packages/lab-vision/src/lab/vision/control/__init__.py:1-18`, `packages/lab-vision/src/lab/vision/models/florence2_large_ft.yaml:1-6`, `packages/lab-vision/src/lab/vision/models/florence_2_large_ft.yaml:1-6`, `packages/lab-vision/src/lab/vision/models/gdino_tiny.yaml:1-6`, `packages/lab-vision/src/lab/vision/models/grounding_dino_tiny.yaml:1-6`, `packages/lab-vision/src/lab/vision/models/swin2sr_classical_x4_64.yaml:1-6`, `packages/lab-vision/src/lab/vision/models/swin2sr_x4_64.yaml:1-6`).

### Evaluation evidence

EXP-080, EXP-081, and EXP-082 all remain `status: planned`; their intended full matrices are respectively 3,200 generations, up to 2,304 generations, and 3,200 images (`docs/exp/EXP-080-local-t2i-baseline.md:1-13`, `docs/exp/EXP-080-local-t2i-baseline.md:147-168`, `docs/exp/EXP-081-vlm-critique-refine-loop.md:1-13`, `docs/exp/EXP-081-vlm-critique-refine-loop.md:163-184`, `docs/exp/EXP-082-diffusion-metric-reliability.md:1-13`, `docs/exp/EXP-082-diffusion-metric-reliability.md:129-156`). Current worktree outputs are smoke-scale: EXP-080 has 16 cells and one four-cell model arm failed completely; EXP-081 has eight cells and its refine arm failed all four; EXP-082 has eight scored cells and skipped CMMD (`analysis/exp-080/smoke-final-1710/result.json:2-20`, `analysis/exp-080/smoke-final-1710/result.json:168-178`, `analysis/exp-081/result.json:8-37`, `analysis/exp-082/smoke-1452/result.json:1-5`, `analysis/exp-082/smoke-1452/result.json:119-125`). No committed finding closes any of EXP-080/081/082; their analysis directories are untracked at this snapshot, and EXP-082 itself requires a frozen-trace analysis reaching `validity_passed` (`docs/exp/EXP-082-diffusion-metric-reliability.md:252-263`).

## 2. The SHIPPED bar for this layer

This layer is SHIPPED only when all of the following hold, in addition to the universal contract/enforcement/real-path/coverage/certification/documentation bar (`docs/plans/plan-layers-to-shipped-2026-07-16.md:53-77`):

1. `lab-vision` is committed, workspace-registered, and green under strict mypy and tests; worktree-only code cannot count (`docs/plans/plan-layers-to-shipped-2026-07-16.md:297-300`).
2. Every operation `media_generator` declares works through its required container boundary—specifically edit/upscale/cutout/score receive host routes—or an operation is removed from the public contract with a recorded reason (`docs/plans/plan-layers-to-shipped-2026-07-16.md:299-301`).
3. Output safety uses a real classifier rather than the default no-op, and provenance degradation is either closed or the claim is narrowed to exactly what is enforced (`docs/plans/plan-layers-to-shipped-2026-07-16.md:301-303`).
4. At least one of EXP-080/081/082 is promoted beyond smoke to a finding-grade, trust-recorded result (`docs/plans/plan-layers-to-shipped-2026-07-16.md:303-304`).
5. The shared `model_registry` extraction is committed and both diffusion and vision load through the same ADR-074 gate (`docs/plans/plan-layers-to-shipped-2026-07-16.md:304-305`; ADR-074).
6. The contract and deliberate exclusions are documented and the final real-path CERTIFY run is linked from the disposition/maturity map (`docs/plans/plan-layers-to-shipped-2026-07-16.md:70-74`, `docs/plans/plan-layers-to-shipped-2026-07-16.md:177-182`).

Scope decision: a general media-agent authoring/certification template is **not** part of this layer. It is `→bundle-campaign`: the governing plan excludes the Bundle itself and directs this report to recommend that deferral, while the charter calls the template PLANNED (`docs/plans/plan-layers-to-shipped-2026-07-16.md:100-105`, `docs/plans/plan-layers-to-shipped-2026-07-16.md:305-307`, `docs/charter.md:165-169`). This layer ships the concrete `media_generator` contract and media substrate; general scaffold/spec authoring follows after the Bundle campaign opens.

## 3. Gap list

`blocks` below means “this gap must be completed before the named downstream gap/layer,” matching the governing schema (`docs/plans/plan-layers-to-shipped-2026-07-16.md:142-153`).

### MEDIA-01

`{id: MEDIA-01, title: Commit one shared ADR-074 model registry and make it the only load gate, class: enforcement, evidence: The platform implementation and diffusion shim exist only in the live worktree; vision YAMLs do not satisfy ModelEntry and SAM2/GDINO loaders hard-code and load directly. ADR-074 requires one structural gate for every load (packages/lab-platform/src/lab/platform/model_registry.py:1-31, packages/lab-platform/src/lab/platform/model_registry.py:97-158, packages/lab-diffusion/src/lab/diffusion/registry.py:1-37, packages/lab-vision/src/lab/vision/models/sam2_1_hiera_tiny.yaml:1-6, packages/lab-vision/src/lab/vision/loaders/sam2.py:113-139, docs/adr/ADR-074-diffusion-model-registry-licensing.md:62-86), size: M — 3-4 code-loop rounds, risk: A weaker vision gate can load unlicensed, unpinned, unsafe-format, or wrong-intent weights; changing registry defaults can also break every committed diffusion model lookup, blocks: [MEDIA-02, MEDIA-03, MEDIA-04, MEDIA-08], executor: claude}`

Completion means the shared schema/load-policy module and dependency are committed; diffusion compatibility tests still load its 24 package-local entries; every vision model is a full `ModelEntry`; every vision loader receives `Registry.load(...)` output instead of constructing from hard-coded constants; commercial/internal and pickle/community/revision refusal tests cover both domains (`packages/lab-platform/src/lab/platform/model_registry.py:323-363`, `packages/lab-platform/src/lab/platform/model_registry.py:385-400`, `docs/adr/ADR-074-diffusion-model-registry-licensing.md:122-126`).

### MEDIA-02

`{id: MEDIA-02, title: Land lab-vision as a clean package with a real package boundary, class: contract-completion, evidence: No lab-vision file is tracked; root dependencies omit it; mypy has 21 current errors; a blanket loader ignore defeats strictness; loaders import upward from diffusion despite the approved vision→{core,platform} boundary; duplicate control modules and registry identities remain (docs/log/2026-07-15.md:264-279, pyproject.toml:10-28, mypy.ini:129-135, packages/lab-vision/src/lab/vision/loaders/sam2.py:113-123, docs/plans/vision-toolbox-2026-07-15.md:285-302, packages/lab-vision/src/lab/vision/control.py:1-20, packages/lab-vision/src/lab/vision/control/__init__.py:1-18), size: L — 6-9 code-loop rounds, risk: Landing as-is creates an undeclared upward dependency, hides authored-code type errors, permits duplicate model identities, and can leave a package that works only when diffusion happens to be installed, blocks: [MEDIA-03, MEDIA-04, MEDIA-08], executor: claude}`

Completion means one canonical control implementation; one registry identity per model; no `lab.vision -> lab.diffusion` imports; root/workspace/lock/import-linter/pyright/mypy registration is internally consistent; narrow ignores apply only to genuinely vendored implementation modules; `uv run --no-sync mypy packages/lab-vision/src packages/lab-vision/tests`, package tests, import-linter, pyright, and the full `just check` all pass (`CLAUDE.md:164-179`). Optional Phase-4 video features may be explicitly removed/deferred rather than weakening the whole gate; the vision plan already marks video conditional (`docs/plans/vision-toolbox-2026-07-15.md:569-585`).

### MEDIA-03

`{id: MEDIA-03, title: Certify lab-vision on real models, controls, sidecar lifecycle, and neural postprocessing, class: certification, evidence: Default pytest excludes nine integration tests, sidecar unit tests inject fakes, and the current ControlNet verifier compares the independently produced control map to the pipeline input controls—not the generated image—despite the design requiring generated-output adherence (pyproject.toml:209-224, packages/lab-vision/tests/test_sidecar.py:76-102, packages/lab-vision/scripts/verify_control_e2e.py:135-195, docs/plans/vision-toolbox-2026-07-15.md:520-535). Real proof drivers exist for count/zero-VRAM and cutout/upscale, but neither their output nor a durable certification is committed (packages/lab-vision/scripts/verify_sidecar_zero_vram.py:72-107, packages/lab-vision/src/lab/vision/_verify_cutout_upscale.py:36-92), size: L — 4-7 code-loop rounds plus GPU queue, risk: A plausible image can hide ignored controls; a sidecar can leak VRAM/deadlock after mocked tests pass; a resize or binary matte can masquerade as neural processing, blocks: [MEDIA-08], executor: claude}`

Completion means: (1) each promised control runs `source → preprocess → controlled generation` and measures adherence on the **generated** output, with convention-specific thresholds; (2) a real sidecar call proves pinned registry entry, detector count, shared lease, memory cap, and externally observed zero idle VRAM before/after; (3) real BiRefNet and Real-ESRGAN/Swin2SR proofs reject no-op/Lanczos outputs; and (4) integration outputs, model/revision IDs, artifact hashes, GPU snapshots, and exact commands are recorded in the Media certification artifact (`docs/plans/vision-toolbox-2026-07-15.md:508-567`, ADR-076).

### MEDIA-04

`{id: MEDIA-04, title: Complete all seven media_generator operations through the container UDS, class: contract-completion, evidence: The public tool surface declares seven operations but UdsServiceBackend raises for edit/upscale/cutout/score; the host only accepts POST /submit; fake/unit and current E2E coverage omit those four operations (packages/lab-bodies/src/lab/bodies/media_generator/tools.py:583-647, packages/lab-bodies/src/lab/bodies/media_generator/tools.py:285-325, packages/lab-diffusion/src/lab/diffusion/service.py:304-347, tests/unit/bodies/test_media_generator_body.py:100-114, scripts/media_generator_e2e.py:50-73), size: M — 4-5 code-loop rounds, risk: The agent can plan a documented edit/finish loop that deterministically fails only after dispatch; careless route work can widen the owner-only artifact or GPU/container boundary, blocks: [MEDIA-08], executor: claude}`

Implement the four routes rather than removing them: the host worker already has the corresponding operation contract, and the body prompt relies on iterative edit/finish behavior (`packages/lab-diffusion/src/lab/diffusion/media_worker.py:18-29`, `packages/lab-bodies/src/lab/bodies/media_generator/body.py:46-53`). Reuse the existing diffusion socket, keep pixels crossing by content address/bytes rather than mounting the store, validate every request and path, preserve no-GPU-in-container, and choose exactly one cutout/upscale wrapper while deleting the three competing live-worktree locations (`conf/agents/diffusion-tools.yaml:80-114`, `packages/lab-bodies/src/lab/bodies/media_generator/tools.py:327-334`). The proving test is one real container session that invokes all seven tools, verifies four write operations produce addressed artifacts and two read operations return scores/critique, and shows the container has no CUDA device (ADR-039; ADR-076).

### MEDIA-05

`{id: MEDIA-05, title: Replace output-safety no-op with an enforced modality-aware classifier contract, class: enforcement, evidence: No classifier and classifier abstention both allow; tests require that behavior; non-image pipelines classify only metadata, while ADR-075 requires hard output-stage refusal for two illegal categories (packages/lab-diffusion/src/lab/diffusion/safety.py:348-382, packages/lab-diffusion/tests/test_safety.py:156-180, packages/lab-diffusion/src/lab/diffusion/pipelines/t2v.py:298-304, packages/lab-diffusion/src/lab/diffusion/pipelines/foley.py:238-244, packages/lab-diffusion/src/lab/diffusion/pipelines/mesh.py:509-515, docs/adr/ADR-075-diffusion-content-safety-provenance.md:53-73), size: L — 5-8 code-loop rounds, risk: Illegal output can be persisted under a false safety-scanned claim; a generic NSFW model would violate the explicit adult-content policy and create false blocking/audit noise, blocks: [MEDIA-07, MEDIA-08], executor: claude}`

The implementation contract must be decided before coding: image output receives a real, pinned, registry-gated classifier/evaluator calibrated for the two ADR categories; “not loaded,” timeout, and abstention cannot silently mean ALLOW; the verdict records classifier identity/version/threshold and audits refusals. For video/audio/mesh, either classify the actual asset with an appropriate real classifier or explicitly narrow the public guarantee by modality and mark unsupported output screening as a named, logged degradation; passing metadata to an image hook does not count. Adult content remains allowed and violence remains log-only exactly as ADR-075 says (`docs/adr/ADR-075-diffusion-content-safety-provenance.md:39-51`, `docs/adr/ADR-075-diffusion-content-safety-provenance.md:53-73`). This is policy/security work and requires Claude review at merge (`docs/plans/plan-layers-to-shipped-2026-07-16.md:165-175`).

### MEDIA-06

`{id: MEDIA-06, title: Make provenance degradation an enforced public state and narrow the claim, class: correctness, evidence: ADR-075 promises every asset embedded-signed and watermarked, but sign_asset falls back to a sidecar and skipped watermark, persist_image ignores ProvenanceResult, and tests accept the degraded state (docs/adr/ADR-075-diffusion-content-safety-provenance.md:75-87, packages/lab-diffusion/src/lab/diffusion/provenance.py:492-543, packages/lab-diffusion/src/lab/diffusion/pipelines/_common.py:43-78, packages/lab-diffusion/tests/test_provenance.py:70-104), size: M — 3-4 code-loop rounds, risk: Callers and reviewers can treat a local sidecar as portable C2PA or assume a missing watermark exists; tightening blindly can also make every current internal generation fail when optional tools are absent, blocks: [MEDIA-07, MEDIA-08], executor: claude}`

Adopt the narrow honest contract permitted by the plan: for internal single-operator assets, a signed sidecar is accepted but is returned/recorded as `embedded=false`, and watermark absence is returned/recorded as degradation; no caller may claim portable C2PA/watermark from that state. Any future export/audience path must require embedded C2PA plus watermark and fail closed; it is not silently inferred from `intent=commercial` (`docs/adr/ADR-075-diffusion-content-safety-provenance.md:108-128`). Persistence must capture the `ProvenanceResult`, expose it in the artifact/result envelope or durable action record, and regression-test embedded, sidecar, watermark-skip, signing-failure, and strict/export refusal paths. Update ADR/body wording in MEDIA-08 only after the mechanics exist.

### MEDIA-07

`{id: MEDIA-07, title: Produce one finding-grade diffusion evaluation, class: certification, evidence: All three EXPs remain planned and current outputs are 8-16-cell smokes with failed arms or skipped CMMD. EXP-082 is explicitly first/cheapest and requires 3,200 cells plus a frozen-trace validity_passed analysis, but its driver catches every CMMD exception and writes status=skipped even though the preregistration says unavailable reference/CMMD must halt (docs/exp/EXP-082-diffusion-metric-reliability.md:62-68, docs/exp/EXP-082-diffusion-metric-reliability.md:129-167, docs/exp/EXP-082-diffusion-metric-reliability.md:232-257, scripts/exp082_metric_reliability.py:777-840, scripts/exp082_metric_reliability.py:814-830, analysis/exp-082/smoke-1452/result.json:1-5), size: L — 4-6 code-loop rounds plus a long GPU batch, risk: Smoke noise becomes a platform claim; a skipped load-bearing metric can mint an apparently complete result; failed persistence or contention can waste many card-hours, blocks: [MEDIA-08, Bundle campaign], executor: claude}`

Choose EXP-082 because its result determines the sample-size/CI discipline for later diffusion findings (`docs/exp/EXP-082-diffusion-metric-reliability.md:70-82`, `docs/exp/EXP-082-diffusion-metric-reliability.md:220-230`). First make CMMD/reference preflight fail closed per the preregistration, verify `ExpRun`/per-cell trace and resumption, and run a no-GPU dry matrix assertion. Then dispatch exactly 2×100×16, require 3,200 terminal cells and no load-bearing skip, re-run analysis from the frozen trace, record MLflow/run IDs and `validity_passed`, and file a finding whether H1/H2 pass or fail (`CLAUDE.md:109-117`, `docs/exp/EXP-082-diffusion-metric-reliability.md:252-263`). This batch starts only after Wave-1 Trust Spine is SHIPPED, because the governing wave order makes Trust the certification substrate (`docs/plans/plan-layers-to-shipped-2026-07-16.md:338-352`).

### MEDIA-08

`{id: MEDIA-08, title: Document and certify the exact Media contract, class: certification, evidence: The charter still labels Media PARTIAL; neither lab-diffusion nor the untracked lab-vision package has a package README declaring its shipped boundary, and current ADR/body wording overclaims safety/provenance (docs/charter.md:158-169, docs/plans/plan-layers-to-shipped-2026-07-16.md:70-74, packages/lab-bodies/src/lab/bodies/media_generator/body.py:14-17, docs/adr/ADR-075-diffusion-content-safety-provenance.md:75-87), size: M — 2-3 code-loop rounds, risk: The maturity map can flip green while future callers inherit false route, classifier, provenance, or scope assumptions, blocks: [Bundle campaign], executor: claude}`

After MEDIA-01..07, add package READMEs, amend ADR-074/075/076 and body/tool descriptions to match the enforced contract, record conditional/deferred vision features and the `→bundle-campaign` template decision, run the complete real-path/bypass suite, and write one certification artifact containing commands, outputs, commit IDs, model revisions, artifact hashes, trust/finding link, and every gap disposition. Only then change Media from PARTIAL to SHIPPED and link the evidence (`docs/plans/plan-layers-to-shipped-2026-07-16.md:177-191`, `docs/charter.md:96-111`).

## 4. Pending-credit reconciliation

No Wave-0 branch closes a Media gap.

- `c3-batch-F` is commit `05b80ddf`, touching only authz persistence/migration/tests; it closes no MEDIA-* item (commit `05b80ddf`).
- `c3-batch-D` is commit `a2ac2678`, touching the EXP-051 mathlib retrieval scaffold/config/tests; it closes no MEDIA-* item (commit `a2ac2678`).
- `c3-batch-G` is commit `4efa27a8`, touching tau2/MemoryBench loaders/tests; it closes no MEDIA-* item. It contributes to the upstream Trust campaign, which MEDIA-07 must wait for, but it is not pending Media credit (commit `4efa27a8`; `docs/plans/plan-layers-to-shipped-2026-07-16.md:341-352`).
- `c3-batch-B` is commit `68d52ef6`, consolidating `gpu_lease` into `lab.core` and changing `gpu_probe` tests. Vision already imports the consolidated primitive in its lifecycle, so B is an upstream prerequisite/compatibility input, not closure of MEDIA-01..08 (commit `68d52ef6`; `packages/lab-vision/src/lab/vision/tasks.py:228-326`). Merge/rebase B before the vision sub-campaign and re-run its real zero-VRAM/lease proof (`docs/plans/plan-layers-to-shipped-2026-07-16.md:341-352`).

The live vision/model-registry work is not on any of F/D/G/B; it remains untracked/modified work owned by another session (`docs/log/2026-07-15.md:264-279`, `docs/plans/plan-layers-to-shipped-2026-07-16.md:307-311`). Do not recreate or overwrite it: the orchestrator must first coordinate with that owner and ingest/review its commit.

## 5. Is it secretly bigger?

Yes: `lab-vision` is its own sub-campaign, not one normal batch. It combines a new package and dependency boundary, roughly fifty source/test modules, a shared security/licensing registry migration, conditional video scope, heavy model/runtime dependencies, seven ControlNet conventions that can be silently wrong, a persistent memory-capped sidecar, and multiple real-GPU certification drivers (`docs/plans/vision-toolbox-2026-07-15.md:285-302`, `docs/plans/vision-toolbox-2026-07-15.md:502-585`, `docs/plans/vision-toolbox-2026-07-15.md:644-704`). MEDIA-05 also looks like “wire one callback” but is L: ADR-075 forbids the readily available generic NSFW behavior and asks for two narrow illegal-content judgments, while the platform emits image/video/audio/mesh assets (`docs/adr/ADR-075-diffusion-content-safety-provenance.md:31-57`, `packages/lab-diffusion/src/lab/diffusion/request.py:23-30`). MEDIA-07 is longer than the preregistration’s optimistic 3–5 card-hours: EXP-082 calls for 3,200 images, while the latest EXP-080 smoke reports about 50.2 generation-seconds/image for one working arm—about 44.6 generation-hours if that rate transferred, before scoring; that is an inference, not a measured EXP-082 duration (`docs/exp/EXP-082-diffusion-metric-reliability.md:240-247`, `analysis/exp-080/smoke-final-1710/result.json:168-178`). The general media-agent authoring/certification template is `→bundle-campaign`, not a hidden Media requirement (`docs/plans/plan-layers-to-shipped-2026-07-16.md:100-105`, `docs/plans/plan-layers-to-shipped-2026-07-16.md:305-307`). The final charter/disposition edit belongs to Wave-4 campaign certification and will collide with every layer’s likely `docs/charter.md`/`CHANGELOG.md` changes; Media supplies its evidence, while the orchestrator performs the single global flip (`docs/plans/plan-layers-to-shipped-2026-07-16.md:350-357`).

## 6. The build plan

Order is MV-0 → MV-1 → MV-2/MV-3/MV-4 → MV-5 → MV-6. MV-2, MV-3, and MV-4 use disjoint files and may proceed in parallel only after MV-1 lands; MV-5 waits for MEDIA-05/06 and the Trust Spine; MV-6 is serial final certification. Every batch has one owner and an immutable file scope as required by the campaign (`docs/plans/plan-layers-to-shipped-2026-07-16.md:158-175`).

### Batch MV-0 — shared registry extraction (MEDIA-01)

**Frozen file scope (exact):**

- `packages/lab-platform/src/lab/platform/model_registry.py`
- `packages/lab-platform/pyproject.toml`
- `packages/lab-platform/tests/test_model_registry.py` (new)
- `packages/lab-diffusion/src/lab/diffusion/registry.py`
- `packages/lab-diffusion/tests/test_diffusion_registry.py`

**Executor:** `claude` (cross-package policy/security/DAG migration). **Proof:** platform tests cover required fields, safe-container refusal, suffix/RCE refusal, community scan/review, immutable revisions, intent, derivative inheritance, and `/data` refusal; diffusion compatibility tests load all existing entries and preserve public imports; `mypy`, pyright, import-linter, and targeted pytest pass (`docs/adr/ADR-074-diffusion-model-registry-licensing.md:64-86`, `docs/adr/ADR-074-diffusion-model-registry-licensing.md:122-126`). **Advances:** specialized criterion (e), universal enforcement/contract. **Collision:** these files are part of the live vision owner’s current worktree, especially the untracked platform module and modified diffusion shim/platform dependency. Sequence by consuming that owner’s commit or explicit handoff; never have a second writer (`docs/plans/plan-layers-to-shipped-2026-07-16.md:307-311`, `docs/plans/plan-layers-to-shipped-2026-07-16.md:395-401`).

### Batch MV-1 — `lab-vision` landing and strict CPU gates (MEDIA-02)

**Frozen file scope (exact):**

- Workspace metadata: `.importlinter`, `mypy.ini`, `pyproject.toml`, `uv.lock`, `packages/lab-diffusion/pyproject.toml`, `packages/lab-vision/pyproject.toml`.
- Vision public/core files: `packages/lab-vision/src/lab/vision/__init__.py`, `client.py`, `control.py`, `control/__init__.py`, `cutout.py`, `host_routes.py`, `service.py`, `sidecar_main.py`, `tasks.py`, `upscale.py`, `py.typed`.
- Vision pure ops: `packages/lab-vision/src/lab/vision/ops/__init__.py`, `canny.py`, `mask_ops.py`, `palette.py`, `skeleton.py`, `tile.py`.
- Vision loaders: `packages/lab-vision/src/lab/vision/loaders/__init__.py`, `birefnet.py`, `depth_anything.py`, `dfine.py`, `esrgan.py`, `florence2.py`, `gdino.py`, `rtdetr.py`, `sam2.py`, `sam2_video.py`, `swin2sr.py`, `upernet.py`, `vitpose.py`, `wd_tagger.py`.
- Vision routes/video: `packages/lab-vision/src/lab/vision/routes/__init__.py`, `core_routes.py`, `enhancement_routes.py`, `understanding_routes.py`, `video_routes.py`, `packages/lab-vision/src/lab/vision/routes_extended.py`, `packages/lab-vision/src/lab/vision/video/__init__.py`, `raft_flow.py`, `scenedetect.py`.
- Vision registry data: `packages/lab-vision/src/lab/vision/models/__init__.py`, `birefnet_dynamic.yaml`, `depth_anything_v2_small.yaml`, `dfine_small_coco.yaml`, `florence2_large_ft.yaml`, `florence_2_large_ft.yaml`, `gdino_tiny.yaml`, `grounding_dino_tiny.yaml`, `realesrgan_x4plus.yaml`, `rtdetr_r50vd_coco_o365.yaml`, `sam2_1_hiera_tiny.yaml`, `swin2sr_classical_x4_64.yaml`, `swin2sr_x4_64.yaml`, `upernet_convnext_tiny.yaml`, `vitpose_plus_base.yaml`, `wd_eva02_large_tagger_v3.yaml`. Duplicate files are in scope so this batch can delete the losing identities rather than leave ambiguity.
- CPU/package tests: `packages/lab-vision/tests/test_control.py`, `test_enhancement.py`, `test_ops.py`, `test_scenedetect.py`, `test_sidecar.py`, `test_understanding.py`, `test_video_track.py`.
- Diffusion integration seam: `packages/lab-diffusion/src/lab/diffusion/pipelines/controlled_t2i.py`, `packages/lab-diffusion/tests/test_controlled_t2i.py` (new).

**Executor:** `claude`, acting as single committer for the `lab-vision` sub-campaign. **Proof:** root dependency and lock contain the package; import-linter proves no upward edge; every loader calls the MV-0 gate; duplicate identities are gone; `uv run --no-sync mypy packages/lab-vision/src packages/lab-vision/tests`, targeted pytest including explicit integration collection, pyright, import-linter, and `just check` pass with no blanket authored-code ignore (`CLAUDE.md:164-179`, `docs/log/2026-07-15.md:273-279`). **Advances:** specialized (a)/(e), universal contract/correctness/coverage. **Collision:** another session owns every live `packages/lab-vision/**` file plus the named workspace and controlled-T2I changes. This batch must be planned as review/finish of that owner’s landed commit, not parallel editing (`docs/plans/plan-layers-to-shipped-2026-07-16.md:307-311`, `docs/plans/plan-layers-to-shipped-2026-07-16.md:395-401`). Root `.importlinter`, `mypy.ini`, `pyproject.toml`, and `uv.lock` are also campaign-wide collision magnets; serialize their merge.

### Batch MV-2 — real vision certification drivers (MEDIA-03)

**Frozen file scope (exact):**

- `packages/lab-vision/scripts/verify_control_e2e.py`
- `packages/lab-vision/scripts/verify_sidecar_zero_vram.py`
- `packages/lab-vision/src/lab/vision/_bench_load_cost.py`
- `packages/lab-vision/src/lab/vision/_verify_control_e2e.py`
- `packages/lab-vision/src/lab/vision/_verify_cutout_upscale.py`
- `packages/lab-vision/src/lab/vision/_verify_sidecar_e2e.py`
- `analysis/layers-to-shipped-2026-07-16/certify-media-vision.md` (new)

**Executor:** `claude` (real-model semantics and GPU evidence). **Proof:** run all generated-output control-adherence checks, the real count/lease/memory-cap/zero-idle-VRAM sidecar proof, load-cost measurement, and real neural cutout/upscale proof; record exact commands, model/revision, artifact hashes, metric thresholds, GPU snapshots, and outputs in the certification file (`docs/plans/vision-toolbox-2026-07-15.md:508-567`). **Advances:** specialized (a), universal real-path/certification. **Collision:** current live owner created these untracked verifier files; MV-2 starts only after MV-1 ownership is released. The GPU queue collides operationally with EXP-082 and incumbent campaigns; obey ADR-076 priority/one-queue-owner rules (`docs/adr/ADR-076-diffusion-gpu-sharing-placement.md:53-83`).

### Batch MV-3 — container host operations (MEDIA-04)

**Frozen file scope (exact):**

- `packages/lab-diffusion/src/lab/diffusion/service.py`
- `packages/lab-diffusion/src/lab/diffusion/media_worker.py`
- `packages/lab-diffusion/src/lab/diffusion/cutout.py`
- `packages/lab-diffusion/src/lab/diffusion/upscale.py`
- `packages/lab-diffusion/src/lab/diffusion/postprocess/cutout.py`
- `packages/lab-diffusion/src/lab/diffusion/postprocess/upscale.py`
- `packages/lab-diffusion/src/lab/diffusion/pipelines/cutout.py`
- `packages/lab-diffusion/src/lab/diffusion/pipelines/upscale.py`
- `packages/lab-bodies/src/lab/bodies/media_generator/tools.py`
- `conf/agents/diffusion-tools.yaml`
- `packages/lab-diffusion/tests/test_diffusion_service.py`
- `packages/lab-diffusion/tests/test_diffusion_worker.py`
- `tests/unit/diffusion/test_media_worker.py`
- `tests/unit/bodies/test_media_generator_body.py`
- `scripts/media_generator_e2e.py`

The three cutout/upscale namespace pairs are intentionally all owned here: retain one canonical wrapper pair and delete the redundant pairs. **Executor:** `claude` (container/artifact boundary and merge semantics). **Proof:** protocol/unit tests cover request validation, unknown operation, traversal/foreign artifact refusal, response shapes, and error mapping; then a real ADR-039 container run invokes all seven operations over the one diffusion UDS, verifies artifact hashes/scores, and proves no GPU device/store mount is exposed (`conf/agents/diffusion-tools.yaml:80-125`, ADR-039, ADR-076). **Advances:** specialized (b), universal contract/real path. **Collision:** the untracked wrapper/postprocess/E2E files came from the live vision build and `media_worker` imports their semantics; sequence after MV-1 and coordinate before deleting duplicates. `conf/agents/diffusion-tools.yaml` may also collide with Runtime/Bodies container verification; sequence its single edit.

### Batch MV-4 — output safety plus honest provenance (MEDIA-05, MEDIA-06)

**Frozen file scope (exact):**

- `packages/lab-diffusion/src/lab/diffusion/safety.py`
- `packages/lab-diffusion/src/lab/diffusion/provenance.py`
- `packages/lab-diffusion/src/lab/diffusion/pipelines/_common.py`
- `packages/lab-diffusion/src/lab/diffusion/pipelines/t2v.py`
- `packages/lab-diffusion/src/lab/diffusion/pipelines/foley.py`
- `packages/lab-diffusion/src/lab/diffusion/pipelines/song.py`
- `packages/lab-diffusion/src/lab/diffusion/pipelines/sfx.py`
- `packages/lab-diffusion/src/lab/diffusion/pipelines/tts.py`
- `packages/lab-diffusion/src/lab/diffusion/pipelines/mesh.py`
- `packages/lab-diffusion/tests/test_safety.py`
- `packages/lab-diffusion/tests/test_provenance.py`
- `packages/lab-diffusion/tests/test_pipelines_audio.py`
- `packages/lab-diffusion/tests/test_pipelines_video.py`
- `packages/lab-diffusion/tests/test_pipelines_mesh.py` (new)

**Executor:** `claude`; mandatory policy/security review. **Proof:** real image classifier fixture/model preflight; fail-closed no-classifier/timeout/abstain tests; adult-allowed and refusal/audit regressions; actual bytes/path rather than metadata for supported modalities; explicit logged unsupported modality behavior; embedded/sidecar/watermark-skip/signing-failure provenance tests; strict future-export refusal; one real generated image demonstrates classifier identity and provenance state in the returned/durable envelope (`docs/adr/ADR-075-diffusion-content-safety-provenance.md:53-87`). **Advances:** specialized (c), universal enforcement/correctness/coverage. **Collision:** `mesh.py` is modified in the shared worktree and may overlap the live vision/diffusion session; serialize. This batch deliberately does not edit ADR/body prose—MV-6 owns documentation, keeping file sets disjoint.

### Batch MV-5 — EXP-082 finding-grade run (MEDIA-07)

**Frozen file scope (exact):**

- `scripts/exp082_metric_reliability.py`
- `conf/sweep/exp-082-metric-reliability.yaml`
- `tests/unit/scripts/test_exp082_metric_reliability.py`
- `docs/exp/EXP-082-diffusion-metric-reliability.md`
- `analysis/exp-082/preflight.json`
- `analysis/exp-082/trace.jsonl`
- `analysis/exp-082/checkpoint.json`
- `analysis/exp-082/summary.json`
- `analysis/exp-082/result.json`
- `docs/findings/F-066-exp-082-diffusion-metric-reliability.md` (new; steward must confirm/reserve F-066 immediately before dispatch)

Existing timestamp/hash-named smoke traces remain historical and are not rewritten; the batch writes canonical full-run files or a manifest pointing to immutable heavy artifacts. **Executor:** `claude` (pre-registration semantics, trust transition, analysis/finding). **Proof:** dry-run asserts exactly 3,200 unique cells and 200 model/prompt blocks; CMMD/reference failure halts; a resumability fault injection preserves completed cells; the real detached run records 3,200 terminal cells, complete two-axis scores and load-bearing CMMD, frozen-trace reanalysis reproduces `summary.json`, and the run reaches `validity_passed` with MLflow/run links in F-066 (`docs/exp/EXP-082-diffusion-metric-reliability.md:129-180`, `docs/exp/EXP-082-diffusion-metric-reliability.md:232-263`, `CLAUDE.md:109-117`). **Advances:** specialized (d), universal certification. **Collision:** wait for Trust Spine SHIPPED and its final trust API; reserve the finding number against every other finding-writing layer; coordinate exclusive GPU queue ownership with MV-2 and all incumbent EXPs (`docs/plans/plan-layers-to-shipped-2026-07-16.md:338-352`, ADR-076). If another session takes F-066, the steward must rename this one path before freezing the batch; no two findings may share an ID.

### Batch MV-6 — contract docs and Media CERTIFY (MEDIA-08)

**Frozen file scope (exact):**

- `packages/lab-diffusion/README.md` (new)
- `packages/lab-vision/README.md` (new)
- `packages/lab-bodies/src/lab/bodies/media_generator/body.py`
- `docs/adr/ADR-072-diffusion-domain-charter.md`
- `docs/adr/ADR-073-diffusion-execution-backbone.md`
- `docs/adr/ADR-074-diffusion-model-registry-licensing.md`
- `docs/adr/ADR-075-diffusion-content-safety-provenance.md`
- `docs/adr/ADR-076-diffusion-gpu-sharing-placement.md`
- `analysis/layers-to-shipped-2026-07-16/certify-media.md` (new; incorporates/links `certify-media-vision.md` without rewriting it)
- `docs/charter.md`
- `CHANGELOG.md`

**Executor:** `claude`. **Proof:** re-run MV-0..5 targeted tests, `just check`, real container seven-tool E2E, real vision proofs, classifier/provenance bypass attempts, and frozen-trace finding verification; paste concise outputs and commit/model/artifact/run identifiers into `certify-media.md`; verify every MEDIA-* gap has exactly one disposition; then link that artifact from the charter’s SHIPPED Media row and changelog (`docs/plans/plan-layers-to-shipped-2026-07-16.md:177-191`). **Advances:** universal documentation/certification and completes specialized (a)-(e). **Collision:** `docs/charter.md` and `CHANGELOG.md` are shared by every layer and belong operationally to Wave-4’s single global committer. Media’s executor should prepare the exact Media paragraphs/evidence, but the orchestrator must sequence or apply the global maturity-map/changelog edits once, after every layer’s certification (`docs/plans/plan-layers-to-shipped-2026-07-16.md:350-357`). The ADR files may collide with the live vision owner; wait for its release. The general media-agent template is recorded here as `→bundle-campaign`, not built.
