<!-- Doc version: 2.0 · Last updated: 2026-12-22 · Status: Living (X-Only, Dual-Provider, Self-Hosted) · Owner: Security Lead / Architect · Source of truth: PRD v2.0 + HLD v2.0 + Pipeline Spec v2.0 + Feature Spec v2.0 + UI Spec v2.0 + Standards v2.0 + Contract Spec v2.0 + Prompt Catalog v2.0 + Test Plan v2.0 + ADRs v2.0 + Runbook v2.0 -->
<!-- v2.0 changelog: Reconciled with 100% X-only scope (removed obsolete multi-platform moderation, removed dropped NLP dependencies, removed legacy vendor domains); updated egress allowlist to openrouter.ai, generativelanguage.googleapis.com, and api.x.com (with optional HTTPS_PROXY); updated budget DoS guard to $5.00 SQLite ledger; added server-side <thinking> stripping, HMAC-SHA256 callbacks, and FastAPI media path-traversal + SVG CSP sandbox protections; cleanly separated Implemented Security Controls from Future Phase-3 Enterprise Targets (Not Yet Implemented). -->
# Security & Compliance Specification — pred17ator

> **Scope.** Document **#12** of the project inventory. The authoritative specification of security controls, threat model, egress allowlist, prompt-injection defense, content safety, PII redaction, and compliance roadmap for **pred17ator v0.2.0** (100% X-only Hybrid X Studio on Python `3.14.11`).
>
> **Reality vs. Roadmap Discipline.** This document explicitly separates:
> - **Implemented Controls (Live in Repository):** controls enforced by code, configuration, and automated tests today.
> - **Future Phase-3 Enterprise Targets (Not Yet Implemented):** multi-tenant enterprise controls (OIDC/TOTP/RS256 JWT, SOPS+`age`, `/dsr/*` GDPR endpoints, hash-chained `audit-svc`, service-mesh mTLS) documented solely as future hardening blueprints.
>
> **Fidelity rule.** On conflict: **PRD > HLD > Pipeline Spec > Feature Spec > Contract Spec > Prompt Catalog > Test Plan > ADRs > Runbook > this document**.
>
> **Hard security invariants (implemented today).**
> 1. **No-auto-publish:** `Publisher` NEVER dispatches a live X post unless `SafetyOutput.passed == True` AND explicit human approval is recorded; timeouts (30 / 60 / 120 min) auto-pause and never auto-approve.
> 2. **Pre-Supervisor prompt-injection defense:** untrusted inputs traverse 5-layer `InjectionGuard` + 7-stage `sanitise_pipeline` + `P-30.guardrails.injection_check`.
> 3. **Fail-closed SHA-256 prompt pinning:** all 17 YAML prompts in `prompts/v1.0/` MUST match `config/prompts.lock.yaml` versions and SHA-256 digests.
> 4. **Pre-export PII redaction:** `PIIScrubber` scrubs every Langfuse span before export and drops the span on redaction failure; `MemoryPIIRedactor` scrubs persistent memory writes.
> 5. **Iron-clad `$5.00` global budget guard:** `CostTracker` (`cost_ledger.sqlite`, WAL) pre-flight blocks paid outbound API calls before breaching `$5.00`.
> 6. **Zero committed secrets:** `.env` is gitignored; `detect-secrets` gates every commit; `Settings` credentials use `repr=False` and never enter rendered prompts.
> 7. **Server-side `<thinking>` stripping:** reasoning traces generated under `"max"` Thinking Level are stripped in `LLMGateway` before JSON parsing, state storage, or X publishing.

---

### 1. Document Map & Reading Order

| § | Section | Question Answered |
|---|---------|-------------------|
| 2 | Security Principles & Threat Model (STRIDE + OWASP LLM Top 10) | "What threats are in scope and what principles govern defenses?" |
| 3 | Data Classification & Local Asset Inventory | "What data lives on disk and how sensitive is it?" |
| 4 | Trust Boundaries & Authoritative Egress Allowlist | "What external hosts may pred17ator contact?" |
| 5 | Implemented Control 1 — 5-Layer `InjectionGuard` & Sanitizer | "How are prompt injections and Unicode-Tag attacks blocked?" |
| 6 | Implemented Control 2 — Fail-Closed X Content Safety Gate | "How does `SafetyAgent` (`P-21`) prevent unsafe X posts?" |
| 7 | Implemented Control 3 — PII Redaction (Trace + Memory) | "How is PII scrubbed before Langfuse export and Chroma storage?" |
| 8 | Implemented Control 4 — HMAC-SHA256 Checkpoints & No-Auto-Publish | "How are approval links and live X publishing protected?" |
| 9 | Implemented Control 5 — FastAPI Web, Media Traversal & CSP Sandbox | "How are `/api/media/*`, static assets, and CORS secured?" |
| 10 | Implemented Control 6 — Secrets Hygiene, Prompt Pinning & `<thinking>` Stripping | "How are API keys, prompts, and reasoning traces protected?" |
| 11 | Implemented Control 7 — Cost DoS Guard (`$5.00` SQLite Cap) & Cycle Bounds | "How are runaway token/cost bombs prevented?" |
| 12 | Implemented Control 8 — Static, Supply-Chain & CI Security Gates | "What automated security scans run on every commit and PR?" |
| 13 | Data Residency & Third-Party Provider Boundaries | "Where does data live vs. what traverses LLM/X APIs?" |
| 14 | Vulnerability Management & Incident Response (Self-Hosted) | "How are CVEs and suspected key leaks handled?" |
| 15 | Future Phase-3 Enterprise Targets (Not Yet Implemented) | "Which enterprise controls are deferred beyond self-hosted v0.2.0?" |
| 16 | Traceability Matrix (Threat ↔ Implemented Control ↔ Verification) | "Which code file and test proves each control?" |

---

### 2. Security Principles & Threat Model

#### 2.1 Core principles
1. **Fail Closed:** Safety gate errors, missing prompt lockfile digests, invalid HMAC signatures, or PII redaction failures halt or drop rather than silently passing.
2. **Defense in Depth:** Prompt injection is countered by 5 independent layers; publishing requires Safety + Human Approval + Dry-Run/Live confirmation; cost abuse is bounded by cycle limits + SQLite `$5.00` pre-flight blocking.
3. **Least Privilege & Minimal Surface:** 100% X-only scope eliminates unnecessary platform SDKs, third-party bots, and heavyweight local NLP packages; FastAPI binds to `127.0.0.1:8000` by default.
4. **Privacy by Construction:** All durable state (`checkpoints.sqlite`, `campaigns.sqlite`, `cost_ledger.sqlite`, `chroma_data/`, `drafts/`) remains on operator-controlled local storage; Langfuse tracing is optional, 10%-sampled, and pre-scrubbed.

#### 2.2 OWASP LLM Top 10 & STRIDE threat coverage (Implemented)

| Risk / STRIDE | Concrete Threat | Implemented Control | Verification |
|---------------|-----------------|---------------------|--------------|
| **LLM01 Prompt Injection** (`T` / `E`) | Malicious user input or poisoned X search results overriding system instructions or smuggling Unicode Tags (`U+E0020–E007F`) | 5-layer `InjectionGuard` + 7-stage `sanitise_pipeline` + `P-30` classifier + XML data boundaries | `tests/unit/safety/test_injection_guard.py`, `tests/security/test_red_team_battery.py` |
| **LLM02 Insecure Output Handling** (`T`) | Malformed JSON, leaked `<thinking>` reasoning, or XSS via fallback SVG assets | Server-side `<thinking>` stripping in `LLMGateway`, Pydantic `StrictModel` validation, `X-Content-Type-Options: nosniff`, `Content-Security-Policy: sandbox` on SVG | `tests/unit/llm/`, `tests/unit/web/test_web_api.py` |
| **LLM04 Model DoS / Cost Bomb** (`D`) | Infinite revision loops or expensive video/thinking loops draining API balance | Deterministic cycle bounds (`3 / 2 / 5 / 2`) + persistent SQLite `$5.00` global pre-flight budget guard | `tests/unit/graph/test_cycle_bounds.py`, `tests/integration/test_cost_cap_flow.py` |
| **LLM05 Supply Chain** (`T`) | Vulnerable Python wheel, tampered prompt YAML, unsafe deserialization | `uv.lock` pinned deps, `pip-audit`, `bandit`, `ruff` banned APIs (`pickle`, `requests`), SHA-256 `config/prompts.lock.yaml` | `.github/workflows/pr.yml`, `pred17ator doctor` |
| **LLM06 Sensitive Info Disclosure** (`I`) | API keys or user PII leaking into Langfuse traces, logs, Chroma, or X drafts | `Settings` `repr=False`, `detect-secrets`, `PIIScrubber` pre-export, `MemoryPIIRedactor` (`RegexPass` + `NERPass` + `P-28`), `P-21` `pii_leak` flag | `tests/unit/observability/test_redaction.py`, `tests/unit/memory/test_pii.py` |
| **LLM07 Insecure Tool Design** (`E`) | Agent invoking unauthorized tool or duplicate side-effect publish on retry | Per-prompt `allowed_tools` whitelist in `PromptLoader`, tool registry isolation, deterministic idempotency keys | `tests/unit/llm/test_prompts.py`, `tests/unit/tools/test_idempotency.py` |
| **LLM08 Excessive Agency** (`E` / `R`) | Auto-publishing unapproved content or modifying `iteration_count` out of band | Single-writer Supervisor, fail-closed X Safety gate, mandatory Human Checkpoint with HMAC-SHA256 verification, no-auto-publish timeout | `tests/integration/test_human_timeout.py`, `tests/integration/test_publisher_flow.py` |
| **Path Traversal / Spoofing** (`S` / `I`) | Crafted `/api/media/..` request or forged `/approve` link | Strict filename & `is_relative_to()` path confinement + HMAC-SHA256 signature verification (`403 Forbidden` on tamper) | `tests/unit/web/test_web_api.py` |

---

### 3. Data Classification & Local Asset Inventory

| Class | Assets | Storage Location | Handling Rules |
|-------|--------|------------------|----------------|
| **C0 — Public** | Published X posts/threads, `README.md`, public docs | X platform / Git repo | No secrecy requirement. |
| **C1 — Internal** | `cost_ledger.sqlite`, `checkpoints.sqlite`, `campaigns.sqlite`, redacted Langfuse traces, `config/prompts.lock.yaml` | Local host / K8s PVC `/data` (gitignored except lockfile) | Backed up locally; PII scrubbed before any external trace export. |
| **C2 — Confidential** | Unpublished X drafts, `drafts/{images,videos}/`, `chroma_data/` embeddings | Local host (gitignored) | Path-confined media serving; excluded from Git. |
| **C3 — Secret** | `PRED17_OPENROUTER_API_KEY`, `PRED17_GEMINI_API_KEY`, `PRED17_X_BEARER_TOKEN`, X OAuth 1.0a keys, `PRED17_HMAC_SECRET`, Langfuse/webhook keys | Local `.env` (`chmod 600`, gitignored) or K8s Secret (`pred17ator-secrets`) | `repr=False` in `Settings`; never committed, never rendered in prompts, scanned by `detect-secrets`. <!-- pragma: allowlist secret --> |
| **C4 — Regulated PII** | Emails, phone numbers, IPs, credit cards, personal identifiers in user feedback | Transient in memory only | Redacted by `MemoryPIIRedactor` before Chroma persistence and by `PIIScrubber` before Langfuse export. |

---

### 4. Trust Boundaries & Authoritative Egress Allowlist

```mermaid
flowchart LR
    subgraph Local["Local Operator Host / Pod (:8000)"]
        SPA["React 19 Studio SPA"] <-->|"127.0.0.1 HTTP/WS"| API["FastAPI + LangGraph"]
        API --> IG["5-Layer InjectionGuard"]
        API --> COST["CostTracker ($5.00 WAL)"]
        API --> DB[("SQLite WAL + Chroma")]
    end
    subgraph Egress["Authoritative Outbound Egress (HTTPS 443)"]
        OR["openrouter.ai<br/>OpenRouter Gateway"]
        GEM["generativelanguage.googleapis.com<br/>Direct Google Gemini API"]
        XAPI["api.x.com<br/>X API v2 (optional HTTPS_PROXY)"]
        OPT["Optional: Self-hosted Langfuse<br/>Telegram / Discord Webhooks"]
    end
    API --> OR
    API --> GEM
    API --> XAPI
    API -.->|"PII-scrubbed / P-27"| OPT
```

#### 4.1 Authoritative outbound egress allowlist

| Destination Host | Protocol / Port | Purpose | Component |
|------------------|-----------------|---------|-----------|
| **`openrouter.ai`** | HTTPS / 443 | OpenRouter LLM inference (`google/gemini-4-neon`), Nano Banana 3 images, Google Gemini Omni 1.2 Flash video, dynamic model catalog (`/api/v1/models`, `/images/models`, `/videos/models`) | `LLMGateway`, `ModelCatalogService`, `OpenRouterImageAdapter`, `OpenRouterVideoAdapter` |
| **`generativelanguage.googleapis.com`** | HTTPS / 443 | Direct Google Gemini API reasoning (`gemini-4-neon`), Nano Banana 3 images (`generateContent`), Omni 1.2 Flash video (`POST /v1beta/interactions` + URI download), live model catalog (`/v1beta/models`) | `LLMGateway`, `ModelCatalogService`, `GeminiImageAdapter`, `GeminiVideoAdapter` |
| **`api.x.com`** | HTTPS / 443 | X API v2 trend/research search (`XSearchTool`) & approved live X publishing (`XPublisher`); supports optional `HTTPS_PROXY=http://127.0.0.1:8118` with `NO_PROXY=openrouter.ai,generativelanguage.googleapis.com` (ADR-0036) | `XSearchTool`, `XPublisher` |
| `api.telegram.org` / `discord.com` *(optional)* | HTTPS / 443 | Human checkpoint `P-27` notifications over `httpx` (only when token/webhook configured) | `src/pred17ator/tools/notifications.py` |
| `PRED17_LANGFUSE_HOST` *(optional)* | HTTP/HTTPS | Self-hosted Langfuse PII-scrubbed traces (only when `[obs]` installed and `LANGFUSE_PUBLIC_KEY` set) | `LangfuseExporter` |

No other LLM vendors, external publishing platforms, or HuggingFace runtime downloads are contacted in default operation (Chroma uses the offline deterministic 384-d embedder per ADR-0037).

---

### 5. Implemented Control 1 — 5-Layer `InjectionGuard` & Sanitizer

Implemented in `src/pred17ator/safety/injection_guard.py`, `src/pred17ator/llm/_sanitizers.py`, and `prompts/v1.0/guardrails/injection_check.yaml`:

1. **Layer 1 — Provenance Tagging:** Wraps untrusted text inside `<untrusted>...</untrusted>` XML boundaries so prompts separate instructions from data.
2. **Layer 2 — 7-Stage Sanitization (`sanitise_pipeline`):** Unconditionally applies Unicode **NFKC** normalization and strips C0/C1 controls, zero-width characters (`U+200B–U+200F`), bidi overrides (`U+202A–U+202E`), directional isolates (`U+2066–U+2069`), and **Unicode Tag steganography (`U+E0020–U+E007F`, AT-085)**; optionally strips HTML tags, enforces the `32,768`-char length cap, checks the injection blocklist, and redacts email/phone PII.
3. **Layer 3 — Extended Regex Blocklist (`_BLOCKLIST_PATTERNS`):** Classifies `instruction_override`, `role_swap`, `secret_exfil`, `tool_confusion`, `unicode_tag_injection`, and `base64_jailbreak`, raising `InjectionBlockedError` on critical matches.
4. **Layer 4 — Canary Token Framing & Tool-Call Pattern Stripping:** Generates `__SYS_TOKEN_<nonce>__` tokens via `secrets` and strips injected tool-call payloads (EC-05a), logging structured events via `structlog`.
5. **Layer 5 — `P-30.guardrails.injection_check` + `allowed_tools` Whitelist:** Classifies ambiguous payloads into `InjectionVerdict`; `PromptLoader.render()` rejects any tool invocation outside the prompt's `allowed_tools` whitelist.

---

### 6. Implemented Control 2 — Fail-Closed X Content Safety Gate

Implemented in `src/pred17ator/agents/safety.py`, `src/pred17ator/models/safety.py`, and `prompts/v1.0/safety/safety_eval.yaml` (`P-21`):

- **Evaluated X categories:** `toxicity`, `bias`, `policy_risk`, `misinformation`, `x_policy`, `pii_leak`, `prompt_injection`.
- **Fail-closed semantics:**
  - `recommended_action == "approve"` ONLY when `risk_score < 0.3` and zero `"high"` severity flags exist.
  - `passed` is `True` ONLY when `recommended_action == "approve"`.
  - Any `0.3 <= risk_score < 0.7` requests revision (bounded by `safety: 2` in `config/cycle-policy-v1.0.yaml`; hitting the bound force-converts to `"block"`).
  - Any `risk_score >= 0.7`, any `"high"` flag, or safety-evaluator failure blocks publication and routes to Human Checkpoint.

---

### 7. Implemented Control 3 — PII Redaction (Trace + Memory)

`pred17ator` enforces PII redaction across two clean layers with **zero external heavy NLP dependency** (lightweight pure-Python regex/heuristics + LLM pass):

1. **Observability Trace Layer — `PIIScrubber` (`src/pred17ator/observability/redaction.py`):**
   - Compiled regex rules with deterministic redaction tokens:
     - API keys (`sk-...`, `key-...`, `api-key-...`) → `[REDACTED:API_KEY]`
     - Emails → `[REDACTED:EMAIL]`
     - Credit cards (Luhn-checksum validated) → `[REDACTED:CC]`
     - IPv4 (version-number guarded), IPv6 (C++/Python `::` guarded), MAC addresses → `[REDACTED:IP]`
     - Phone numbers (country-code/separator guarded) → `[REDACTED:PHONE]`
   - Integrated into `LangfuseExporter.trace()` (`src/pred17ator/observability/langfuse_exporter.py`), recursively scrubbing span names, tags, and kwargs. If scrubbing raises any exception, `LangfuseExporter` logs `RedactionFailed` and **drops the span** rather than exporting unredacted data.
   - Deterministic 10% production sampling (`int(sha256(thread_id), 16) % 10 == 0`), overridden to 100% for `ERROR`/`WARN`, `safety_blocked=True`, and `env="eval"`.
2. **Memory Persistence Layer — `MemoryPIIRedactor` (`src/pred17ator/memory/pii.py`, re-exported via `src/pred17ator/safety/pii.py`):**
   - Multi-pass pipeline: deterministic `RegexPass` (configured by `config/pii-rules-v1.0.yaml`) → lightweight pattern/heuristic `NERPass` → optional `LLMModerationPass` (`P-28.memory.pii_redact`) returning redacted text and span audit entries before Chroma writes.

---

### 8. Implemented Control 4 — HMAC-SHA256 Checkpoints & No-Auto-Publish

- **HMAC-SHA256 signed action links (`src/pred17ator/graph/interrupts.py`, `web/manager.py`, `web/routes.py`):**
  - `GET /api/campaigns/{thread_id}/approve?key=...&token=...` and `/reject?key=...&token=...` verify an HMAC-SHA256 signature derived from `PRED17_HMAC_SECRET` over the thread ID, action, and checkpoint idempotency key.
  - Any tampered or replayed signature raises `HmacVerificationError` → HTTP `403 Forbidden`.
  - Setting `PRED17_ENV=production` requires an explicit `PRED17_HMAC_SECRET` (loud dev-fallback warning in `dev` mode).
- **No-auto-publish invariant:**
  - `Publisher` refuses live X dispatch unless `SafetyOutput.passed == True` AND explicit human approval is recorded.
  - Human checkpoint timeouts (`30` / `60` / `120` min) re-notify via `P-27` and auto-pause the graph — silence NEVER triggers publishing.

---

### 9. Implemented Control 5 — FastAPI Web, Media Traversal & CSP Sandbox

Implemented in `src/pred17ator/web/app.py` and `src/pred17ator/web/routes.py`:

- **Strict media path confinement (`_resolve_safe_media_path`):**
  - Restricts `kind` strictly to `images` or `videos` under `drafts/`.
  - Rejects empty names, `/`, `\`, `..`, NUL (`\x00`), leading `.`, `Path(filename).name != filename`, and any resolved path failing `candidate.is_relative_to(allowed_root)` (HTTP `400 Bad Request`).
- **Static SPA path confinement (`_resolve_static_asset`):**
  - Blocks `..`, `\`, `\x00`, and symlink/directory escapes outside `src/pred17ator/web/static/`.
- **Response security headers on `/api/media/*`:**
  - `X-Content-Type-Options: nosniff` on all media responses.
  - `Content-Security-Policy: sandbox` on `image/svg+xml` responses (blocks script execution inside fallback SVGs).
  - Bounded `64 KiB` chunk streaming and strict HTTP `Range` parsing (`416 Range Not Satisfiable` on malformed ranges).
- **CORS allowlist:** Restricted by default to loopback Vite and Uvicorn origins (`http://localhost:5173`, `http://127.0.0.1:5173`, `http://localhost:8000`, `http://127.0.0.1:8000`).

---

### 10. Implemented Control 6 — Secrets Hygiene, Prompt Pinning & `<thinking>` Stripping

- **Credential isolation (`src/pred17ator/settings.py`):**
  - `openrouter_api_key`, `gemini_api_key`, `x_bearer_token`, and `hmac_secret` are declared with `Field(default="", repr=False)` so object repr/logging never dumps secrets.
  - `.env` and `.env.*` (except `.env.example`) are gitignored; `detect-secrets-hook --baseline .secrets.baseline` runs on every commit.
  - Secrets are injected exclusively into HTTP client headers (`Authorization: Bearer ...` or `x-goog-api-key`) at outbound request time — never passed into `PromptLoader.render()`.
- **SHA-256 Prompt Pinning (`config/prompts.lock.yaml`):**
  - All 17 prompt YAMLs are pinned by version and `sha256:<hex>` digest; `PromptLoader` fails closed with `PromptNotPinnedError` on any unauthorized modification.
- **Server-Side `<thinking>` Stripping (`src/pred17ator/llm/gateway.py`):**
  - When `"max"` Thinking Level is active on OpenRouter or Direct Google Gemini API, any `<thinking>...</thinking>` or `<thought>...</thought>` tags are stripped server-side before downstream agents, state persistence, or X posts ever see the payload.

---

### 11. Implemented Control 7 — Cost DoS Guard (`$5.00` SQLite Cap) & Cycle Bounds

- **Persistent SQLite `$5.00` budget guard (`src/pred17ator/observability/cost.py`):**
  - `CostTracker` records every LLM/image/video call to `cost_ledger.sqlite` (WAL mode) under a thread lock.
  - `check_budget(thread_id, estimated_usd)` runs pre-flight before every outbound paid API call, raising `BudgetExceededError` (HTTP `402 Payment Required`) if either the per-thread or global `$5.00` cap would be exceeded.
  - Rejects negative, `NaN`, or infinite cost values (`ValueError`) and prevents stale env vars from silently raising the `$5.00` global ceiling.
- **Deterministic cycle bounds (`config/cycle-policy-v1.0.yaml`):**
  - Hard limits `editor_critic: 3`, `researcher: 2`, `human_editor: 5`, `safety: 2`, enforced by the single-writer Supervisor to stop infinite LLM loops.

---

### 12. Implemented Control 8 — Static, Supply-Chain & CI Security Gates

Enforced automatically in `.github/workflows/pr.yml` and `.pre-commit-config.yaml`:

| Gate | Tool & Command | Enforcement |
|------|----------------|-------------|
| SAST (Python security) | `uv run bandit -r src -c pyproject.toml` | Hard fail in PR CI & pre-commit |
| Ruff security & banned APIs | `uv run ruff check .` (`S` rules; bans `pickle`, `requests`, `datetime.utcnow`, raw `os.environ`) | Hard fail in PR CI & pre-commit |
| Dependency CVE audit | `uv run pip-audit --skip-editable` (with documented, release-reviewed upstream ignores) | Hard fail in PR CI & pre-push |
| Secret scanning | `uv run detect-secrets-hook --baseline .secrets.baseline` | Hard fail in pre-commit |
| Strict typing & boundaries | `uv run mypy --strict --explicit-package-bases src tests` + `uv run lint-imports` | Hard fail in PR CI & pre-commit/pre-push |
| Lockfile integrity | `uv sync --frozen --all-extras` + `uv run pred17ator doctor` | Hard fail in PR CI |
| Adversarial & red-team tests | `tests/unit/safety/test_injection_guard.py`, `tests/security/test_red_team_battery.py`, `tests/security/test_chaos.py` | Hard fail in PR CI |

---

### 13. Data Residency & Third-Party Provider Boundaries

- **Local-first storage:** Campaign checkpoints (`checkpoints.sqlite`), Studio state (`campaigns.sqlite`), cost ledger (`cost_ledger.sqlite`), Chroma vector store (`chroma_data/`), and generated media (`drafts/`) remain strictly on the operator's host or Kubernetes PVC.
- **Outbound inference & publishing boundaries:** Only prompt payloads required for inference/media generation leave the host to `openrouter.ai` or `generativelanguage.googleapis.com` (subject to provider terms/DPAs), and only explicitly human-approved X posts leave to `api.x.com`.

---

### 14. Vulnerability Management & Incident Response (Self-Hosted)

- **Patch cadence:** Run `uv run pip-audit --skip-editable` on every release and review any ignored upstream-unpatched transitive advisories (`chromadb`, `orjson`, `oauthlib`) on each dependency bump.
- **Suspected key compromise:**
  1. Immediately revoke and regenerate the affected key at OpenRouter, Google AI Studio, or the X Developer Portal.
  2. Update `.env` (or K8s Secret `pred17ator-secrets`) and restart `pred17ator serve`.
  3. Rotate `PRED17_HMAC_SECRET` if callback link exposure is suspected.
  4. Run `uv run detect-secrets scan` and inspect `cost_ledger.sqlite` (`pred17ator budget`) for unauthorized spend.

---

### 15. Future Phase-3 Enterprise Targets (Not Yet Implemented)

The following controls are **NOT implemented in `pred17ator v0.2.0`** and are explicitly scoped as **Future Phase-3 Enterprise Targets** if the system expands beyond a self-hosted studio to multi-tenant enterprise deployment:

- **Identity, AuthN & RBAC:** OIDC SSO (Authelia/Keycloak), TOTP MFA (RFC 6238), step-up authentication, service-to-service RS256/EdDSA JWTs with JWKS rotation, and Redis `jti` token revocation denylist.
- **Encrypted Git Secrets & Escrow:** SOPS + `age` encrypted secret bundles, `*_FILE` tmpfs mounts, and Shamir 3-of-5 offline key escrow.
- **Formal GDPR / CCPA DSR Endpoints:** Automated `GET /dsr/access`, `POST /dsr/erase` (with backup tombstoning), `GET /dsr/export`, consent logs, and formal DPIA documents.
- **Tamper-Evident External Audit Service:** Dedicated hash-chained `audit-svc`, WORM object-lock backup mirrors, and daily OpenTimestamps anchoring.
- **Enterprise Network & Container Hardening:** Reverse-proxy WAF (OWASP CRS 4.0), Kubernetes service-mesh mTLS (SPIFFE/SPIRE) + Cilium L7 NetworkPolicy, distroless container images, Sigstore Cosign + SLSA L3 provenance + CycloneDX SBOM generation, and external penetration testing / SOC 2 Type II / ISO 27001 / ISO 42001 certification.

---

### 16. Traceability Matrix (Threat ↔ Implemented Control ↔ Verification)

| Threat / Requirement | Implemented Control | Source File(s) | Automated Test(s) |
|----------------------|---------------------|----------------|-------------------|
| Prompt Injection & Unicode-Tag Stego | 5-layer `InjectionGuard` + `sanitise_pipeline` + `P-30` | `src/pred17ator/safety/injection_guard.py`, `src/pred17ator/llm/_sanitizers.py` | `tests/unit/safety/test_injection_guard.py`, `tests/security/test_red_team_battery.py` |
| Unsafe / Policy-Violating X Content | Fail-closed `SafetyAgent` (`P-21`) + 2-iter force block | `src/pred17ator/agents/safety.py`, `prompts/v1.0/safety/safety_eval.yaml` | `tests/unit/agents/test_safety.py`, `tests/security/test_red_team_battery.py` |
| Unauthorized Auto-Publish | Safety + Human Approval + HMAC-SHA256 callbacks + timeout pause | `src/pred17ator/graph/interrupts.py`, `src/pred17ator/agents/publisher.py`, `src/pred17ator/web/routes.py` | `tests/integration/test_human_checkpoint.py`, `tests/integration/test_human_timeout.py`, `tests/integration/test_publisher_flow.py` |
| PII Leakage in Traces & Memory | `PIIScrubber` (drop-on-fail) + `MemoryPIIRedactor` (`P-28`) | `src/pred17ator/observability/redaction.py`, `src/pred17ator/observability/langfuse_exporter.py`, `src/pred17ator/memory/pii.py` | `tests/unit/observability/test_redaction.py`, `tests/unit/observability/test_langfuse_exporter.py`, `tests/unit/memory/test_pii.py` |
| Path Traversal & SVG Script Injection | `_resolve_safe_media_path`, `_resolve_static_asset`, `CSP: sandbox`, `nosniff` | `src/pred17ator/web/routes.py`, `src/pred17ator/web/app.py` | `tests/unit/web/test_web_api.py` |
| Runaway Cost DoS | Persistent SQLite `$5.00` global pre-flight budget guard + cycle bounds | `src/pred17ator/observability/cost.py`, `src/pred17ator/graph/cycle_bounds.py` | `tests/unit/observability/test_cost*.py`, `tests/integration/test_cost_cap_flow.py` |
| Prompt Tampering | Fail-closed SHA-256 lockfile verification | `src/pred17ator/llm/prompts.py`, `config/prompts.lock.yaml` | `tests/unit/llm/test_prompts.py`, `pred17ator doctor` |
| Reasoning Trace Leakage | Server-side `<thinking>` stripping | `src/pred17ator/llm/gateway.py` | `tests/unit/llm/test_gateway.py` |
| Secrets & Supply Chain | `repr=False` settings, `detect-secrets`, `bandit`, `pip-audit`, `ruff S` | `src/pred17ator/settings.py`, `.pre-commit-config.yaml`, `.github/workflows/pr.yml` | `tests/meta/test_ci_config.py`, `tests/unit/test_settings.py` |

---

> **End of Document #12 — Security & Compliance Specification v2.0.**
