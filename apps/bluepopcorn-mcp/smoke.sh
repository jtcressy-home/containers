#!/usr/bin/env bash
set -euo pipefail

image="${1:?image is required}"

# Match the image arch so an arm64 load on an amd64 runner uses qemu instead of
# failing with an exec-format error.
platform="$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "${image}")"

docker run --rm --platform "${platform}" "${image}" --help

cid="$(docker run -d \
    --platform "${platform}" \
    -p 127.0.0.1:8080:8080 \
    -e SEERR_URL=http://example.invalid \
    -e SEERR_API_KEY=dummy \
    -e MCP_API_KEY=dummy \
    "${image}")"
trap 'docker rm -f "${cid}" >/dev/null 2>&1 || true' EXIT

for _ in $(seq 1 30); do
    if curl -fsS http://127.0.0.1:8080/health; then
        exit 0
    fi
    sleep 1
done

docker logs "${cid}" >&2
exit 1
