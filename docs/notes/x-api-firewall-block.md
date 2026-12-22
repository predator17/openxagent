# X (Twitter) API — Environment Firewall Block & Proxy Workaround

## Status

Direct egress from this host to `api.x.com:443` / `api.twitter.com:443` is blocked at the network firewall layer (TCP SYN packets dropped). This is **not** a bearer-token or code issue. Per **ADR-0036**, routing X API traffic through a local HTTP/HTTPS proxy tunnel (`HTTPS_PROXY`) cleanly restores full live X search and publishing while keeping LLM/media API calls direct via `NO_PROXY`.

## Evidence (Diagnosed 2026-06-20; Verified 2026-12-22)

| Check | Direct (No Proxy) | With `HTTPS_PROXY` Tunnel |
| :--- | :--- | :--- |
| DNS `api.x.com` | Resolves (`2a03:2880:...`) | Resolves |
| TCP connect `api.x.com:443` | **BLOCKED** (connect timeout — SYN dropped) | **OK** via proxy |
| TCP connect `api.twitter.com:443` | **BLOCKED** (connect timeout) | **OK** via proxy |
| HTTPS `GET /2/tweets/search/recent` | **FAILED** (`x_search_error`, timeout) | **OK** (when `PRED17_X_BEARER_TOKEN` valid) |
| TCP connect `openrouter.ai:443` | **OK** (direct egress works) | **OK** (bypassed via `NO_PROXY`) |
| TCP connect `generativelanguage.googleapis.com:443` | **OK** (direct egress works) | **OK** (bypassed via `NO_PROXY`) |

## Implication for the Pipeline

- `XSearchTool` is correctly implemented and wired as `x.search` in `ToolRegistry` (authenticating with `PRED17_X_BEARER_TOKEN`).
- If `HTTPS_PROXY` is unset on a firewalled host, `x.search` times out and returns a structured error `ToolEnvelope` (`x_search_error`).
- **Graceful Degradation (HLD §8.3):** `Scout` and `Researcher` degrade cleanly to LLM-only synthesis so the pipeline still produces a full **X post/thread + Nano Banana 3 images + Google Omni 1.2 Flash video** without failing.

## Workaround (ADR-0036)

Configure an egress proxy in `.env` (for example, local Privoxy forwarding over SSH/VPN on `127.0.0.1:8118`) while keeping OpenRouter and Direct Google Gemini API traffic direct:

```dotenv
HTTPS_PROXY=http://127.0.0.1:8118
HTTP_PROXY=http://127.0.0.1:8118
NO_PROXY=localhost,127.0.0.1,openrouter.ai,generativelanguage.googleapis.com
```

Both `XSearchTool` (`httpx` with `trust_env=True`) and `XPublisher` (`tweepy` v2) honor `HTTPS_PROXY` automatically. Alternatively, deploy on a network/VM with direct egress to `api.x.com:443`.

## Verification Command

```bash
# Direct egress check
timeout 8 bash -c 'exec 3<>/dev/tcp/api.x.com/443 && echo "X API direct reachable" || echo "X API direct BLOCKED"'

# Proxy check (when HTTPS_PROXY is running)
curl -I --max-time 8 --proxy http://127.0.0.1:8118 https://api.x.com/2/openapi.json
```
