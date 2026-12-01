---
doc_id: runbook-agent-containerization-quickstart
title: 'Quickstart: running an experiment inside a container (ADR-039)'
zone: lab
kind: runbook
status: active
owner: m
created: '2026-06-20'
last_updated: '2026-06-20'
last_verified: '2026-06-20'
tags:
- lab
- runbook
- containerization
- adr-039
- security
- experiments
depends_on:
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: code
  target: packages/lab-platform/src/lab/platform/container_runner.py
- kind: code
  target: packages/lab-platform/src/lab/platform/container_spec.py
- kind: code
  target: conf/agents/text-only-litellm-with-lab.yaml
- kind: code
  target: conf/agents/text-only.yaml
- kind: code
  target: scripts/exp046_theorem_prover.py
- kind: code
  target: scripts/lab_container_run.py
---

# Quickstart: containerizing an experiment

ADR-039 says: any script that wires tools to a model MUST run inside a container. This runbook is the 5-minute version of how to do that.

## TL;DR

```python
# my_experiment.py
# CONTAINER_SPEC: conf/agents/text-only-litellm-with-lab.yaml
"""My experiment."""
from lab.platform.litellm_client import lab_completion
# ... your code ...
```

```bash
# Dispatch via lab-dispatch — gate enforces the CONTAINER_SPEC marker
lab-dispatch scripts/my_experiment.py
# Or run directly inside the container
python scripts/lab_container_run.py \
    --spec conf/agents/text-only-litellm-with-lab.yaml \
    --script scripts/my_experiment.py
```

That's it. Read on for the details.

## The container specs available

Under `conf/agents/`:

| Spec | When to use | Network | Time cap |
|---|---|---|---|
| `text-only.yaml` | Minimum-privilege probe; no network at all | None | 5 min |
| `text-only-litellm.yaml` | Bare text-only LiteLLM calls (no lab deps) | LiteLLM only | 12h |
| `text-only-litellm-with-lab.yaml` | **Most experiments**: completions + lab code + Redis + LiteLLM | LiteLLM + Redis bridge | 12h |
| `with-lean.yaml` | Theorem-prover sweeps; Lean binary + Mathlib KB mounted ro | LiteLLM only | 12h |

All four:
- Run as uid 10001 (non-root, non-`m`)
- Use gVisor (runsc) for syscall isolation
- Drop ALL Linux capabilities
- Read-only root, tmpfs scratch
- Default-deny network

## What the spec controls

A container spec YAML controls:

- **image** — pinned content-addressed; refuses to run if image was rebuilt with different content
- **runtime** — `runsc` (gVisor) + flags
- **user** — UID/GID inside container
- **network** — `deny` default + explicit allowlist (allowlisted hosts get DNS-resolved + added to /etc/hosts; everything else fails to resolve)
- **mounts** — tmpfs scratch + read-only bind mounts
- **resources** — memory, CPU, pids, wall-time caps
- **env** — env vars set inside the container (PYTHONPATH, LAB_LITELLM_URL, etc.)
- **capabilities** — drop ALL by default

## The dispatch flow

```
lab-dispatch scripts/my_experiment.py
  ↓
~/scripts/lab-dispatch (bash)
  ├─ ADR-039 gate: script has CONTAINER_SPEC marker? Spec file exists?
  ├─ labjobs gate: script wraps long work in lab.platform.labjobs.Job?
  └─ pueue add → script runs as host process (today's path)
```

> **Important caveat (2026-06-20)**: today's lab-dispatch puts the script
> on pueue, which runs it as a host process. The dispatch gate ONLY
> blocks scripts that wire tools to a model from running at all without
> a CONTAINER_SPEC. To actually EXECUTE the script inside a container,
> use `lab_container_run.py` directly OR wrap the pueue entry with it.
> Next step in the rollout: lab-dispatch detects CONTAINER_SPEC and
> auto-wraps with lab_container_run.

## Running a script inside a container manually

```bash
python scripts/lab_container_run.py \
    --spec conf/agents/text-only-litellm-with-lab.yaml \
    --script scripts/exp046_theorem_prover.py \
    -- --n-tasks 6 --n-seeds 1
```

What this does:
1. Loads + validates the spec
2. Verifies image digest matches `conf/lab-experiment-image.sha`
3. Stages your script in a tempdir with world-readable perms
4. Spawns a fresh `podman run` with all spec flags applied
5. Bind-mounts the script in read-only
6. Captures stdout/stderr + exit code
7. Cleans up the staging dir

Cold start: ~300ms (gVisor). Total overhead vs running on host: negligible for any experiment >1s.

## What if my experiment needs additional access?

Edit the spec. Common additions:

```yaml
mounts:
  # Bind-mount an extra read-only data source.
  - type: bind
    source: /home/user/db/kb/my-special-kb
    target: /db/special
    readonly: true

# Or for a writable output dir, use a bind-mount:
  - type: bind
    source: /data/lab/code/analysis/exp-099
    target: /data/output
    readonly: false
```

Or pass via `--bind` CLI:
```bash
python scripts/lab_container_run.py \
    --spec conf/agents/text-only-litellm-with-lab.yaml \
    --script scripts/exp099.py \
    --bind /data/lab/code/analysis/exp-099:/data/output \
    -- --whatever-args
```

## What if my script needs secrets (LiteLLM key)?

Pass them via env. The container's spec doesn't bake secrets into the image; you supply them at run time:

```bash
# Inside lab_container_run.py — the CLI doesn't yet expose --env.
# For now, use the Python API:
python -c "
from lab.platform.container_spec import load_spec
from lab.platform.container_runner import run_script_in_container
from pathlib import Path
import os
spec = load_spec('conf/agents/text-only-litellm-with-lab.yaml')
r = run_script_in_container(
    spec, Path('scripts/my_experiment.py'),
    extra_env={'LAB_LITELLM_KEY': open('/data/lab/code/.env').read().split('LITELLM_MASTER_KEY=')[1].split('\n')[0]},
)
"
```

Followup: CLI flag `--env-from-file` should be added so dispatch can hand the key off.

## Authoring a new spec

Use `conf/agents/text-only-litellm-with-lab.yaml` as the template. The schema fields are documented in `lab.platform.container_spec.ContainerSpec`. Required minimum:

```yaml
apiVersion: lab/v1
kind: ContainerSpec
metadata:
  name: my-spec
image:
  name: localhost/lab-experiment
  tag: "0.1"
  digest_file: conf/lab-experiment-image.sha
```

Everything else defaults to safe (network deny, drop all caps, non-root uid).

## Rebuilding the image

If you add a Python dependency that an experiment needs:

```bash
# Edit containers/Containerfile.lab-experiment, then:
cd /data/lab/code
podman build -f containers/Containerfile.lab-experiment -t localhost/lab-experiment:0.2 .
podman inspect localhost/lab-experiment:0.2 --format '{{.Id}}' > conf/lab-experiment-image.sha
# Update the spec's image tag to 0.2 and commit both.
```

The digest pin ensures specs can't accidentally use an older or different image.

## Testing isolation

To verify the sandbox actually isolates:

```bash
python scripts/lab_container_run.py \
    --spec conf/agents/text-only.yaml \
    --script tests/integration/test_sandbox.py
```

Or for a quick check:
```bash
podman run --rm --runtime=runsc --runtime-flag=ignore-cgroups \
    --security-opt label=disable --network=none \
    --user 10001:10001 --tmpfs /workspace --workdir /workspace \
    localhost/lab-experiment:0.1 \
    sh -c 'id; touch /etc/x 2>&1 || echo "deny-write OK"; python3 -c "import urllib.request,socket; socket.setdefaulttimeout(1); urllib.request.urlopen(\"http://example.com/\")" 2>&1 | head -1'
```

Should show: uid 10001, write deny, network deny.

## Gaps + roadmap

- **lab-dispatch auto-wrap with lab_container_run** — currently the
  dispatch gate refuses uncontained agent scripts but doesn't
  automatically run others IN containers. Next iteration.
- **--env-from-file in the CLI** — for cleaner secret passing.
- **Image build CI** — today the image is built manually; could be a
  `just build-container` recipe + signed reproducible build.
- **Per-experiment specs** — each EXP-NNN that wants tools could ship
  its own `conf/agents/exp-NNN.yaml` rather than picking from the
  shared three.
- **gVisor net policy** — current network restriction is DNS-based;
  see ADR-039 §"Acceptable for v1" for the caveats. An L3 firewall
  via slirp4netns custom rules is the hardening path.
