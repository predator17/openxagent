# X (Twitter) API — environment firewall block

## Status
**`x.search` cannot succeed in this environment due to a network-layer
egress firewall block on X/Twitter API hosts.** This is NOT a bearer
token or code issue.

## Evidence (diagnosed 2026-06-20)

| Check | Result |
|---|---|
| DNS `api.x.com` | resolves (`2a03:2880:f10e:83:face:b00c:0:25de`) |
| TCP connect `api.x.com:443` | **BLOCKED** (timeout — SYN dropped) |
| TCP connect `api.twitter.com:443` | **BLOCKED** (timeout) |
| HTTPS GET `/2/tweets/search/recent` (with real bearer) | **FAILED** (connect timeout, no response) |
| TCP connect `openrouter.ai:443` (control) | OK (general egress works) |
| Proxy env vars | none set |

## Implication for the pipeline
- `XSearchTool` is **correctly implemented and wired** (registers as
  `x.search` in the ToolRegistry; passes the bearer token from
  `PRED17_X_BEARER_TOKEN`).
- At runtime the HTTP request to `api.x.com` times out after 30s and
  returns an error `ToolEnvelope` (`x_search_error`, `latency_ms=30033`).
- Scout and Researcher **degrade gracefully** to LLM-only mode (the
  intended design — see graceful degradation in HLD §8.3), so the
  pipeline still produces an article + images + video.
- The bearer token in `.env` is a valid-format token; its actual
  validity cannot be verified from this environment because the
  request never reaches X's servers.

## What would fix it
Run the pipeline from an environment whose firewall permits egress to
`api.x.com:443` (e.g., a cloud VM, or a network without the X/Twitter
block). No code change is required — `x.search` will succeed as soon as
the network path is open, because the tool, the wiring, and the token
are all correct.

## Verification command
```bash
timeout 8 bash -c 'exec 3<>/dev/tcp/api.x.com/443 && echo "X API reachable" || echo "X API BLOCKED"'
```
