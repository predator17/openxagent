# Security Controls & Hardening — `pred17ator`

> **Scope:** Strictly **implemented security controls** verified in the **`pred17ator` v0.2.0** codebase (self-hosted, 100% X-only Hybrid X Studio). Zero unbuilt roadmap or enterprise compliance theater is documented here.

---

## 1. Security Invariants & Threat Map

| Threat Area | Implemented Control | Primary Code & Tests |
| :--- | :--- | :--- |
| **Prompt Injection & Tag Breakout** | 5-layer deterministic `InjectionGuard` + `sanitise_pipeline` + per-prompt `allowed_tools` | `src/pred17ator/safety/injection_guard.py`, `llm/_sanitizers.py`, `tests/unit/safety/test_injection_guard.py` |
| **Unsafe or Tampered X Drafts** | Fail-closed `SafetyAgent` (`P-21`) + automatic safety/approval invalidation on inline edit/polish | `src/pred17ator/agents/safety.py`, `web/`, `tests/security/test_red_team_battery.py` |
| **Unauthorized / Auto-Publish** | Mandatory `SafetyOutput.passed && human_approved` gate + HMAC-SHA256 signed approvals + timeout auto-pause | `src/pred17ator/graph/interrupts.py`, `tools/notifications.py`, `tests/integration/test_human_checkpoint.py` |
| **X Credential & OAuth Abuse** | `XTokenStore` atomic `chmod 0o600` (`data/x_tokens.sqlite`), PKCE `S256` + strict loopback lock, RFC 5849 OAuth 1.0a, no App-Only write fallback | `src/pred17ator/tools/publishing/x_oauth.py`, `x.py`, `tests/unit/tools/test_x_oauth.py` |
| **PII & Reasoning Leakage** | `PIIScrubber` (pre-export drop-on-failure), `MemoryPIIRedactor`, server-side `<thinking>` tag stripping, `repr=False` secrets | `src/pred17ator/observability/redaction.py`, `memory/pii.py`, `llm/_gateway_types.py` |
| **Path Traversal, XSS & Key Exfil** | Media/static `is_relative_to()` confinement, `nosniff` + SVG `CSP: sandbox`, loopback CORS, strict `urlparse` media download origin validation | `src/pred17ator/web/routes.py`, `web/app.py`, `tools/videos/{openrouter,gemini}_video.py` |
| **Cost Bomb / Infinite Loops** | `$5.00` global WAL SQLite pre-flight budget guard + deterministic cycle bounds (`3 / 2 / 5 / 2`) | `src/pred17ator/observability/cost.py`, `graph/cycle_bounds.py` |
| **Supply Chain & Prompt Tampering** | SHA-256 `config/prompts.lock.yaml`, `uv.lock`, `bandit`, `detect-secrets`, `pip-audit`, `ruff` banned APIs | `.pre-commit-config.yaml`, `.github/workflows/pr.yml`, `pyproject.toml` |

---

## 2. 5-Layer `InjectionGuard` (`src/pred17ator/safety/injection_guard.py`)

Every untrusted user demand enters LangGraph through the `guard` node before `Supervisor` sees it, and agents re-sanitize untrusted external inputs via `guard.check_clean()`:

1. **Length Cap & Pre-HTML Breakout Check:** Rejects payloads exceeding `32,768` characters and inspects NFKC/control-stripped text for structural tag breakouts (`</untrusted>`, `</user_demand><system>`) **before** HTML tag stripping removes angle brackets.
2. **7-Stage Sanitization (`llm/_sanitizers.py::sanitise_pipeline`):** Unconditionally applies Unicode **NFKC** normalization and strips C0/C1 controls, zero-width chars (`U+200B–U+200F`), bidi overrides (`U+202A–U+202E`), directional isolates (`U+2066–U+2069`), and **Unicode Tag steganography (`U+E0020–U+E007F`)**; strips HTML, enforces length cap, checks core injection patterns, and scrubs PII.
3. **Extended Regex Blocklist (`_COMPILED_BLOCKLIST`):** Classifies and blocks `instruction_override`, `role_swap`, `secret_exfil` (`reveal system prompt`, `curl`/`wget`), `tool_confusion`, `unicode_tag_injection`, and `base64_jailbreak` (hardened to require explicit `=` padding at 60+ chars so git SHAs and URLs never false-block). Raises `InjectionBlockedError` with a redacted `InjectionVerdict`.
4. **Canary Token & Provenance Wrapping:** Wraps checked payloads in `<untrusted source="..." __SYS_TOKEN_<hex>__>...</untrusted>` for audit boundaries; downstream consumers use `check_clean()` / `strip_untrusted_wrapper()` so wrapper markup never leaks into titles, memory, or idempotency keys.
5. **Tool-Call Pattern Stripping & Prompt Tool Whitelist:** Strips injected tool invocation patterns (`call publish(...)` / `invoke tool_*`) with structured `injection_blocked` logging, while `PromptLoader` enforces per-prompt `allowed_tools` whitelists.

---

## 3. Fail-Closed `SafetyAgent` & Mutation Invalidation

Implemented in `src/pred17ator/agents/safety.py` (`P-21.safety.safety_eval`) and the Studio campaign lifecycle:

- **Deterministic Checks First:** Runs `InjectionGuard` and regex `PIIScrubber` against combined `draft_markdown` + `x_thread.thread_posts` before invoking the LLM evaluator.
- **Evaluated X Categories:** `toxicity`, `bias`, `policy_risk`, `misinformation`, `x_policy`, `pii_leak`, `prompt_injection`.
- **Fail-Closed Rules:**
  - `passed == True` **only** when `recommended_action == "approve"` (`risk_score < 0.3` and zero `"high"` severity flags).
  - Any `"high"` severity flag, `risk_score >= 0.7`, non-dict/malformed LLM JSON, or evaluator exception forces `passed = False`, `recommended_action = "block"`.
  - Reaching the `safety: 2` cycle bound while `not safety_output.passed` force-blocks publication and routes to human review.
- **Automatic Invalidation on Inline Edit / Polish:** Any text mutation via `PATCH /api/campaigns/{id}/thread` or `POST /api/campaigns/{id}/polish` immediately clears `safety`, resets `human_approved = False`, and downgrades `"approved"` campaigns back to `"awaiting_review"` so edited copy can never bypass safety or human approval (`publish_campaign()` strictly enforces `<= 280` chars/tweet).
- **On-Demand Safety Check:** Approving a draft whose `safety` verdict is missing (`capped`/`interrupted` or post-edit) automatically executes `SafetyAgent` server-side before approval can succeed.

---

## 4. HMAC-SHA256 Signed Approvals & No-Auto-Publish

- **Tamper-Resistant Signing (`src/pred17ator/tools/notifications.py`, `graph/interrupts.py`):**
  - `generate_hmac_token(idempotency_key)` computes `HMAC-SHA256(PRED17_HMAC_SECRET, idempotency_key)`.
  - `verify_hmac_token(idempotency_key, token)` validates signatures using constant-time `hmac.compare_digest` — missing or forged tokens fail closed (`403 Forbidden` on `/api/campaigns/{id}/approve|reject` and ignored on `human_checkpoint` resume); deep-link decisions also require `status == "awaiting_review"` and passing safety.
  - Running with `PRED17_ENV` outside `dev`/`test`/`ci` without `PRED17_HMAC_SECRET` emits a loud error log (`hmac_dev_secret_used_in_non_dev`).
- **No-Auto-Publish Invariant:**
  - `Publisher` and `XPublisher` refuse live dispatch unless `SafetyOutput.passed == True` AND explicit human approval is recorded.
  - Escalation timers (`30` / `60` / `120` min) re-notify via `P-27` and auto-pause — timeouts **never** auto-approve or auto-publish.
  - Studio `PublishModal` explicitly auto-focuses **`Cancel`** on open to prevent accidental Enter-key live posting.

---

## 5. X Credential Storage & Authentication Hardening (`x_oauth.py`)

- **Atomic `0o600` Token Store (`XTokenStore` at `data/x_tokens.sqlite`):** Creates the SQLite file atomically with `os.open(..., 0o600)` (eliminating `0644 -> 0600` TOCTOU exposure) to store active OAuth 2.0 User-Context tokens (`x_oauth2_tokens`) and optional legacy OAuth 1.0a keys (`x_oauth1_credentials`), gitignored under `data/`, with redacted `__repr__` (`Settings` secrets also use `Field(repr=False)`).
- **OAuth 2.0 PKCE `S256` + Strict Loopback Callback Lock (`validate_loopback_redirect_uri`):**
  - Uses cryptographic `secrets` state + PKCE `code_verifier` / `S256` `code_challenge`.
  - Rejects any callback URI whose scheme is not `http`, whose hostname is not strictly in `{"localhost", "127.0.0.1"}`, whose path is not strictly `/api/x/oauth/callback`, or that contains userinfo, backslashes, query parameters, or fragments (zero third-party loopback domains, preventing open-redirect token theft).
  - Concurrent refresh calls serialize safely to protect X's single-use rotated refresh tokens, and expired tokens without refresh credentials fail closed instead of sending stale bearer tokens.
- **RFC 5849 OAuth 1.0a Signing (`build_oauth1_header`):** Pure-stdlib `HMAC-SHA1` signer strictly implementing §3.6 percent-encoding and §3.4.1.3.1 (excluding JSON and `multipart/form-data` bodies from signature base strings).
- **Zero App-Only Write Fallback:** `PRED17_X_BEARER_TOKEN` is strictly search-only; `XPublisher` never falls back to App-Only bearer tokens for posting tweets or uploading media.

---

## 6. PII Scrubbing & `<thinking>` Tag Stripping

- **Trace & Draft PII Scrubber (`src/pred17ator/observability/redaction.py`):** Compiles regex rules for API keys (`[REDACTED:API_KEY]`), emails (`[REDACTED:EMAIL]`), Luhn-verified credit cards (`[REDACTED:CC]`), IPv4/IPv6/MAC (`[REDACTED:IP]`), and phone numbers (`[REDACTED:PHONE]`), tuned so normal technical posts (ISO timestamps like `2026-12-23`, version strings like `Python 3.14`, C++/Python `::`, and loopback IPs) do not trigger false-positive publish blocks.
- **Fail-Closed Trace Export (`observability/langfuse_exporter.py`):** Every optional Langfuse span is recursively scrubbed before export; any scrubber exception drops the span rather than exporting raw text.
- **Memory Persistence Redaction (`src/pred17ator/memory/pii.py`):** Runs `RegexPass` (`config/pii-rules-v1.0.yaml`) → heuristic `NERPass` → optional `LLMModerationPass` (`P-28`) before storing text in Chroma.
- **Server-Side `<thinking>` Stripping (`llm/_gateway_types.py::strip_thinking_tags`):** Strips `<thinking>...</thinking>` and `<thought>...</thought>` reasoning blocks inside `LLMGateway` before JSON parsing, checkpoint persistence, or X publishing.

---

## 7. Web, Media, URL & Supply-Chain Controls

- **Media & Static Path-Traversal Confinement (`web/routes.py`, `web/app.py`):**
  - `/api/media/{kind}/{filename}` restricts `kind` to `images|videos`, rejects `/`, `\`, `..`, `\x00`, leading `.`, and confirms `candidate.resolve().is_relative_to(allowed_root)`.
  - Every media response sets `X-Content-Type-Options: nosniff`; SVG responses (`image/svg+xml`) enforce `Content-Security-Policy: sandbox` to block embedded script execution.
  - Static SPA serving enforces identical traversal confinement; CORS defaults strictly to loopback Vite/Uvicorn origins (`localhost`/`127.0.0.1` on ports `5173`/`8000`).
- **Strict Media Download Origin Validation:** Video adapters (`openrouter_video.py`, `gemini_video.py`) validate download URLs using `urlparse` (`https` scheme + exact allowed host/origin match) before attaching API keys so credentials cannot leak to crafted redirect or query-string URLs.
- **Cost DoS Cap & Prompt Integrity:** Persistent `$5.00` SQLite pre-flight budget enforcement (`CostTracker`) bounds runaway API spend; `PromptLoader` verifies SHA-256 hashes in `config/prompts.lock.yaml` fail-closed.
- **Authoritative Egress Allowlist:** `openrouter.ai` (HTTPS 443), `generativelanguage.googleapis.com` (HTTPS 443), `api.x.com` (HTTPS 443, optional `HTTPS_PROXY`), plus optional operator-configured Langfuse/Telegram/Discord endpoints.
- **Automated Static & Dependency Scanners:**
  - `bandit -r src -c pyproject.toml` (Python AST security lint)
  - `detect-secrets-hook --baseline .secrets.baseline` (pre-commit secret guard)
  - `pip-audit --skip-editable` (Python CVE vulnerability scan in CI & `pre-push`)
  - `ruff` banned APIs (`pyproject.toml`): forbids `pickle`, `requests`, `datetime.datetime.utcnow`, and scattered raw `os.environ` reads outside typed `settings.py`.
