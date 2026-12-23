# Security Policy

## Supported Versions

Security updates and patches are actively maintained for the following release lines:

| Version | Supported |
| :--- | :---: |
| `0.2.x` | Yes |
| `< 0.2.0` | No |

---

## Reporting a Vulnerability

**Please do not report security vulnerabilities through public GitHub issues, discussions, or pull requests.**

To report a security issue privately, submit a report through **GitHub Security Advisories**:

- **Private Advisory Portal:** <https://github.com/predator17/openxagent/security/advisories/new>

When submitting a report, please include as much of the following as possible so we can reproduce and fix the issue quickly:

1. **Affected component & version** (file path, endpoint, CLI command, or package version).
2. **Step-by-step reproduction instructions** or a minimal proof of concept (PoC).
3. **Impact assessment** (what an attacker can read, modify, spend, or publish, and under what deployment assumptions).
4. **Suggested mitigation or patch** (optional, always welcome).

### Response SLAs

| Milestone | Target SLA |
| :--- | :--- |
| **Initial acknowledgement** | Within **48 hours** |
| **Triage & severity confirmation** | Within **7 days** |
| **Remediation & coordinated disclosure** | Target **30 days** for Critical/High findings (coordinated with reporter; credit provided with your permission) |

---

## Threat Model & Security Scope

`OpenXAgent` (`openxagent`) is a self-hosted, 100% X-only multi-agent AI content studio. Its security architecture is designed around **zero unapproved live posting**, **bounded financial exposure**, and **fail-closed defaults**. For detailed code-level references, see [docs/security.md](docs/security.md).

### In-Scope Security Controls

- **Loopback Default vs. Non-Loopback Auth:** `openxagent serve` binds to `127.0.0.1:8000` by default. Binding `--host` to a non-loopback address fails closed unless `OPENXAGENT_STUDIO_API_TOKEN` is configured (enforcing constant-time `Authorization: Bearer <token>` on `/api/*` and `?token=` / header auth on WebSockets) or `--allow-unauthenticated-lan` is explicitly passed.
- **Browser, WebSocket & CSRF Hardening:**
  - WebSocket streams (`WS /api/campaigns/{id}/stream`) validate the `Origin` header against the CORS allowlist before accepting connections (`1008` policy violation close on mismatch) to prevent Cross-Site WebSocket Hijacking (CSWSH).
  - Mutating HTTP requests (`POST`, `PUT`, `PATCH`, `DELETE`) and `GET /api/x/oauth/start` enforce `Origin` / `Sec-Fetch-Site` checks.
  - ASGI security headers (`X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, strict `Content-Security-Policy` with `frame-ancestors 'none'`, and `Content-Security-Policy: sandbox` on SVG responses) harden the SPA and media endpoints.
  - Frontend external links and OAuth redirects pass through strict `safeExternalUrl` (`http:` / `https:` allowlist) validation.
- **Human-in-the-Loop & HMAC Approval Integrity:**
  - Live X publishing requires both a passing fail-closed `SafetyAgent` verdict and explicit human approval; inline thread edits or AI Polish automatically invalidate prior safety and approval gates.
  - Approval tokens bind `thread_id`, `decision` (`approve`/`reject`), and `idempotency_key` via HMAC-SHA256 verified with `hmac.compare_digest`.
  - Unset `OPENXAGENT_HMAC_SECRET` fails closed (`RuntimeError`) when `OPENXAGENT_ENV` is outside `dev`/`test`/`ci` (dev/test uses an ephemeral per-process secret).
  - Deep-link `GET /api/campaigns/{id}/approve|reject` renders an escaped, script-free HTML confirmation form that submits `POST`, preventing link prefetchers from triggering mutations.
- **SSRF, Filesystem & Code-Execution Defenses:**
  - Remote media downloads pass through `validate_egress_url()` (HTTPS-only, rejects embedded credentials, resolves hostnames via DNS and requires all resolved IPs to be globally routable).
  - Local `reference_image_uris` and `/api/media/{kind}/{filename}` reads are confined via `Path.resolve().is_relative_to()` with a strict media extension allowlist and `Cache-Control: private, no-store`.
  - YAML routing conditions execute in an AST-whitelisted evaluator (zero `eval()`).
  - SVG sanitization uses `defusedxml` allowlist parsing; SMTP email delivery enforces `ssl.create_default_context()`; catalog fetches use `follow_redirects=False`; SQLite and Postgres checkpointers enforce the 53-class strict msgpack allowlist; backup restores enforce member checks, a 50 MB cap, and JSON Schema validation.
- **Credential Hygiene, Spend Cap & Zero Telemetry:**
  - X OAuth tokens are stored in `data/x_tokens.sqlite` created atomically with `0o600` permissions and `PRAGMA journal_mode=MEMORY`.
  - `PIIScrubber` scrubs API keys, bearer tokens, emails, IPs, phones, and Luhn-valid cards before optional trace export (dropping spans on redaction failure).
  - Persistent SQLite `CostTracker` enforces a pre-flight `$5.00` global budget cap.
  - **Zero telemetry:** `OpenXAgent` collects no analytics or usage telemetry; optional Langfuse tracing is strictly opt-in.

### Out of Scope

- Vulnerabilities exclusively inside upstream third-party services (OpenRouter, Google Gemini API, X API) that are not caused or amplified by `OpenXAgent`.
- Issues requiring `--allow-unauthenticated-lan` on an untrusted public network, or local compromise of a developer machine that already has direct read access to `.env` or `data/`.

---

## Public / Non-Loopback Deployment Hardening Checklist

Before exposing `OpenXAgent` beyond `127.0.0.1` (for example behind a reverse proxy or on a private LAN):

- [ ] Set `OPENXAGENT_ENV=production` in `.env`.
- [ ] Generate a strong 32+ byte random `OPENXAGENT_HMAC_SECRET` (e.g., `python3 -c "import secrets; print(secrets.token_hex(32))"`).
- [ ] Generate a strong 32+ byte random `OPENXAGENT_STUDIO_API_TOKEN` and never use `--allow-unauthenticated-lan` on shared or public networks.
- [ ] Terminate TLS (HTTPS/WSS) at a trusted reverse proxy (Caddy, Nginx, Traefik) and keep `openxagent serve` bound to `127.0.0.1`.
- [ ] Restrict local file permissions: `chmod 600 .env data/x_tokens.sqlite` and verify `data/` is never exposed statically.
- [ ] Set explicit `OPENXAGENT_GLOBAL_COST_CAP_USD` and `OPENXAGENT_COST_CAP_USD` limits appropriate for your account.
- [ ] Keep dependencies updated and review `uv run pip-audit --skip-editable` before each deployment.
