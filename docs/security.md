# Security Controls & Hardening — `OpenXAgent`

> **Scope:** Strictly **implemented security controls** verified in the **`OpenXAgent` (`openxagent`) v0.2.0** codebase (self-hosted, 100% X-only Hybrid X Studio). Zero unbuilt roadmap or enterprise compliance theater is documented here. For vulnerability reporting and SLAs, see [SECURITY.md](../SECURITY.md).

---

## 1. Security Invariants & Threat Map

| Threat Area | Implemented Control | Primary Code & Tests |
| :--- | :--- | :--- |
| **Prompt Injection & Tag Breakout** | 5-layer deterministic `InjectionGuard` + `sanitise_pipeline` + per-prompt `allowed_tools` | `src/openxagent/safety/injection_guard.py`, `llm/_sanitizers.py`, `tests/unit/safety/test_injection_guard.py` |
| **Unsafe or Tampered X Drafts** | Fail-closed `SafetyAgent` (`P-21`) + automatic safety/approval invalidation on inline edit/polish | `src/openxagent/agents/safety.py`, `web/`, `tests/security/test_red_team_battery.py` |
| **Unauthorized / Auto-Publish** | Mandatory `SafetyOutput.passed && human_approved` gate + decision- & thread-bound HMAC-SHA256 approvals (`GET` confirm / `POST` execute) + fail-closed prod secret + timeout auto-pause | `src/openxagent/graph/interrupts.py`, `tools/notifications.py`, `web/routes.py`, `tests/integration/test_human_checkpoint.py` |
| **CSWSH, CSRF, Clickjacking & LAN Exposure** | WebSocket `Origin` validation (`1008` close), cross-site `Origin` / `Sec-Fetch-Site` CSRF guard, ASGI security headers & CSP, optional `OPENXAGENT_STUDIO_API_TOKEN` bearer auth (fail-closed on non-loopback `--host`) | `src/openxagent/web/app.py`, `web/routes.py`, `cli.py`, `settings.py` |
| **SSRF & Arbitrary Local File Read** | Shared `validate_egress_url()` (HTTPS-only + DNS global-IP check) + `drafts_dir` confinement for local `reference_image_uris` + `follow_redirects=False` on catalog fetches | `src/openxagent/tools/_url_safety.py`, `tools/{images,videos}/`, `llm/catalog.py` |
| **Rule Execution & Deserialization** | AST-whitelisted YAML routing evaluator (zero `eval()`), 53-class strict msgpack allowlist on SQLite & Postgres checkpointers, bounded/schema-validated tar backup restore | `src/openxagent/agents/_rule_engine.py`, `graph/{checkpointer,postgres_checkpointer}.py`, `memory/backup.py` |
| **X Credential & OAuth Abuse** | `XTokenStore` atomic `chmod 0o600` + `PRAGMA journal_mode=MEMORY` (`data/x_tokens.sqlite`), PKCE `S256` + strict loopback lock, RFC 5849 OAuth 1.0a, no App-Only write fallback, sanitized error responses | `src/openxagent/tools/publishing/x_oauth.py`, `x.py`, `web/routes.py`, `tests/unit/tools/test_x_oauth.py` |
| **PII, Secret & Reasoning Leakage** | Expanded `PIIScrubber` (pre-export drop-on-failure), `MemoryPIIRedactor`, server-side `<thinking>` tag stripping, `repr=False` secrets, SMTP TLS `ssl.create_default_context()` | `src/openxagent/observability/redaction.py`, `config/pii-rules-v1.0.yaml`, `tools/notifications.py`, `llm/_gateway_types.py` |
| **Path Traversal, XSS & Unsafe Links** | Media/static `is_relative_to()` confinement, extension allowlist, `Cache-Control: private, no-store`, `nosniff` + `defusedxml` SVG sanitizer + `CSP: sandbox`, frontend `safeExternalUrl` (`http:`/`https:`) | `src/openxagent/web/routes.py`, `tools/images/llm_image_gen.py`, `frontend/src/utils/urlSafety.ts` |
| **Cost Bomb / Infinite Loops** | `$5.00` global WAL SQLite pre-flight budget guard + deterministic cycle bounds (`3 / 2 / 5 / 2`) | `src/openxagent/observability/cost.py`, `graph/cycle_bounds.py` |
| **Supply Chain & Prompt Tampering** | SHA-256 `config/prompts.lock.yaml`, `uv.lock`, least-privilege CI (`permissions: { contents: read }`), `bandit` (with `B105` enabled), `detect-secrets`, `pip-audit`, `ruff` banned APIs | `.pre-commit-config.yaml`, `.github/workflows/pr.yml`, `pyproject.toml` |

---

## 2. 5-Layer `InjectionGuard` (`src/openxagent/safety/injection_guard.py`)

Every untrusted user demand enters LangGraph through the `guard` node before `Supervisor` sees it, and agents re-sanitize untrusted external inputs via `guard.check_clean()`:

1. **Length Cap & Pre-HTML Breakout Check:** Rejects payloads exceeding `32,768` characters and inspects NFKC/control-stripped text for structural tag breakouts (`</untrusted>`, `</user_demand><system>`) **before** HTML tag stripping removes angle brackets.
2. **7-Stage Sanitization (`llm/_sanitizers.py::sanitise_pipeline`):** Unconditionally applies Unicode **NFKC** normalization and strips C0/C1 controls, zero-width chars (`U+200B–U+200F`), bidi overrides (`U+202A–U+202E`), directional isolates (`U+2066–U+2069`), and **Unicode Tag steganography (`U+E0020–U+E007F`)**; strips HTML, enforces length cap, checks core injection patterns, and scrubs PII.
3. **Extended Regex Blocklist (`_COMPILED_BLOCKLIST`):** Classifies and blocks `instruction_override`, `role_swap`, `secret_exfil` (`reveal system prompt`, `curl`/`wget`), `tool_confusion`, `unicode_tag_injection`, and `base64_jailbreak` (hardened to require explicit `=` padding at 60+ chars so git SHAs and URLs never false-block). Raises `InjectionBlockedError` with a redacted `InjectionVerdict`.
4. **Canary Token & Provenance Wrapping:** Wraps checked payloads in `<untrusted source="..." __SYS_TOKEN_<hex>__>...</untrusted>` for audit boundaries; downstream consumers use `check_clean()` / `strip_untrusted_wrapper()` so wrapper markup never leaks into titles, memory, or idempotency keys.
5. **Tool-Call Pattern Stripping & Prompt Tool Whitelist:** Strips injected tool invocation patterns (`call publish(...)` / `invoke tool_*`) with structured `injection_blocked` logging, while `PromptLoader` enforces per-prompt `allowed_tools` whitelists.

---

## 3. Fail-Closed `SafetyAgent` & Mutation Invalidation

Implemented in `src/openxagent/agents/safety.py` (`P-21.safety.safety_eval`) and the Studio campaign lifecycle:

- **Deterministic Checks First:** Runs `InjectionGuard` and regex `PIIScrubber` against combined `draft_markdown` + `x_thread.thread_posts` before invoking the LLM evaluator.
- **Evaluated X Categories:** `toxicity`, `bias`, `policy_risk`, `misinformation`, `x_policy`, `pii_leak`, `prompt_injection`.
- **Fail-Closed Rules:**
  - `passed == True` **only** when `recommended_action == "approve"` (`risk_score < 0.3` and zero `"high"` severity flags).
  - Any `"high"` severity flag, `risk_score >= 0.7`, non-dict/malformed LLM JSON, or evaluator exception forces `passed = False`, `recommended_action = "block"`.
  - Reaching the `safety: 2` cycle bound while `not safety_output.passed` force-blocks publication and routes to human review.
- **Automatic Invalidation on Inline Edit / Polish:** Any text mutation via `PATCH /api/campaigns/{id}/thread` or `POST /api/campaigns/{id}/polish` immediately clears `safety`, resets `human_approved = False`, and downgrades `"approved"` campaigns back to `"awaiting_review"` so edited copy can never bypass safety or human approval (`publish_campaign()` strictly enforces `<= 280` chars/tweet).
- **On-Demand Safety Check:** Approving a draft whose `safety` verdict is missing (`capped`/`interrupted` or post-edit) automatically executes `SafetyAgent` server-side before approval can succeed.

---

## 4. Decision-Bound HMAC Approvals, SMTP TLS & No-Auto-Publish

- **Tamper-Resistant, Decision-Bound Signing (`src/openxagent/tools/notifications.py`, `graph/interrupts.py`, `web/routes.py`):**
  - `generate_hmac_token(idempotency_key, *, thread_id="", decision="")` binds `thread_id`, `decision` (`approve` / `reject`), and `idempotency_key` into the HMAC-SHA256 payload so a `reject` link token can **never** be replayed against `/approve` or another campaign.
  - `verify_hmac_token(...)` validates signatures using constant-time `hmac.compare_digest`; missing or forged tokens fail closed (`403 Forbidden`).
  - **Fail-Closed Production Secret:** When `OPENXAGENT_HMAC_SECRET` (or legacy `PRED17_HMAC_SECRET` fallback) is unset, `OPENXAGENT_ENV` outside `{"dev", "test", "ci", ""}` raises `RuntimeError` immediately (zero hardcoded fallback string). In `dev`/`test`/`ci`, a process-local ephemeral `secrets.token_hex(32)` is generated automatically.
  - **Prefetch-Safe `GET` Confirmation / `POST` Execution:** `GET /api/campaigns/{id}/approve` and `GET /api/campaigns/{id}/reject` validate the HMAC token and render an HTML-escaped, zero-script confirmation form that submits `POST /api/campaigns/{id}/approve|reject` — preventing email, Slack, or Telegram link prefetchers from accidentally approving a live X post.
- **SMTP TLS Certificate & Hostname Verification (`tools/notifications.py`):** `EmailAdapter` passes `context=ssl.create_default_context()` to both `smtplib.SMTP_SSL` and `smtp.starttls()`, enforcing strict certificate and hostname verification on outbound approval emails.
- **No-Auto-Publish Invariant:**
  - `Publisher` and `XPublisher` refuse live dispatch unless `SafetyOutput.passed == True` AND explicit human approval is recorded.
  - Escalation timers (`30` / `60` / `120` min) re-notify via `P-27` and auto-pause — timeouts **never** auto-approve or auto-publish.
  - Studio `PublishModal` explicitly auto-focuses **`Cancel`** on open to prevent accidental Enter-key live posting.

---

## 5. X Credential Storage & Authentication Hardening (`x_oauth.py`)

- **Atomic `0o600` Token Store with In-Memory Journal (`XTokenStore` at `data/x_tokens.sqlite`):**
  - Creates the SQLite file atomically with `os.open(..., 0o600)` (eliminating `0644 -> 0600` TOCTOU exposure) and configures `PRAGMA journal_mode=MEMORY` so SQLite never creates transient on-disk rollback journal files under the process umask.
  - Stores active OAuth 2.0 User-Context tokens (`x_oauth2_tokens`) and optional legacy OAuth 1.0a keys (`x_oauth1_credentials`), gitignored under `data/`, with redacted `__repr__` (`Settings` secrets also use `Field(repr=False)`).
- **OAuth 2.0 PKCE `S256` + Strict Loopback Callback Lock (`validate_loopback_redirect_uri`):**
  - Uses cryptographic `secrets` state + PKCE `code_verifier` / `S256` `code_challenge`.
  - Rejects any callback URI whose scheme is not `http`, whose hostname is not strictly in `{"localhost", "127.0.0.1"}`, whose path is not strictly `/api/x/oauth/callback`, or that contains userinfo, backslashes, query parameters, or fragments (preventing open-redirect token theft).
  - Concurrent refresh calls serialize safely to protect X's single-use rotated refresh tokens, and expired tokens without refresh credentials fail closed instead of sending stale bearer tokens.
- **RFC 5849 OAuth 1.0a Signing (`build_oauth1_header`):** Pure-stdlib `HMAC-SHA1` signer strictly implementing §3.6 percent-encoding and §3.4.1.3.1 (excluding JSON and `multipart/form-data` bodies from signature base strings).
- **Zero App-Only Write Fallback & Sanitized Error Reflection:** `OPENXAGENT_X_BEARER_TOKEN` is strictly search-only; `XPublisher` never falls back to App-Only bearer tokens for posting tweets or uploading media. Unexpected internal exceptions in `x_oauth_callback` and `_raise_http` are logged server-side and sanitized into generic client messages (preserving explicit domain errors).

---

## 6. PII Scrubbing & `<thinking>` Tag Stripping

- **Expanded Secret & PII Scrubber (`src/openxagent/observability/redaction.py`, `config/pii-rules-v1.0.yaml`):** Compiles regex rules for API keys and tokens (`[REDACTED:API_KEY]`, covering OpenRouter/OpenAI `sk-`, Google Gemini `AIzaSy...`, X Bearer `AAAAAAAA...`, GitHub `ghp_`/`gho_`/`github_pat_`, AWS `AKIA...`, Langfuse `sk-lf-`/`pk-lf-`, and `Bearer <token>`), emails (`[REDACTED:EMAIL]`), Luhn-verified credit cards (`[REDACTED:CC]`), IPv4/IPv6/MAC (`[REDACTED:IP]`), and phone numbers (`[REDACTED:PHONE]`), tuned so normal technical posts (ISO dates, Python versions, `::`, loopback IPs) do not trigger false-positive publish blocks.
- **Fail-Closed Trace Export (`observability/langfuse_exporter.py`):** Every optional Langfuse span is recursively scrubbed before export; any scrubber exception drops the span rather than exporting raw text.
- **Memory Persistence Redaction (`src/openxagent/memory/pii.py`):** Runs `RegexPass` (`config/pii-rules-v1.0.yaml`) → heuristic `NERPass` → optional `LLMModerationPass` (`P-28`) before storing text in Chroma.
- **Server-Side `<thinking>` Stripping (`llm/_gateway_types.py::strip_thinking_tags`):** Strips `<thinking>...</thinking>` and `<thought>...</thought>` reasoning blocks inside `LLMGateway` before JSON parsing, checkpoint persistence, or X publishing.

---

## 7. Web, Network, Execution, Media & Supply-Chain Controls

- **CSWSH WebSocket `Origin` Validation (`web/routes.py`):** `stream_campaign` validates `websocket.headers.get("origin")` against configured `cors_origins` **before** calling `websocket.accept()`, closing untrusted cross-origin handshakes with code `1008` (Policy Violation) while permitting non-browser clients without an `Origin` header.
- **ASGI Security Headers & Cross-Site `Origin` CSRF Guard (`web/app.py`):**
  - Every HTTP response includes `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, and a strict `Content-Security-Policy` (`default-src 'self'; script-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; ...`) without overriding the stricter `Content-Security-Policy: sandbox` on SVG media.
  - Mutating HTTP requests (`POST`, `PUT`, `PATCH`, `DELETE`) carrying an untrusted `Origin` header return `403 Forbidden`, and `GET /api/x/oauth/start` enforces `Origin` / `Sec-Fetch-Site` validation.
- **Optional `OPENXAGENT_STUDIO_API_TOKEN` Bearer Auth (`settings.py`, `web/app.py`, `cli.py`):**
  - When `OPENXAGENT_STUDIO_API_TOKEN` (or legacy `PRED17_STUDIO_API_TOKEN` fallback) is set, `/api/*` requires `Authorization: Bearer <token>` (verified with `hmac.compare_digest`), and WebSockets require `?token=<token>` or `Authorization` header (exempting `/api/health`, `/api/x/oauth/callback`, and HMAC-authenticated `/api/campaigns/{id}/approve|reject`).
  - `openxagent serve --host <addr>` fails closed whenever `<addr>` is non-loopback and `OPENXAGENT_STUDIO_API_TOKEN` is unset (unless `--allow-unauthenticated-lan` is explicitly passed).
- **SSRF Egress Guard & Local Reference Image Confinement (`tools/_url_safety.py`, `tools/{images,videos}/`, `llm/catalog.py`):**
  - `validate_egress_url()` enforces `https://` only, rejects embedded credentials, resolves hostnames via `socket.getaddrinfo()`, and requires every resolved IP to satisfy `ip.is_global` (blocking loopback, RFC 1918, link-local, and cloud metadata `169.254.169.254`) before remote media downloads in OpenRouter and Gemini adapters.
  - Local `reference_image_uris` passed to image adapters are strictly confined inside `drafts_dir` via `Path.resolve().is_relative_to()`.
  - `ModelCatalogService` (`llm/catalog.py`) sets `follow_redirects=False` so provider API headers (`x-goog-api-key`) cannot leak across cross-origin redirects.
- **AST-Safe Routing Engine (`agents/_rule_engine.py`):** Replaces Python `eval()` with a strict `ast.parse(..., mode="eval")` evaluator permitting only `BoolOp`, `Compare`, `UnaryOp(Not)`, `Name`, and `Constant` nodes (zero attribute access, subscripts, or function calls).
- **Media Confinement, Extension Allowlist & `defusedxml` SVG Sanitizer (`web/routes.py`, `tools/images/llm_image_gen.py`):**
  - `/api/media/{kind}/{filename}` restricts `kind` to `images|videos`, rejects `/`, `\`, `..`, `\x00`, and leading `.`, enforces `candidate.resolve().is_relative_to(allowed_root)`, allowlists extensions `{.png, .webp, .jpg, .jpeg, .svg, .mp4, .webm}`, and serves `X-Content-Type-Options: nosniff` + `Cache-Control: private, no-store` (+ `Content-Security-Policy: sandbox` on SVG).
  - `sanitize_svg()` parses SVG payloads with `defusedxml` against a strict element/attribute allowlist, stripping `<script>`, `<foreignObject>`, `<animate>`, event handlers, and non-safe `href` schemes.
- **Frontend External URL Validation (`frontend/src/utils/urlSafety.ts`):** `safeExternalUrl()` parses URLs via `new URL()` and permits only `https:` or `http:` schemes before rendering external `<a href>` links (`AnglePicker`, `CompanionRail`, `TopBar`) or navigating to OAuth authorize URLs (`XConnectModal`).
- **Safe Deserialization & Backup Restore (`graph/postgres_checkpointer.py`, `memory/backup.py`):**
  - Both SQLite (`AsyncSqliteSaver`) and Postgres (`PostgresSaver` / `AsyncPostgresSaver`) wire `serde=build_checkpoint_serializer()` enforcing the 53-class strict msgpack allowlist (preserving backwards-compatible deserialization of legacy `pred17ator.models.*` checkpoints).
  - `restore_snapshot()` validates `member.isfile()` and exact `data.json` member names, enforces a 50 MB decompression limit to block tar/gzip bombs, and runs `_validate_export(data)` against `memory_export.schema.json`.
- **Authoritative Egress Allowlist & Supply-Chain Scanners:**
  - Egress endpoints: `openrouter.ai` (HTTPS 443), `generativelanguage.googleapis.com` (HTTPS 443), `api.x.com` (HTTPS 443, optional `HTTPS_PROXY`), plus optional operator-configured Langfuse/Telegram/Discord/SMTP endpoints.
  - Automated CI & pre-commit checks: top-level `permissions: { contents: read }` in `.github/workflows/pr.yml`, `bandit -r src -c pyproject.toml` (with `B105` enabled), `detect-secrets-hook --baseline .secrets.baseline`, `pip-audit --skip-editable`, and `ruff` banned APIs (`pickle`, `requests`, `datetime.datetime.utcnow`, raw `os.environ` outside `settings.py`).
