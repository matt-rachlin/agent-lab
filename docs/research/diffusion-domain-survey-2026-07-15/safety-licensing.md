---
doc_id: diffusion-domain-survey-2026-07-15-safety-licensing
title: 'Safety, licensing, provenance'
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
- diffusion
---

# Local Diffusion Models: Safety, Licensing & Provenance Survey

_Research note for agent-lab — 2026-07-15. Frame: one RTX 3080 Ti (12 GB, Ampere SM86, bf16 yes/FP8 no), 64 GB RAM, ~235 GB free RAID0, local-first, cloud gen as optional paid tier. LLM agents (not humans) drive generation._

## Bottom line

Three license buckets dominate and the boundaries are sharp: **Apache-2.0 permissive** (Flux.1 **schnell**, **Qwen-Image / Qwen-Image-2512**, **Wan 2.2**, **Mochi 1**, **ACE-Step**), **revenue-gated community licenses** (Stability's SD3.5 + Stable Audio Open at a **$1M/yr** total-company-revenue cliff; Tencent HunyuanVideo at **100M MAU**), and **non-commercial research licenses** (all Flux.1/2 **[dev]** variants — dev, Krea, Kontext, Fill, Depth, Canny, Redux). The safety default flipped in the agent era: the pipelines the lab will actually use (ComfyUI, `diffusers` with `safety_checker=None`) ship **no content filter on by default**, so the lab must add its own. Provenance is now a regulatory line item: **EU AI Act Article 50 transparency obligations became applicable 2 August 2026**, and the named technical mechanism is **C2PA Content Credentials**. Supply chain: **safetensors, never pickle**, and treat **ComfyUI custom nodes as arbitrary code execution**.

---

## (a) License matrix

| Model | Modality | Params | License | Commercial? | Released |
|---|---|---|---|---|---|
| **Flux.1 schnell** | image | 12B | **Apache-2.0** | Yes, unrestricted (model + output) | Aug 2024 |
| **Flux.1 [dev]** | image | 12B | BFL Non-Commercial License v2.0 (updated 2025-11-25) | **No** (model); outputs usable commercially, but **not to train competitors** | Aug 2024 |
| **Flux.1 Krea [dev]** | image | 12B | Same BFL Non-Commercial v2.0 | No | 2025-07-31 |
| **Flux.1 Kontext [dev]** | image edit | 12B | Same BFL Non-Commercial v2.0 | No | 2025 |
| **Flux.2 [dev]** | image | (larger) | Same BFL Non-Commercial v2.0 umbrella | No | late 2025 |
| **Qwen-Image** | image (MMDiT) | 20B | **Apache-2.0** | Yes | 2025-08-04 |
| **Qwen-Image-Edit** | image edit | 20B | **Apache-2.0** | Yes | 2025-08-18 |
| **Qwen-Image-2512** | image | 20B | **Apache-2.0** | Yes | 2025-12-31 |
| **SD 3.5 (Large/Medium)** | image | 8B / 2.5B | Stability **Community License** | Free <**$1M** total annual revenue; else Enterprise license | Oct 2024 |
| **Wan 2.2** | video (T2V+I2V) | multi | **Apache-2.0** | Yes | 2025 |
| **Mochi 1** | video | 10B | **Apache-2.0** | Yes | 2024 |
| **HunyuanVideo** | video | 13B | Tencent Community License | Free up to **100M MAU**; else separate license; **regional carve-outs** (EU/UK/KR excluded in the community grant) | 2024 |
| **LTX-Video / LTX-2** | video | — | Lightricks license; **separate commercial agreement required** | Conditional | 2025 |
| **ACE-Step (3.5B, v1.5)** | audio/music | 3.5B | **Apache-2.0** | Yes | 2025-06 |
| **Stable Audio Open 1.5** | audio | — | Stability Community License (same $1M gate); trained on CC0/CC-BY/CC-BY-NC Freesound | Conditional | 2025 |
| **MusicGen (Meta)** | audio | — | **CC-BY-NC-4.0** | **No** — non-commercial | 2023 |

**Key license traps for a registry to encode:**

- **Flux [dev] output rights ≠ model rights.** The model is non-commercial, but generated *images* can be used commercially — *except* to train competing models. All the `[dev]` derivatives share one umbrella license (v2.0, updated 2025-11-25). A LoRA fine-tuned on Flux.1-dev is a **derivative work of a non-commercial base** — the LoRA inherits the non-commercial restriction regardless of what the LoRA author claims. This is the single most-violated term on Civitai.
- **Stability's $1M threshold is *total company revenue*, from any source**, not AI revenue — and crossing it *terminates* the license (not just requires an upgrade). A LoRA trained on SD3.5 is a "Derivative Work" and revenue "generated indirectly" counts.
- **HunyuanVideo community license excludes several jurisdictions** and gates on MAU, not revenue — different axis than Stability.
- **VAE licensing leaks:** projects (e.g. Lumina-Image-2.0) deliberately swap the Flux.1-dev VAE for the **schnell** VAE specifically to escape the dev non-commercial terms — a sign that even sub-components carry the license.
- **Civitai provenance risk:** community checkpoints/LoRAs frequently (1) mislabel base-model license (Flux-dev derivatives tagged "commercial OK"), (2) merge weights of incompatible licenses, and (3) ship as **pickle `.ckpt` with executable payloads**. Provenance for a Civitai asset is often unverifiable — treat license + safety as *unknown* unless proven.

---

## (b) NSFW / safety tooling — the agent-driven reality

- **`diffusers` `StableDiffusionSafetyChecker`** (CLIP-based, returns a black image on NSFW detection) is the only turnkey filter, and it is **trivially and near-universally disabled**: `from_pretrained(..., safety_checker=None, requires_safety_checker=False)`. It only exists on the legacy SD1.x/2.x `StableDiffusionPipeline`; **SDXL, SD3.5, Flux, Qwen-Image pipelines ship no equivalent checker**.
- **ComfyUI has no safety filter by default.** Any filtering is an optional community custom node the user adds. This is the lab's actual generation surface.
- **Consequence for agents:** when an LLM agent orchestrates generation, there is no human eyeballing outputs before they land. The lab must insert its own guardrails at two points: **(1) prompt-side** — a text classifier / blocklist on the agent's generation request before it reaches the pipeline; **(2) output-side** — a CLIP/NSFW image classifier (e.g. an open NSFW-detector model) on the produced asset before it is written/returned. Neither is on by default in any pipeline the lab will use, so both are net-new lab code.
- **Standard practice when agents drive:** prompt classification + output classification + refusal on a defined category list (CSAM absolute-refuse, plus lab-policy categories), with the refusal logged. Google/Adobe/OpenAI-hosted stacks do this server-side; local stacks do not — parity is the lab's job.

---

## (c) Provenance & regulation

- **EU AI Act Article 50** transparency obligations **became applicable 2 August 2026**. Two duties bite the lab:
  - **Provider duty** (if the lab distributes a generative system/output): outputs must be **marked in a machine-readable format detectable as artificially generated**.
  - **Deployer duty**: content that is a **deep fake** (image/audio/video) or public-interest text must be **disclosed as AI-generated** to the viewer, clearly, at first exposure. **Exemption:** content under genuine **human review / editorial control** where a person holds editorial responsibility.
  - Penalties: up to **€15M or 3% of global annual turnover**. The Commission's **Code of Practice on marking/labelling** names **C2PA** by example as the machine-readable mechanism, plus official **EU transparency icons** (2026).
- **C2PA Content Credentials** = a cryptographically **signed manifest embedded in the file** (claim generator + digital signature). Open tooling: **`c2patool`** (Rust CLI) and **`c2pa-python`** — the lab can sign generated assets locally with its own signing cert. As of early 2026, Google (Imagen/Gemini, `trainedAlgorithmicMedia`), Adobe Firefly, OpenAI DALL·E, and Midjourney all embed C2PA on output. **C2PA metadata is strippable** (it travels with the file), so it is a provenance/disclosure tool, not tamper-proof forensics.
- **Invisible watermarking** is the complementary (harder-to-strip) layer:
  - **`invisible-watermark`** (the DWT-DCT library SDXL already calls) is **post-hoc, low-robustness** — fine for a "this is AI" beacon, defeated by moderate edits.
  - **SynthID** is **Google-proprietary**; as of late 2025 only Google models + partners embed it — **not available** for Flux/SD/Qwen local pipelines.
  - **MarkDiffusion** (open-source, 2025) integrates watermarking *into the diffusion sampling* (8 algorithms) — the open path to in-process robust watermarks if the lab wants more than `invisible-watermark`.

---

## (d) Supply chain

- **Format: safetensors, always.** Safetensors is JSON metadata + raw tensors — **no Python objects, no code execution**. Pickle (`.ckpt`, `.bin`, `.pt`) deserializes arbitrary Python and grants RCE on load. Still ~1.3M pickle files vs ~900k safetensors on HF, so pickle is not going away.
- **HF scanning is defense-in-depth, not a guarantee.** HF runs **Picklescan + ProtectAI ModelScan + JFrog** on every uploaded file. But 2025 saw multiple bypasses: **PickleScan CVEs** (fixed 0.0.31, 2025-09-02), **broken-pickle** models that error in `torch.load` but still execute, and **7z/ZIP-flag tricks** that evade the scanner while PyTorch still loads them. ReversingLabs found live malicious models on HF. So: **prefer safetensors; if forced to load pickle, do it in a sandbox with `weights_only=True`.**
- **ComfyUI custom nodes are the sharpest edge.** Nodes are **Python that runs with full server privileges**. 2025 incidents: malicious nodes installing fake `openai`/`anthropic` packages that run encoded PowerShell to stage malware ("GHOST v6.0"); and (2026-04) **1,000+ exposed ComfyUI instances hijacked into a cryptomining botnet**. ComfyUI's own `checkpoint_pickle.py` had an **unsafe-pickle RCE (issue #12245)**. ComfyUI-Manager adds security-level gating and can remotely disable known-malicious nodes, but the trust model is: **installing a node == running its author's code.**
- **Civitai downloads** compound both problems: unverified provenance + frequent pickle format + license mislabeling.

---

## Recommended lab policy

**Default-on protections (adopt now):**
1. **Format gate:** refuse to load any non-`safetensors` weight. Pickle only under explicit override + sandboxed subprocess with `weights_only=True`.
2. **Output-side safety classifier** on every agent-generated image/audio/video before it is persisted or returned; **absolute refuse on CSAM**; lab-policy category list otherwise; log every refusal.
3. **Prompt-side classifier/blocklist** on the agent's generation request.
4. **Provenance stamp on every generated asset:** embed **C2PA** (`c2patool`, lab signing cert) declaring "AI-generated" + model id, **and** apply `invisible-watermark`. This pre-satisfies EU AI Act Art. 50 provider/deployer marking.
5. **ComfyUI node allowlist:** pin a vetted set of custom nodes by commit; block ComfyUI-Manager arbitrary install in any agent-driven run; never expose a ComfyUI instance to the network.

**License metadata per model in the registry (track these fields):** `license_id`, `commercial_ok` (bool/conditional), `revenue_or_mau_gate`, `output_rights` (distinct from model rights), `derivative_inherits` (LoRA/merge inheritance), `jurisdiction_exclusions`, `provenance_source` (HF-official vs Civitai-unverified), `format` (safetensors/pickle), `scanned` (HF scan status). Gate agent selection on `commercial_ok` matching the run's intent.

**What to refuse outright:** loading pickle weights unsandboxed; using Flux-`[dev]`/SD3.5-derived LoRAs for any commercial deliverable without confirming inherited terms; MusicGen for commercial audio (CC-BY-NC); publishing deep-fake image/audio/video of real people without C2PA marking + disclosure; installing unvetted ComfyUI nodes in an autonomous run; treating Civitai license tags as authoritative.

**Defer/skip:** SynthID (proprietary, unavailable locally — skip); MarkDiffusion in-process watermarking (defer — adopt only if `invisible-watermark`+C2PA proves insufficient); Stability Enterprise license (defer until/unless a deliverable needs SD3.5 commercially at scale — Apache alternatives Qwen-Image/Flux-schnell avoid the question entirely).

---

## Sources

- [Flux GitHub — official inference + model_licenses](https://github.com/black-forest-labs/flux) — canonical; schnell = Apache-2.0, dev = non-commercial.
- [BFL FLUX [dev] Non-Commercial License v2.0](https://bfl.ai/legal/non-commercial-license-terms) — authoritative; lists all `[dev]` variants incl. Krea, Kontext, Flux.2.
- [black-forest-labs/FLUX.1-Krea-dev (HF)](https://huggingface.co/black-forest-labs/FLUX.1-Krea-dev) — 12B, released 2025-07-31.
- [Model Licenses & Restrictions — DeepWiki](https://deepwiki.com/black-forest-labs/flux/5.1-model-licenses-and-restrictions) — secondary summary of dev output rights.
- [Stability AI License](https://stability.ai/license) + [Community License update](https://stability.ai/news-updates/license-update) — authoritative; $1M total-revenue gate.
- [stabilityai/stable-diffusion-3.5-large LICENSE.md](https://huggingface.co/stabilityai/stable-diffusion-3.5-large/blob/main/LICENSE.md) — primary license text.
- [Qwen/Qwen-Image (HF)](https://huggingface.co/Qwen/Qwen-Image) + [QwenLM/Qwen-Image (GitHub)](https://github.com/QwenLM/Qwen-Image) — Apache-2.0, 20B MMDiT, dates.
- [Qwen-Image-2512 (VentureBeat)](https://venturebeat.com/technology/open-source-qwen-image-2512-launches-to-compete-with-googles-nano-banana-pro) — 2025-12-31 update, secondary.
- [LTX open-source video models guide](https://ltx.io/blog/open-source-video-generation-models-guide) — vendor-authored landscape; Wan 2.2/Mochi Apache, Hunyuan 100M MAU, LTX separate license.
- [ACE-Step GitHub](https://github.com/ace-step/ACE-Step) + [ACE-Step-v1-3.5B (HF)](https://huggingface.co/ACE-Step/ACE-Step-v1-3.5B) — Apache-2.0, 3.5B, 8GB VRAM.
- [Spheron open-source music guide](https://www.spheron.network/blog/deploy-open-source-ai-music-generation-gpu-cloud-2026/) — MusicGen CC-BY-NC, Stable Audio Open community license; secondary.
- [HF diffusers — disable safety checker (issue #3422)](https://github.com/huggingface/diffusers/issues/3422) + [PR #254](https://github.com/huggingface/diffusers/pull/254) — primary; `safety_checker=None`.
- [HF Pickle Scanning docs](https://huggingface.co/docs/hub/security-pickle) — authoritative; Picklescan/ProtectAI/JFrog stack.
- [JFrog — 3 zero-day PickleScan vulns](https://jfrog.com/blog/unveiling-3-zero-day-vulnerabilities-in-picklescan/) + [Sonatype 4 vulns](https://www.sonatype.com/blog/bypassing-picklescan-sonatype-discovers-four-vulnerabilities) — vendor security research; 2025 bypasses.
- [The Hacker News — broken-pickle malware on HF](https://thehackernews.com/2025/02/malicious-ml-models-found-on-hugging.html) + [ReversingLabs](https://www.reversinglabs.com/blog/rl-identifies-malware-ml-model-hosted-on-hugging-face) — incident reporting.
- [Snyk Labs — Hacking ComfyUI through custom nodes](https://labs.snyk.io/resources/hacking-comfyui-through-custom-nodes/) + [ComfyUI issue #12245](https://github.com/Comfy-Org/ComfyUI/issues/12245) + [ComfyUI Jan-2025 security update](https://blog.comfy.org/p/comfyui-2025-jan-security-update) — primary/authoritative.
- [The Hacker News — 1,000+ ComfyUI instances cryptomining botnet (2026-04)](https://thehackernews.com/2026/04/over-1000-exposed-comfyui-instances.html) — incident.
- [EU AI Act Article 50 (full text)](https://artificialintelligenceact.eu/article/50/) + [EC Code of Practice on marking AI content](https://digital-strategy.ec.europa.eu/en/policies/code-practice-ai-generated-content) — authoritative regulatory text; 2 Aug 2026 applicability.
- [Sidley — Art. 50 compliance by 2 Aug 2026](https://datamatters.sidley.com/2026/06/24/eu-ai-act-transparency-obligations-preparing-for-compliance-by-2-august-2026/) — law-firm analysis, secondary.
- [C2PA Viewer — EU AI Act + Content Credentials](https://c2paviewer.com/articles/eu-ai-act-content-credentials) + [MetaStrip — AI image detection 2026](https://metastrip.app/blog/ai-image-detection-2026-update) — C2PA-as-mechanism; secondary.
- [SynthID 2025 coverage](https://jesusiniesta.es/blog/synthid-invisible-watermarks-2025) + [MarkDiffusion (arXiv 2509.10569)](https://arxiv.org/html/2509.10569v1) — watermarking landscape; SynthID proprietary, MarkDiffusion open.
