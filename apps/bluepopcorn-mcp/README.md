# bluepopcorn-mcp

Container image for the MCP-only BluePopcorn server.

```text
ghcr.io/jtcressy-home/bluepopcorn-mcp
```

Pin downstream manifests by the release index digest, not by `rolling`:

```text
ghcr.io/jtcressy-home/bluepopcorn-mcp:0.1.0@sha256:<index digest>
```

## Build

`docker-bake.hcl` is the image contract. `UPSTREAM_REF` is the pinned
`Averyy/bluepopcorn` commit (`73b442abb6920c31170758cd1cef4f9463724916` on
`main`), annotated for Renovate's `git-refs` datasource. The Dockerfile fetches
that commit into a virtualenv, applies `patches/`, and runs
`tests/test_dup_guard.py` in a `test` stage. The runtime stage copies a marker
from that stage, so a failed suite fails the image build.

## Runtime

The container runs:

```sh
python -m bluepopcorn.mcp
```

Required environment variables:

| Variable | Description |
| --- | --- |
| `SEERR_URL` | Jellyseerr or Overseerr base URL |
| `SEERR_API_KEY` | Jellyseerr or Overseerr API key |
| `MCP_API_KEY` | Bearer token accepted by the MCP HTTP endpoint |

Optional environment variables:

| Variable | Default |
| --- | --- |
| `HTTP_HOST` | `0.0.0.0` |
| `HTTP_PORT` | `8080` |
| `HTTP_TIMEOUT` | `15` |
| `MIN_RATING_VOTES` | `50` |
| `SEERR_API_USER` | unset |
| `JELLYSEERR_API_USER` | unset; fallback alias for `SEERR_API_USER` |

When `SEERR_API_USER` is set, the image sends it to Seerr as `X-API-User`.

Endpoints:

| Path | Purpose |
| --- | --- |
| `/mcp` | Streamable HTTP MCP endpoint |
| `/health` | Unauthenticated health check |
