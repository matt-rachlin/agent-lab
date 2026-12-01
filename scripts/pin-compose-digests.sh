#!/usr/bin/env bash
# Captures the currently-pulled image digests and rewrites compose.yml in place
# with `tag@sha256:...` form. Skips litellm (POST-SPIKE per audit P8.3).
#
# Added by 2026-06-15 audit P3.13.
set -euo pipefail
COMPOSE=/data/lab/services/compose.yml
for svc in minio prometheus grafana tempo searxng; do
  img=$(podman compose -f "$COMPOSE" config | yq ".services.$svc.image")
  digest=$(podman image inspect "$img" --format '{{.Digest}}' 2>/dev/null || true)
  if [[ -n "$digest" && -n "$img" ]]; then
    new="${img%@*}@${digest}"
    sed -i "s|image: ${img}|image: ${new}|" "$COMPOSE"
    echo "pinned $svc → $new"
  else
    echo "skip $svc (no digest available; pull image first)" >&2
  fi
done
