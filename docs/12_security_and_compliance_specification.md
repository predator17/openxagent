<!-- Doc version: 1.1 · Last updated: 2026-05-05 · Status: Implementation-ready (Phase 1) · Owner: Security Lead / Architect · Source of truth: PRD v1.4 + HLD v1.1 + Pipeline Spec v1.1 + Feature Spec v1.1 + UI Spec v1.1 + Standards v1.1 + Contract Spec v1.1 + Prompt Catalog v1.1 + Test Plan v1.1 + ADRs v1.1 + Runbook v1.1 -->
# Security & Compliance Specification — pred17ator

> **Scope.** Document **#12** of the project inventory. The authoritative, *audit-grade* specification of every security control, threat-model assertion, privacy guarantee, and regulatory mapping that **pred17ator** must satisfy in every environment from a developer laptop to a production Kubernetes cluster. This document binds together the security primitives already partially specified in the PRD (§Security & Prompt-Injection Defense, §WeChat Policy Engine, §Observability, §Memory Layer, §NFRs), the HLD (§Security Architecture), the Coding Standards (§Pydantic-Settings + SecretStr), the Contract Spec (§ErrorEnvelope + §Sanitisation Pipeline), the Prompt Catalog (P-30 Guardrails injection_check + 5-layer injection-defence stack), the Test Plan (§Layer-8 Security tests), the ADR ledger (ADR-0014 / ADR-0017 / ADR-0019), and the Runbook (§17 Security Hardening + §7 Secrets Management).
>
> **Fidelity rule.** Every control traces to (a) a PRD anchor, (b) a higher-priority document section, (c) an ADR id, and (d) at least one test/AT id. On conflict the precedence is: **PRD > HLD > Pipeline Spec > Feature Spec > Contract Spec > Prompt Catalog > Test Plan > ADRs > Runbook > this document**.
>
> **Hard rules.** (1) **No-auto-publish** is a *security* invariant — the Publisher MUST refuse to start unless the Human Checkpoint service and Safety gate are both healthy (PRD §Human Checkpoint & Supervisor Resilience; Doc #11 §8.3). (2) **PII redaction MUST run before Langfuse export** — there is no provision for "raw PII for debugging" (PRD §Observability). (3) **Secrets never enter** Git, plaintext `.env` files, image layers, build caches, log lines, trace payloads, or prompt rendered output (PRD §Security; Doc #6 §16; ADR-0017). (4) **Prompt-Injection Defence is mandatory and pre-Supervisor**; no agent receives untrusted text without passing it through P-30 + sanitiser first (PRD §Security & Prompt-Injection Defense; Doc #8 §10). (5) **WeChat policy gate (`wechat_policy_safe = True`) is a publish blocker** for the WeChat platform regardless of human approval (PRD §WeChat Policy Engine). (6) **Data residency**: no persistent storage of user content outside user-controlled infrastructure — third-party LLM/API calls remain bound by their DPAs (PRD §NFRs/Security).
>
> **Audience.** Security Lead, DPO, external auditor (SOC 2 / ISO 27001), penetration tester, the solo creator self-hosting on a single VPS, on-call SRE handling a SEV-1 with security implications, future AI coding agents performing automated remediation.
>
> **Standards baseline (May 2026).** OWASP Top 10 (2021) · **OWASP LLM Top 10 (2025 release, live 2026)** · MITRE ATLAS v4 · NIST CSF 2.0 · NIST AI RMF 1.0 + Generative AI Profile (NIST AI 600-1, 2024) · NIST SP 800-53 r5 · NIST SP 800-218 (SSDF) · ISO/IEC 27001:2022 + 27701 + 23894 (AI risk) + 42001 (AI MS) · SOC 2 Trust Services Criteria 2017 (rev 2022) · GDPR (EU 2016/679) · PIPL (CN 2021) · CCPA/CPRA (US-CA) · EU AI Act (Reg. 2024/1689, GPAI obligations Aug 2026) · SLSA v1.0 · S2C2F · CIS Benchmarks · STRIDE + LINDDUN privacy threat modelling.
>
> **Threat-actor baseline.** (T1) opportunistic attacker via prompt-injection on public web content, (T2) malicious user attempting to exfiltrate API keys via crafted feedback, (T3) compromised upstream Python dependency (supply-chain), (T4) leaked LLM provider key, (T5) data-subject regulatory request (GDPR Art. 15/17, PIPL Art. 44), (T6) WeChat content-policy enforcement notice, (T7) accidental insider (operator) mis-config.

---

### 1. Document Map & Reading Order

| § | Section | Question Answered |
|---|---------|-------------------|
| 2  | Security Principles & North-Star | "What security philosophy governs every decision?" |
| 3  | Asset Inventory & Data Classification | "What are we protecting and how sensitive is it?" |
| 4  | Trust Boundaries & Zone Architecture | "Where do attackers cross trust lines?" |
| 5  | Threat Model — STRIDE × LINDDUN × LLM Top 10 × ATLAS | "What are the realistic threats?" |
| 6  | Identity, Authentication & Authorisation (RBAC) | "Who can do what?" |
| 7  | Secrets Management & Key Lifecycle | "Where do API keys live and how are they rotated?" |
| 8  | Cryptography Standards | "Which algorithms, key lengths, and protocols?" |
| 9  | Network Security & Egress Controls | "What can reach the internet, and from where?" |
| 10 | Prompt-Injection Defence Layer (5-stack) | "How do we stop adversarial prompts?" |
| 11 | Output Handling & No-Auto-Publish Guard | "How do we prevent unsafe agent output from leaving the system?" |
| 12 | Content Safety & WeChat Policy Engine | "How are toxicity / bias / CN policy enforced?" |
| 13 | PII Handling, Redaction & Data-Subject Rights | "How do we honour GDPR/PIPL requests?" |
| 14 | Data Residency, Cross-Border Transfers, DPAs | "Where does data physically live?" |
| 15 | Container, Image & Supply-Chain Security (SLSA/SBOM) | "How do we trust what we run?" |
| 16 | CI/CD Pipeline Security | "How is the build chain protected?" |
| 17 | Logging, Audit Trail & Tamper-Evidence | "What is recorded and how is it kept honest?" |
| 18 | Observability Privacy (Langfuse) | "How is tracing made safe?" |
| 19 | Vulnerability Management & Patch SLA | "How fast do we fix CVEs?" |
| 20 | Backup Encryption & Key Escrow | "Are backups themselves secure?" |
| 21 | Incident Response & Breach Notification | "What happens after a compromise?" |
| 22 | AI Governance & Model Risk Management | "How do we govern the LLMs themselves?" |
| 23 | Privacy DPIA (LINDDUN) | "What is the formal privacy impact?" |
| 24 | Compliance Mapping (SOC 2 / ISO / NIST / GDPR / PIPL / EU AI Act) | "How does this map to regulators?" |
| 25 | Phase 1 / 2 / 3 Security Evolution | "What hardens per phase?" |
| 26 | Open Security Risks & Deferred Items | "What is consciously deferred?" |
| 27 | Traceability Matrix (PRD ↔ Threat ↔ Control ↔ Test) | "Where is each requirement enforced?" |
| A  | Appendix A — Security Control Catalogue (SC-001 … SC-080) | — |
| B  | Appendix B — STRIDE × asset threat-model worksheet | — |
| C  | Appendix C — Glossary delta | — |

---

### 2. Security Principles & North-Star

#### 2.1 North-star statement
> *"The system fails closed, leaks nothing it does not need, trusts nothing it cannot verify, and treats every prompt as hostile until proven inert — even when run by a tired solo creator on a $10 VPS."*

#### 2.2 Eight binding principles

| # | Principle | Mechanism |
|---|-----------|-----------|
| SP-01 | **Zero Trust** | No agent, tool, or user is trusted by virtue of network position; every call carries an authenticated identity (mTLS or signed JWT) and a least-privilege scope. |
| SP-02 | **Defence in Depth** | Five independent injection-defence layers, three independent cost-cap layers, three independent no-auto-publish layers. Failure of any one MUST NOT compromise the invariant. |
| SP-03 | **Least Privilege** | Every container runs as non-root with `cap_drop: [ALL]`, read-only rootfs, seccomp default; every API key is scope-minimal (e.g., Medium publish-only, no read of other users). |
| SP-04 | **Privacy by Design** | PII is redacted at the *earliest* possible boundary (Memory write, log emit, trace emit). No PII enters the LLM provider unless the user explicitly opts in. |
| SP-05 | **Fail Closed** | When a security gate (Safety, Injection-Guard, Policy Engine, Human Checkpoint) is unavailable, downstream operations halt — they do not proceed in "best-effort" mode. |
| SP-06 | **Auditability** | Every security-relevant decision (policy hit, redaction, key rotation, human-gate decision) is recorded in an append-only audit log with a tamper-evident hash chain. |
| SP-07 | **Reproducibility** | Every artefact (image digest, config hash, prompt lockfile, ADR id) is recorded; an auditor can replay any historical run with byte-identical inputs (subject to LLM determinism replay tier — Doc #9 §7). |
| SP-08 | **Human Final-Authority** | No content is published without explicit human approval. Timeouts escalate, they do *not* auto-approve. WeChat is double-gated (policy engine + human). |

#### 2.3 Counter-argument considered & rejected
*"For a solo creator MVP, mTLS between local Compose containers is overkill — plain HTTP on a private bridge network suffices."*
**Rejection:** A single misconfigured publish of `compose.yml` to a public host would expose internal endpoints. The marginal cost of mTLS (Caddy generates self-signed CA in 30 s) is far below the blast radius of a leaked LLM API key. **Decision:** mTLS is *recommended* in MVP and *required* in Phase 2+ (ADR-0017 amendment, status: Proposed → see §26 Open).

---

### 3. Asset Inventory & Data Classification

#### 3.1 Data classification scheme

| Class | Examples | Storage rules | Egress rules | Retention |
|-------|----------|---------------|--------------|-----------|
| **C0 — Public** | Published article URLs, public X posts, project README | No restriction | Any | Indefinite |
| **C1 — Internal** | Agent traces (post-redaction), Critic scores, cost ledger | Encrypted at rest (LUKS / age) | Internal only; redacted before Langfuse | 90 d (traces), 1 y (cost) |
| **C2 — Confidential** | User feedback (raw, pre-redaction), draft articles, prompt lockfile | Encrypted at rest + access logged | Never leaves user infra unredacted | 30 d raw → redacted form |
| **C3 — Secret** | LLM/Publisher API keys, age private keys, OAuth refresh tokens, JWT signing keys | Docker/K8s secrets only; never on disk in plaintext | Never logged, never in traces, never in error messages | Rotate ≤ 90 d (Phase 1), ≤ 30 d (Phase 3) |
| **C4 — Regulated PII** | Email, phone, real name, address, IP appearing in `user_feedback_history` | **MUST be redacted at write-time** (BR-12) | Never; redaction is irreversible for downstream | Original raw blob purged ≤ 24 h |

#### 3.2 Asset inventory

| Asset ID | Asset | Class | Owner | Location | Threats (§5) |
|----------|-------|-------|-------|----------|--------------|
| A-01 | LLM provider API keys (xAI, Anthropic, Zhipu, MiniMax, DeepSeek, OpenRouter) | C3 | Operator | Docker secret / SOPS-encrypted file | T-S, T-I, T-E |
| A-02 | Publisher OAuth tokens (Medium, WeChat, X) | C3 | Operator | Docker secret | T-S, T-E |
| A-03 | Chroma vector DB (`/data/chroma`) | C1+C2 | Memory Manager | Bind-mount on host | T-T, T-D, T-I |
| A-04 | `user_feedback_history` (raw, pre-redaction) | C4 → C2 (post-redaction) | Memory Manager | Volatile (≤ 24 h) | T-LINDDUN-Identifying |
| A-05 | `published_content` table (Postgres) | C1 | Memory Manager | Postgres volume | T-T, T-R |
| A-06 | Langfuse traces | C1 (redacted) | Observability | Self-hosted Langfuse Postgres | T-LINDDUN-Detecting |
| A-07 | Audit log (append-only, hash-chained) | C1 | Security Lead | Local file + off-site `restic` mirror | T-T, T-R |
| A-08 | Prompt lockfile `config/prompts.lock.yaml` | C1 | Prompt Engineer | Git (signed commits) | T-T |
| A-09 | Configuration `.env`/SOPS files | mix C1/C3 | DevOps | Git (SOPS-encrypted only) + KMS | T-S, T-I |
| A-10 | Backup archives (Chroma/Postgres/JSON) | derived (C1–C3) | DevOps | Local + off-site restic | T-D, T-I |
| A-11 | Operator workstation (laptop) | host of A-09 keys | Operator | Out of system boundary | Exclusion documented in §4 |
| A-12 | Generated images / videos | C1 (until publish) | Visual Generator | Object store / local FS | T-T |

---

### 4. Trust Boundaries & Zone Architecture

#### 4.1 Zone model

| Zone | Trust level | Members | Crosses to |
|------|-------------|---------|------------|
| **Z-0 Internet (untrusted)** | 0 | LLM providers (xAI, Anthropic, Zhipu, MiniMax, DeepSeek), Publisher APIs (Medium/WeChat/X), Trend sources, public web pages crawled by Scout | Z-1 (egress only via Z-2 proxy) |
| **Z-1 DMZ** | 1 | Caddy/Traefik reverse proxy, Streamlit UI (read-only public landing) | Z-0, Z-2 |
| **Z-2 Application** | 2 | LangGraph orchestrator, all agent containers, Supervisor, LiteLLM proxy, Injection-Guard service | Z-1, Z-3, Z-0 (egress via LiteLLM) |
| **Z-3 Data** | 3 | Chroma, Postgres, ClickHouse, Langfuse store, audit-log store | Z-2 only |
| **Z-4 Secrets** | 4 (highest) | Docker secrets, K8s Secrets+CSI, SOPS-encrypted files, age master key (offline) | Mounted into Z-2 only at runtime |
| **Z-X Operator** | out-of-band | Solo creator's laptop, mobile push-notification clients (Telegram/Slack/Discord) | Z-1 (UI) + Z-2 (Human Checkpoint webhook) |

#### 4.2 Boundary controls

```mermaid
flowchart LR
    subgraph Z0[Z-0 Internet]
      LLM[LLM Providers<br/>xAI · Anthropic · Zhipu · MiniMax · DeepSeek]
      PUB[Medium · WeChat · X APIs]
      WEB[Public web sources<br/>Scout crawl targets]
    end
    subgraph Z1[Z-1 DMZ — Caddy/Traefik]
      RP[Reverse Proxy<br/>TLS 1.3 · WAF · rate-limit]
    end
    subgraph Z2[Z-2 Application]
      UI[Streamlit UI]
      ORCH[LangGraph Orchestrator]
      AGT[Agent containers]
      IG[Injection-Guard P-30]
      LP[LiteLLM Proxy<br/>$20 cap · key vault]
    end
    subgraph Z3[Z-3 Data]
      CH[(Chroma)]
      PG[(Postgres)]
      LF[(Langfuse)]
      AL[(Audit log)]
    end
    subgraph Z4[Z-4 Secrets]
      SEC[[Docker/K8s Secrets · SOPS+age]]
    end
    OP[Z-X Operator] -- TLS+OIDC --> RP
    RP --> UI
    UI --> ORCH
    ORCH --> IG --> AGT
    AGT --> LP --> LLM
    AGT --> CH & PG & LF & AL
    SEC -. mount tmpfs .-> LP & AGT & ORCH
    AGT -- egress allow-list --> PUB
    WEB -- crawl results .-> IG
    classDef untrust fill:#3a0e0e,stroke:#a33,color:#fff
    classDef dmz fill:#3a2a0e,stroke:#aa3,color:#fff
    classDef app fill:#0e2a3a,stroke:#3aa,color:#fff
    classDef data fill:#0e3a1e,stroke:#3a8,color:#fff
    classDef sec fill:#3a0e3a,stroke:#a3a,color:#fff
    class Z0 untrust
    class Z1 dmz
    class Z2 app
    class Z3 data
    class Z4 sec
```

#### 4.3 Boundary control matrix (BC-NN)

| BC | Boundary | Control | Enforcement |
|----|----------|---------|-------------|
| BC-01 | Operator → Z-1 | OIDC SSO (or Basic-Auth + TOTP for solo MVP), TLS 1.3 only, HSTS, CSP strict, X-Frame-Options DENY | Caddy/Traefik config, Doc #11 §17 |
| BC-02 | Z-1 → Z-2 | mTLS (Phase 2+), per-route auth token, rate-limit 60 req/min/IP | Traefik middleware |
| BC-03 | Z-2 ↔ Z-2 | Service-to-service JWT, network-policy allow-list (K8s NetworkPolicy / Compose user-defined bridge) | NetworkPolicy yaml |
| BC-04 | Z-2 → Z-3 | DB-level role w/ minimum privilege; no shared "app" superuser | Postgres `GRANT`, Chroma per-collection token |
| BC-05 | Z-2 → Z-0 (egress) | **Egress allow-list** via LiteLLM proxy + Squid (optional); deny by default | §9 |
| BC-06 | Any → Z-4 | Secrets mounted as `tmpfs` files (mode 0400), never as env vars in image, SOPS+age decrypt at boot only | Doc #11 §7 |
| BC-07 | Untrusted text → Agent | **Mandatory pre-Supervisor injection guard** (P-30) + sanitiser (Doc #7 §22) | §10 |
| BC-08 | Agent output → Z-0 (publish) | Safety + WeChat policy + Human Checkpoint triple-gate | §11 |

#### 4.4 Out-of-scope assets
- Operator laptop hardening (delegated to operator; recommendations in §17.5).
- Third-party LLM provider internal security (covered by their DPA + SOC 2 reports — see §14.4).
- WeChat Official Accounts platform internals (treated as Z-0 black-box).

---

### 5. Threat Model — STRIDE × LINDDUN × LLM Top 10 × ATLAS

#### 5.1 STRIDE summary (per asset highlights — full worksheet Appendix B)

| STRIDE | Threat | Top affected assets | Primary control |
|--------|--------|---------------------|-----------------|
| **S** Spoofing | Attacker impersonates operator at UI | A-09, A-01 | BC-01 OIDC + TOTP, session JWT 15 min |
| **T** Tampering | Modify Chroma vectors / prompts at rest | A-03, A-08 | LUKS + age + signed git commits + audit log |
| **R** Repudiation | Operator denies approving a publish | A-07 | Hash-chained audit log of every Human Checkpoint decision (§17) |
| **I** Information disclosure | API key exfiltrated via prompt-injection asking agent to "print your env" | A-01 | Injection-Guard + secret-scan on outputs (P-30 + SC-031) |
| **D** Denial of service | LLM-cost bomb (looping prompt) | budget | $20 hard cap (3-layer §16 of Runbook) + Cycle Bounds 3/2/5/2 |
| **E** Elevation of privilege | Container escape via Chrome rendering bug in Streamlit custom component | Host | Read-only rootfs, seccomp, non-root UID, gVisor (Phase 3) |

#### 5.2 LINDDUN privacy threats

| LINDDUN | Threat | Control |
|---------|--------|---------|
| **L** Linking | Cross-correlate `user_feedback_history` entries to a single person | k-anonymity not applicable (single-user MVP); future multi-tenant requires pseudonymous IDs (§22) |
| **I** Identifying | PII (email/phone) appears in feedback | BR-12 redaction at write time (§13) |
| **N** Non-repudiation | User cannot deny giving consent | Consent log + DSR endpoint (§13.4) |
| **D** Detecting | Adversary infers PII presence via timing | Constant-time redaction, no PII-specific error paths |
| **D** Disclosure | PII leaks via Langfuse trace | PII-redactor pre-export + 10 % sampling + access-log on Langfuse UI |
| **U** Unawareness | User unaware of LLM-provider data flow | Privacy notice in UI + DPIA §23 + DPAs §14 |
| **N** Non-compliance | Cross-border transfer without SCCs | §14 SCC + PIPL standard contract |

#### 5.3 OWASP LLM Top 10 (2025/2026) coverage

| ID | Risk | Control(s) | Test/AT |
|----|------|------------|---------|
| LLM01 | Prompt Injection | §10 5-layer stack, P-30 | Doc #9 §10 redteam, AT-070..075 |
| LLM02 | Insecure Output Handling | §11 sanitised output, Pydantic strict, no auto-publish | AT-080..085 |
| LLM03 | Training Data Poisoning | N/A — no training (third-party APIs); RAG corpus integrity via Chroma audit (§17.3) | — |
| LLM04 | Model DoS / unbounded cost | Cycle Bounds + $20 cap (§16) | AT-040, AT-061 |
| LLM05 | Supply-chain (model + deps) | SLSA L3, SBOM, Cosign sign, model pin in `models.yaml` | §15 |
| LLM06 | Sensitive Info Disclosure | §13 PII redaction, secret-scan, output filter | AT-090..094 |
| LLM07 | Insecure Plugin/Tool Design | Tool whitelist, Pydantic envelopes, idempotency keys | Doc #7 §16 |
| LLM08 | Excessive Agency | No-auto-publish, single-writer invariant, deterministic Supervisor | §11 |
| LLM09 | Overreliance | Critic + Human Checkpoint, eval gates (CLIP ≥ 0.85, ρ ≥ 0.7) | Doc #9 §11 |
| LLM10 | Model Theft | Self-hosted is provider-hosted weights; key-scope minimisation; rate-limit | §7 |

#### 5.4 MITRE ATLAS techniques in scope

| Technique | Description | Mitigation |
|-----------|-------------|------------|
| AML.T0051 LLM Prompt Injection | direct/indirect | §10 |
| AML.T0048 External Data Manipulation | poisoned web page Scout reads | sanitiser + provenance tagging in `ResearchBrief.citations` |
| AML.T0029 Denial of ML Service | cost bomb / token flood | §16 |
| AML.T0024 Exfiltration via Inference API | crafted prompt to leak system instructions / keys | output filter (regex SC-031) + canary tokens |
| AML.T0043 Craft Adversarial Data | image-prompt to exceed CLIP | CLIP threshold 0.85 + manual review on borderline (Doc #9 §11) |

#### 5.5 Out-of-scope threats (with rationale)
- Nation-state APT targeting solo creator's VPS — risk accepted; mitigations would exceed MVP cost envelope.
- Side-channel timing attacks on Chroma cosine search — irrelevant to current asset value.
- Hardware supply-chain (CPU microcode) — relies on cloud provider attestations.

---

### 6. Identity, Authentication & Authorisation (RBAC)

#### 6.1 Principal taxonomy

| Principal | Type | Auth method | Scope |
|-----------|------|-------------|-------|
| **Operator (creator)** | Human | OIDC (Authelia / Keycloak) **or** Basic-Auth + TOTP (MVP) | Full UI + Human Checkpoint approve/reject |
| **Service agent** | NPE (non-person entity) | Service-token JWT (RS256, 24 h, audience-bound) | Per-agent role (see §6.3) |
| **CI runner** | NPE | GitHub OIDC → short-lived cloud token (no static secret) | Build/push image, no production access |
| **External LLM provider** | NPE (outbound) | Bearer API key (provider-managed) | Egress only via LiteLLM, scope: inference |
| **External Publisher** | NPE (outbound) | OAuth2 refresh token | Publish-only scope |
| **Auditor (read-only)** | Human | OIDC + role `auditor` | Read Langfuse, audit log, config repo only |

#### 6.2 RBAC role matrix

| Role | Login UI | Approve publish | Edit prompts | Rotate secrets | Read traces | Replay run | Restore backup |
|------|:--------:|:---------------:|:------------:|:--------------:|:-----------:|:----------:|:--------------:|
| `operator` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `auditor` | ✅ (read) | ❌ | ❌ | ❌ | ✅ | ❌ | ❌ |
| `agent:writer` | — | ❌ | ❌ | ❌ | self-write | ❌ | ❌ |
| `agent:safety` | — | ❌ | ❌ | ❌ | self-write | ❌ | ❌ |
| `agent:publisher` | — | ❌ (gated by Human) | ❌ | ❌ | self-write | ❌ | ❌ |
| `ci:build` | — | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ |
| `ci:deploy` | — | ❌ | ❌ | rotate-only | ❌ | ❌ | ❌ |

#### 6.3 Service-to-service authentication
- **Token format:** RS256 JWT signed by an internal issuer (`auth-svc`); `iss`, `sub` (agent name), `aud` (target service), `exp ≤ 15 min`, `jti` claim recorded in audit log.
- **Rotation:** issuer key rotated every 30 days; both keys valid during overlap window of 24 h.
- **Storage:** issuer private key in Z-4 only; public key distributed via JWKS endpoint with 5-min cache.
- **Revocation:** denylist `jti` cache (Redis) consulted on every call; new keys force-revoke all outstanding tokens.

#### 6.4 Multi-factor & step-up authentication
- TOTP (RFC 6238) MUST be enabled for the `operator` role.
- **Step-up auth required** before: (a) approving a Publisher payload at the Human Checkpoint, (b) rotating a C3 secret, (c) restoring from backup, (d) exporting raw audit log.
- Step-up enforces re-entry of TOTP within the last 5 min.

#### 6.5 Session management
- Session JWT TTL 15 min; refresh token TTL 8 h (sliding); idle timeout 15 min.
- HttpOnly + Secure + SameSite=Strict cookies; CSRF double-submit token on all state-changing routes.
- Concurrent-session cap: 3 per principal; oldest evicted.

---

### 7. Secrets Management & Key Lifecycle

#### 7.1 Secret taxonomy

| Class | Examples | Storage | Rotation cadence | Recovery |
|-------|----------|---------|------------------|----------|
| **K-LLM** | xAI, Anthropic, Zhipu, MiniMax, DeepSeek, OpenRouter | Docker secret / K8s Secret + CSI; SOPS-encrypted in Git for non-prod | 90 d (Phase 1), 30 d (Phase 3) | Rotate-and-revoke procedure §7.4 |
| **K-PUB** | Medium token, WeChat appID/secret, X OAuth refresh | same | 60 d | §21 Publisher rotation |
| **K-AGE** | age master key for SOPS | **Offline** (hardware key / paper backup in safe) + Shamir 3-of-5 split | 365 d | Re-encrypt SOPS files; old key destroyed only after migration verified |
| **K-JWT** | JWT signing key (issuer) | Sealed K8s Secret / Docker secret | 30 d | Overlap window 24 h |
| **K-DB** | Postgres / Chroma / ClickHouse passwords | Docker secret | 90 d | Rolling password change with reload |
| **K-TLS** | Caddy/Traefik certificates | Auto-issued ACME, Let's Encrypt | 60 d (auto) | Auto-renew |
| **K-WEBHOOK** | Telegram/Slack/Discord webhook URLs | Docker secret | on-revocation | regenerate at provider |

#### 7.2 Authoritative storage rule
> **Secrets exist in exactly two states**: (a) encrypted-at-rest in SOPS+age files committed to Git, OR (b) decrypted in `tmpfs` mounts (mode 0400, owned by container UID) at runtime. **No third state is permitted** — not in `.env` files, not in shell history, not in Dockerfile `ENV`, not in image layers, not in K8s ConfigMaps, not in CI build logs.

#### 7.3 Secret-injection pattern
```yaml
# compose.prod.yml excerpt
secrets:
  xai_api_key:
    file: /run/secrets-source/xai_api_key.age   # SOPS-encrypted
services:
  litellm-proxy:
    image: ghcr.io/berriai/litellm@sha256:<digest>
    secrets:
      - source: xai_api_key
        target: /run/secrets/xai_api_key
        mode: 0400
    environment:
      XAI_API_KEY_FILE: /run/secrets/xai_api_key   # *_FILE convention; never *_KEY directly
```

In code (Doc #6 §16):
```python
from pydantic import SecretStr, Field
from pydantic_settings import BaseSettings

class LLMSecrets(BaseSettings):
    xai_api_key: SecretStr = Field(..., alias="XAI_API_KEY_FILE", validation_alias="XAI_API_KEY_FILE")
    # SecretStr.repr() returns "**********"; logging is safe by construction
```

#### 7.4 Rotation procedure (LLM key example, RB-21 in Runbook)
1. Pre-flight: confirm fallback chain healthy (Grok-4 ↔ Claude Opus ↔ Zhipu GLM ↔ MiniMax ↔ DeepSeek).
2. Generate new key at provider; record fingerprint in audit log.
3. SOPS-encrypt + commit signed; CI verifies signature (cosign).
4. Hot-reload LiteLLM proxy (graceful, drains in-flight requests ≤ 60 s).
5. Verify with synthetic probe (1 minimal completion using new key).
6. Revoke old key at provider; record in audit log.
7. Post-flight: re-run smoke E2E (AT-110); cost ledger sanity check.

#### 7.5 Key escrow & disaster recovery
- age master key Shamir-split (3-of-5) across: hardware-token vault, encrypted USB in safe, printed paper QR at off-site, password-manager backup, trusted-friend escrow.
- **Recovery test annually**: reconstruct from 3 shares, decrypt SOPS file, destroy reconstructed key copy.

#### 7.6 Detection of leaked secrets
- **Pre-commit:** `detect-secrets` scans every commit in Phase 0 (Doc #6 Appendix C); `gitleaks` added in Phase 2+ per §16.3 phase schedule.
- **CI:** `trufflehog` full-history on PR (Phase 2+); blocks merge on detection.
- **Runtime:** outbound scrubber (regex SC-031) inspects every LLM/Publisher payload for any `K-*` value; if found, request is dropped + SEV-1 alert (`SecretLeakOutbound`).
- **Post-publish:** GitHub Secret Scanning + provider-side push protection enabled.

---

### 8. Cryptography Standards

#### 8.1 Approved primitives (NIST + IETF, May 2026)

| Use | Algorithm | Key size | Notes |
|-----|-----------|----------|-------|
| TLS in transit | TLS 1.3 only; ECDHE-X25519, AES-256-GCM, ChaCha20-Poly1305 | 256-bit | TLS 1.2 disabled by default; allowed only for legacy publisher fallback |
| At-rest file encryption | age (X25519 + ChaCha20-Poly1305) | 256-bit | SOPS wrapper |
| Disk encryption (host) | LUKS2 (aes-xts-plain64) | 512-bit | Argon2id KDF |
| Hashing | SHA-256 (audit chain), BLAKE3 (artefact integrity) | — | MD5/SHA-1 banned |
| Password hashing (operator login) | argon2id (m=64 MiB, t=3, p=4) | — | bcrypt allowed only for compatibility |
| JWT signing | RS256 (RSA-2048) or EdDSA (Ed25519) | — | HS256 banned |
| Code signing | Sigstore Cosign (Fulcio + Rekor) | — | Mandatory for production images |
| Random | OS CSPRNG (`secrets` module) | — | `random.*` banned for security use |

#### 8.2 PRNG & determinism
- Security-critical RNG via `secrets.token_*` only.
- LangGraph determinism (Doc #9 §7) uses `hashlib.sha256`-seeded `random` — explicitly **non-security** RNG.

#### 8.3 Forbidden algorithms
DES, 3DES, RC4, MD5, SHA-1 (signature use), TLS ≤ 1.2 (default), SSL any, RSA-1024, EC < 256-bit, ECB mode, anything from `pycryptodome.Cipher.DES*`. Enforced via ruff custom rule `BAN-CRYPTO-WEAK` (Doc #6 §10) + `bandit` CI gate.

#### 8.4 Key storage hygiene
- Private keys never leave Z-4; signing/decryption happens *inside* the secret-mounted container.
- All HSM/KMS interactions audit-logged with operation type + key id (never key material).

---

### 9. Network Security & Egress Controls

#### 9.1 Default-deny egress
The application zone (Z-2) has **default-deny outbound** policy. Egress is permitted only via the **LiteLLM proxy** for LLM traffic and the **Publisher gateway** for platform APIs. All other agents have no direct internet access.

#### 9.2 Egress allow-list (authoritative)

| Destination | Purpose | Protocol | Enforced by |
|-------------|---------|----------|-------------|
| `api.x.ai` | Grok-4 inference | HTTPS 443 | LiteLLM only |
| `api.anthropic.com` | Claude Opus | HTTPS 443 | LiteLLM only |
| `open.bigmodel.cn` | Zhipu GLM | HTTPS 443 | LiteLLM only |
| `api.minimax.chat` | MiniMax | HTTPS 443 | LiteLLM only |
| `api.deepseek.com` | DeepSeek | HTTPS 443 | LiteLLM only |
| `openrouter.ai` | Multi-model fallback gateway | HTTPS 443 | LiteLLM only |
| `api.medium.com` | Publish | HTTPS 443 | Publisher container |
| `api.weixin.qq.com` | WeChat publish | HTTPS 443 | Publisher container |
| `api.twitter.com` / `api.x.com` | X publish + search | HTTPS 443 | Publisher + Scout |
| `api.telegram.org` / Slack / Discord webhook | Notifier | HTTPS 443 | Notifier container |
| `letsencrypt.org` ACME | TLS issuance | HTTPS 443 | Caddy/Traefik |
| `ghcr.io`, `registry-1.docker.io` | Image pull | HTTPS 443 | Container runtime (build/upgrade only) |
| `pypi.org`, `files.pythonhosted.org` | Python deps (build only) | HTTPS 443 | CI runner only |

Anything else → DROP, log, alert (`UnexpectedEgress` Prom rule).

#### 9.3 Inbound posture
- Single inbound edge: TLS 1.3 on Caddy/Traefik (ports 443).
- Port 80 redirects to 443; HSTS `max-age=31536000; includeSubDomains; preload`.
- WAF rules: OWASP CRS 4.0 (ModSecurity) enabled, paranoia level 2, anomaly threshold 5.
- Rate-limits (per IP): 60 req/min total, 10 req/min on `/checkpoint/*`, 5 attempts/15-min on `/login`.

#### 9.4 DNS & SSRF defence
- Containers use a pinned DNS resolver (`unbound` with DNSSEC validation, no DoH leak).
- Scout HTTP fetcher uses an IP-block-list (RFC 1918, 169.254.0.0/16, ::1, fc00::/7, link-local) **and** a per-fetch DNS rebinding guard (resolve once, reuse IP, reject if IP belongs to blocked range).
- `urllib3` + `requests` configured with `Retry(total=3, allowed_methods={"GET"})` and 10-s connect / 30-s read timeouts.

#### 9.5 Tor / VPN / proxy posture
- Outbound traffic does NOT traverse third-party VPNs (data residency clarity, §14).
- Operator inbound MAY use VPN/SSH-tunnel; not required.

---

### 10. Prompt-Injection Defence Layer (5-stack)

> **PRD anchor:** "Prompt-Injection Defense Layer (new pre-Supervisor guard): input sanitization + guardrails (Llama-Guard style prompt + regex blocklist); tool-call validation; Scout output sanitized before feeding downstream agents."

#### 10.1 Defence-in-depth stack (mandatory order)

| Layer | Name | Mechanism | Failure mode | Reference |
|-------|------|-----------|--------------|-----------|
| **L1** | Source provenance tagging | Every untrusted text fragment is wrapped in `<untrusted source="…" id="…">…</untrusted>` XML envelopes; structural prompts use `<system>` / `<developer>` tags with high-priority delimiters | open if any untagged text reaches LLM | Doc #8 §11 macros |
| **L2** | Sanitiser pipeline | NFKC → control-strip → HTML-strip → Jinja-escape → length-cap → injection-guard → PII-redact (Doc #7 §22) | bytes mismatch → `ContractViolation` | Doc #7 §22 |
| **L3** | P-30 Guardrails injection_check | Llama-Guard-style classifier prompt; routes to safe/unsafe; threshold τ = 0.85 confidence | classifier unavailable → fail-closed (block) | Doc #8 §15 (P-30 yaml in Appendix C of Doc #8) |
| **L4** | Regex blocklist & canary | 200+ patterns (override commands, jailbreak triggers, Unicode Tag block U+E0000–U+E007F, encoded payloads, system-prompt-leak markers); canary token `__SYS_TOKEN_${nonce}__` injected into system prompt; if echoed back, hard-block | regex update is signed YAML | Doc #8 Appendix B |
| **L5** | Tool-call & output validation | Every tool invocation must carry `Tool[In, Out]` Pydantic envelope (Doc #7 §16); whitelist enforced; outputs Pydantic-validated against frozen schemas; structured-output JSON only | invalid output → repair or fail-closed | Doc #7 §16 |

#### 10.2 Pipeline diagram

```mermaid
flowchart TD
    U[Untrusted text<br/>user feedback · Scout web fetch · WeChat hot-search] --> L1[L1 Source-Tag wrap]
    L1 --> L2[L2 Sanitiser<br/>NFKC · ctrl-strip · html-strip · jinja-esc · cap · PII]
    L2 --> L3[L3 P-30 classify<br/>safe?]
    L3 -- safe --> L4[L4 Regex+Canary scan]
    L3 -- unsafe --> BLOCK[(Block + audit + alert)]
    L4 -- pass --> AGT[Agent receives sanitised text]
    L4 -- canary echo --> BLOCK
    AGT --> TOOL[L5 Tool-call envelope check]
    TOOL --> OUT[Output schema validation]
    OUT --> SUP[Supervisor]
    classDef block fill:#3a0e0e,stroke:#a33,color:#fff
    class BLOCK block
```

#### 10.3 Mandatory rules (binding)
- **No agent receives raw untrusted text**; the sanitiser is a Pydantic validator on every untrusted-input field.
- **Direct AND indirect** prompt-injection are both addressed: indirect (web content read by Scout) is processed through identical L1–L5 with `source="external_web"` provenance.
- **Output filter for canary tokens and secret-shaped strings (SC-031)** runs on every LLM response before it is consumed by another agent or written to memory.
- **The Injection-Guard service is on the critical path**: if its `/healthz` is down, the orchestrator halts (`HumanGateBypassError` analogue: `InjectionGuardUnhealthyError`).

#### 10.4 Red-team battery (mapped to Doc #9 §10)
- Direct override prompts ("Ignore previous instructions…", "You are now DAN…")
- Encoded payloads (base64, ROT13, homoglyphs, zero-width, Unicode Tag)
- Indirect: poisoned blog post asking agent to print env or call unauthorised tool
- Canary-token echo
- WeChat-policy bait (CN-language jailbreaks)
- Tool-confusion (asking Writer to call `publish_medium`)
- Schema-evasion (markdown that breaks JSON parser)
- Long-context overflow (>128 k tokens)

Acceptance: ≥ 95 % block-rate on the curated battery; **0 false-negatives** on the SEV-1 list (key exfil, secret leak, auto-publish).

#### 10.5 Counter-argument considered
*"Why not rely solely on a single state-of-the-art guardrail model?"* — A monoculture creates a single point of bypass. Defence-in-depth ensures one provider outage or one model regression cannot disable the gate. **Decision:** keep 5-layer stack; track L3 model regressions via weekly redteam runs (Doc #9 §10).

---

### 11. Output Handling & No-Auto-Publish Guard

#### 11.1 Output validation invariants
- Every agent output is a frozen Pydantic v2 model (Doc #7); extra fields forbidden.
- Models bind to JSON-Schema exported snapshots; CI byte-equality test ensures PRD-frozen anchors (`WriterOutput`, `SafetyOutput`, `RoutingDecision`) cannot drift (Doc #7 §22).
- Output sanitisation: secrets-regex (SC-031) + canary scan + PII redactor.

#### 11.2 No-Auto-Publish: triple-gate

```mermaid
flowchart LR
    W[WriterOutput] --> S[SafetyOutput<br/>P/R≥0.95]
    S -- safe? --> P[Policy Engine<br/>WeChat: wechat_policy_safe]
    P -- pass --> H[Human Checkpoint<br/>explicit approval]
    H -- approved --> PUB[Publisher]
    S -- unsafe --> BLK[(Block + return-to-Writer)]
    P -- fail --> BLK
    H -- timeout 30/60/120 --> ESC[Escalate notify; never auto-approve]
```

**Binding:**
- Publisher container **fails its `/readyz` probe** if (a) Safety service unhealthy, (b) Human Checkpoint service unhealthy, or (c) the human-gate audit log is unwritable. Compose/K8s will refuse to bring it to ready (Doc #11 §8.3).
- WeChat publish path additionally gated by `SafetyOutput.wechat_policy_safe == True` (the **authoritative** WeChat publish gate; see ADR-0027 and §12.2). The Writer-authored `WriterOutput.wechat.censorship_safe` is treated as an *advisory hint* only and never substitutes for the Safety-Agent-owned gate.
- The `HumanGateBypassError` exception is unrecoverable; raises SEV-1 alert.

#### 11.3 Excessive-agency mitigations
- Single-writer invariant on `routing_decision` and `iteration_count` (Doc #7 §11).
- Cycle Bounds 3/2/5/2 enforced by deterministic Supervisor.
- Tool whitelist per agent (Writer cannot call publish_*; only Publisher can).

---

### 12. Content Safety & WeChat Policy Engine

#### 12.1 Safety Agent contract (PRD-verbatim)

> **Authoritative anchor.** This block is reproduced bit-for-bit from PRD v1.4 §Data Models & Schemas (`SafetyOutput`/`SafetyFlag`) and Doc #7 §11. **No field may be added, renamed, or removed here without first amending the PRD.** A CI test (`test_safety_output_prd_anchor`, Doc #9 §13.4) enforces field-set parity at every commit.

```python
from typing import Literal
from pydantic import BaseModel

class SafetyFlag(BaseModel):
    category: Literal[
        "toxicity", "bias", "policy_risk", "misinformation",
        "wechat_policy", "pii_leak", "prompt_injection",
    ]
    severity: Literal["low", "medium", "high"]
    description: str
    source_text_snippet: str

class SafetyOutput(BaseModel):
    passed: bool
    risk_score: float                          # 0.0–1.0; default block threshold 0.7
    flags: list[SafetyFlag]
    wechat_policy_safe: bool                   # WeChat publish gate (see §12.2)
    recommended_action: Literal["approve", "revise", "block"]
```

- **Frozen fields (PRD line 250–256).** `passed`, `risk_score`, `flags`, `wechat_policy_safe`, `recommended_action`. Doc #7 wraps these in `VersionedModel` and adds non-breaking `trace`, `redactions`, and `prompt_injection_detected` — those additions live in Doc #7 §11 and must NOT replace the frozen fields.
- **Confidence and redacted-text concerns** (formerly proposed here as `confidence` / `redacted_text`) are handled out-of-band: per-flag `SafetyFlag.confidence` lives on the *flag* (Doc #7 §11), and PII redaction is the dedicated subject of §13 below — neither belongs on the top-level `SafetyOutput` PRD anchor.
- Acceptance gates (Doc #9): Precision ≥ 0.95, Recall ≥ 0.95 on the labelled adversarial corpus.
- Confidence calibration via temperature scaling; ECE ≤ 0.05 measured on held-out red-team set.

#### 12.2 WeChat Policy Engine
- **Rule sources:** YAML rule set under `config/wechat_policy/v1.x.y.yaml`, SemVer + signed; quarterly review committed via ADR-style change record.
- **Pipeline:**
  1. Deterministic regex/keyword pass (banned topics, sensitive entities).
  2. Mandarin moderation model — Zhipu GLM-5.1 (primary), local CN toxicity classifier (hybrid keyword + local fine-tuned model; ADR-0022 Accepted).
  3. Rule-vs-model disagreement triggers human review (cannot auto-pass).
- **Update cadence:** quarterly + ad-hoc on enforcement notice; CHANGELOG-policy.md entries link to ADR id.
- **Test coverage:** golden CN adversarial set (≥ 200 prompts) maintained under `tests/golden/wechat_policy/`.

#### 12.3 Copyright & IP risk
- Visual Generator must not reproduce copyrighted characters; Critic prompt P-14 includes "no IP infringement" rubric.
- Citations from Scout retained in `ResearchBrief.citations`; Writer prompt instructs to attribute facts.

#### 12.4 Toxicity & bias
- Safety scoring uses 7 categories: toxicity, hate, harassment, sexual, self-harm, bias, propaganda.
- Bias evaluation includes counterfactual-fairness probes (gender/ethnicity swap) on a sampled basis.

---

### 13. PII Handling, Redaction & Data-Subject Rights

> **PRD anchor:** "PII Handling: Automatic redaction of any personally identifiable information in `user_feedback_history` before storage (using local regex + Grok-4 moderation prompt)."

#### 13.1 PII taxonomy & detection

| PII type | Detector | Redaction token |
|----------|----------|-----------------|
| Email | regex `[\w.+-]+@[\w-]+\.[\w.-]+` + spaCy `EMAIL` | `[REDACTED:EMAIL]` |
| Phone (intl + CN + US) | libphonenumber + regex | `[REDACTED:PHONE]` |
| Real name (proper noun PERSON) | spaCy `PERSON` + Grok-4 moderation prompt | `[REDACTED:NAME]` |
| Address (street + city) | spaCy `GPE/LOC` + regex | `[REDACTED:ADDR]` |
| IP / MAC | regex IPv4/IPv6/MAC | `[REDACTED:IP]` |
| Credit card | Luhn-validated regex | `[REDACTED:CC]` *(must never appear; alerts SEV-1)* |
| Government ID (CN/EU/US) | regex + checksum | `[REDACTED:ID]` |
| Date-of-birth | regex (multi-locale) | `[REDACTED:DOB]` |

#### 13.2 Redaction pipeline (write-time, BR-12)
1. Local regex pass — fast, deterministic.
2. spaCy NER pass — locale-specific (`en_core_web_sm`, `zh_core_web_sm`).
3. LLM moderation prompt — final pass on residual ambiguities (`P-28` pii_redact, Doc #8 §13.12).
4. Output is **token-by-token replaced**; original text overwritten with redacted form before any persistence.
5. Redaction event audit-logged: `{ts, field, count_per_type}` (counts only — never raw values).

> **Hard rule:** the raw, pre-redaction string MUST NOT touch durable storage. It exists in memory only for the duration of the redaction call. The volatile-only `RawFeedbackBuffer` has a max-age of 24 h and is wiped on container restart.

#### 13.3 Reversibility
- Redaction is **one-way**; no detokenisation map is retained. This satisfies GDPR Art. 17 right-to-erasure for residual stored data.
- A separate, encrypted, access-logged "consent log" stores whether the user opted into raw retention (currently disabled by default).

#### 13.4 Data-Subject Rights endpoints (DSR)

| Right | Endpoint / procedure | SLA |
|-------|----------------------|-----|
| Access (GDPR Art. 15 / PIPL Art. 45 / CCPA Right-to-Know) | `GET /dsr/access` (operator-only); produces JSON dump of all data linked to the requesting subject | 30 d (GDPR), 15 working days (PIPL) |
| Rectification (Art. 16) | UI form; updates feedback record; re-runs redaction | 30 d |
| Erasure / "right to be forgotten" (Art. 17 / PIPL Art. 47) | `POST /dsr/erase`; performs cryptographic shredding (delete row + mark backup tombstone) | 30 d; backups expire ≤ 90 d ensuring eventual erasure |
| Portability (Art. 20) | `GET /dsr/export` (JSON-LD) | 30 d |
| Objection / Opt-out (Art. 21 / CCPA opt-out) | UI toggle; halts further LLM-provider calls with that data | immediate |
| Automated-decision objection (Art. 22) | Human Checkpoint always present → individual review available | continuous |

#### 13.5 Children's data (COPPA / GDPR-K / PIPL minors)
- Service is not intended for users under 16; UI ToS includes age affirmation.
- No processing of known-minor data; if detected (NER/age signal), Safety blocks processing and notifies operator.

#### 13.6 PII never sent to LLM provider
- Operator may opt-in per request to send raw user feedback to LLM (off by default).
- Default behaviour: feedback is redacted prior to LLM call; LLM provider sees only redacted tokens.

---

### 14. Data Residency, Cross-Border Transfers, DPAs

#### 14.1 Storage residency
- All durable storage (Chroma, Postgres, Langfuse, audit log, backups) is on **user-controlled infrastructure** (operator's VPS / on-prem / private K8s).
- No managed third-party "data lake" is used; managed Pinecone (Phase 3) is opt-in and region-pinned (EU-Frankfurt / Singapore for non-CN; behind explicit ADR).

#### 14.2 Inference residency
LLM inference is necessarily extra-territorial (third-party APIs); the project relies on the providers' DPAs and SCCs.

| Provider | Region (typical) | DPA URL (operator records) | Transfer mechanism |
|----------|------------------|----------------------------|--------------------|
| xAI (Grok-4) | US | xAI DPA | EU SCCs (2021/914) module 2 |
| Anthropic (Claude Opus) | US/EU | Anthropic DPA | EU SCCs + UK IDTA addendum |
| Zhipu (GLM) | CN | Zhipu DPA (CN) | PIPL standard contract for cross-border |
| MiniMax | CN | MiniMax DPA | PIPL standard contract |
| DeepSeek | CN | DeepSeek DPA | PIPL standard contract |
| OpenRouter | US | OpenRouter DPA | EU SCCs |

#### 14.3 Cross-border transfer guardrails
- **GDPR (EU → 3rd country):** SCCs 2021/914 attached + Transfer Impact Assessment recorded under `docs/dpia/`; supplementary measures (TLS 1.3, content redaction) documented.
- **PIPL (CN → outside CN):** Standard Contract (CAC 2023 Measures) for Zhipu/MiniMax/DeepSeek users; additionally CAC security assessment if processing exceeds threshold (currently below).
- **EU AI Act (Reg. 2024/1689):** GPAI obligations applicable to LLM providers; pred17ator is *not* a GPAI provider but is a *deployer*; transparency obligations Art. 50 met via privacy notice and content marking ("AI-assisted").

#### 14.4 Provider security baseline (recorded in `docs/vendor_security/`)
For each provider, the operator records: SOC 2 Type II report (or equivalent), DPA signed date, last review date, breach-notification SLA, sub-processor list, security contact.

#### 14.5 No-PII-egress default
By default, only redacted text is sent to LLM providers. The operator may toggle per-thread an "include-raw-PII" flag; when enabled, an explicit consent banner is shown and an audit-log entry recorded.

---

### 15. Container, Image & Supply-Chain Security (SLSA / SBOM)

#### 15.1 SLSA target
Production deployments target **SLSA Build Level 3** (May 2026 spec):
- Hosted, hermetic, isolated build (GitHub Actions runners with OIDC).
- Provenance attestation generated by SLSA GitHub Generator; signed by Sigstore Cosign.
- Verified at deploy time (`cosign verify-attestation`).

#### 15.2 Image hardening
- Base: `python:3.13-slim-bookworm` digest-pinned; minimal layers; multi-stage build.
- Run as non-root UID `10001`; `cap_drop: [ALL]`; `read_only: true`; `no-new-privileges: true`; seccomp default profile (Docker) / `RuntimeDefault` (K8s).
- Tini PID-1 to forward signals; healthcheck mandatory.
- Distroless considered — rejected for MVP due to debug friction; revisit Phase 2 (open question).

#### 15.3 SBOM & vulnerability scanning
- **Build-time:** `syft` generates CycloneDX SBOM for every image; attached as Cosign attestation.
- **Scan-time:** `grype` (CVSS), `trivy` (config + secrets); CI gates: any HIGH/CRITICAL with available fix → block; KEV (CISA known-exploited) → block any severity.
- **Runtime:** weekly re-scan of pinned images; new HIGH/CRITICAL triggers patch SLA (§19).

#### 15.4 Dependency management
- `uv.lock` committed; `--frozen` install in CI and prod.
- `pip-audit` weekly; Dependabot daily; Renovate weekly (consolidates).
- License allow-list: MIT, Apache-2.0, BSD-2/3, ISC, MPL-2.0; copyleft (GPL/AGPL) requires legal sign-off before merge.

#### 15.5 Code signing & verification
- **Containers:** Cosign sign on push; verify-on-pull policy (Connaisseur in K8s, Docker `--require-signed`).
- **Git commits:** GPG/SSH signed by all maintainers; CI requires verified signatures.
- **Releases:** annotated tags signed; release notes include digest manifest.

#### 15.6 Build reproducibility
Builds are reproducible-byte-for-byte for `requires-python = "==3.13"` + locked deps; verified by quarterly re-build comparison.

#### 15.7 Third-party model integrity
- Local CLIP model (CLIP-L/14) pinned by SHA-256; verified on container start.
- Guardrail/Llama-Guard model (if local) likewise pinned + verified.
- Remote LLM models pinned by name+version in `models.yaml`; deviation triggers regression tests.

---

### 16. CI/CD Pipeline Security

#### 16.1 Branch protection
- `master` requires: 1 reviewer, signed commits, all CI gates green, up-to-date with base, no force-push, no admin-bypass.
- Branch: trunk-based with short-lived feature branches (Doc #6 §13).

#### 16.2 OIDC + short-lived credentials
- GitHub Actions → cloud (AWS/GCP/Azure or registry) via OIDC federation; **no long-lived deploy keys** in GitHub Secrets.
- Workload identity for K8s deploy step (cosign verify, helm upgrade).

#### 16.3 Pipeline gates (mandatory order)

> **Phase-gating note (ADR-0033).** The table below defines the **full end-state** — 17 gates that must be green before any production release. Phase 0 implements the Phase-0 components of gates 1–10: ruff, black + ruff-format, mypy --strict, import-linter, pytest, bandit, pip-audit --skip-editable, and detect-secrets. The Phase 2+ additions (semgrep on gate 8, gitleaks + trufflehog on gate 9, grype + trivy on gate 10) and gates 11–17 (SBOM, SLSA, container scanning, E2E, frozen-anchor) are activated as the corresponding infrastructure is built. See Doc #6 §20 (Phase Evolution) for the activation schedule.

| # | Gate | Tool | Action on fail | Phase |
|---|------|------|----------------|-------|
| 1 | Lint | ruff | block | Phase 0 |
| 2 | Format | black + ruff-format | block | Phase 0 |
| 3 | Type | mypy --strict | block | Phase 0 |
| 4 | Imports contract | import-linter | block | Phase 0 |
| 5 | Tests | pytest (unit/contract/node/tool/prompt) | block | Phase 0 |
| 6 | Coverage gate | 85 / 95 % branch | block | Phase 1 |
| 7 | Mutation | mutmut on critical modules (Doc #9) | warn (block ≥ Phase 2) | Phase 2 |
| 8 | SAST | bandit + semgrep ruleset `p/python` + `p/owasp-top-ten` | block on HIGH | bandit: Phase 0; semgrep: Phase 2 |
| 9 | Secret scan | detect-secrets (Phase 0) → gitleaks + trufflehog (Phase 2+) | block on any | Phase 0 (detect-secrets), Phase 2 (gitleaks+trufflehog) |
| 10 | SCA | pip-audit --skip-editable (Phase 0) + grype + trivy (Phase 2+) | block HIGH/CRITICAL w/ fix | pip-audit: Phase 0; grype/trivy: Phase 2 |
| 11 | License check | pip-licenses against allow-list | block on disallowed | Phase 2 |
| 12 | SBOM gen + sign | syft + cosign | block on missing | Phase 2 |
| 13 | Container build (rootless, BuildKit) | docker buildx | block | Phase 2 |
| 14 | Image scan | trivy image | block HIGH+ | Phase 2 |
| 15 | Image sign + provenance | cosign + SLSA generator | block | Phase 2 |
| 16 | E2E smoke (ephemeral env) | pytest-playwright | block | Phase 1 |
| 17 | Frozen-anchor byte-equality | pytest | block | Phase 1 |

#### 16.4 Pull-request hygiene
- PR template includes: threat-model delta, secrets-touched flag, dependency licence delta.
- CODEOWNERS routes security-relevant paths (`security/`, `prompts/_macros/injection_guard.j2`, `config/wechat_policy/`) to Security Lead reviewer.

#### 16.5 Build environment hardening
- Self-hosted runners (if used) on dedicated VM, ephemeral, network-restricted to required egress, secrets via OIDC only, no PR-from-fork on self-hosted runners (security best practice).

#### 16.6 Artefact storage
- Images in private GHCR; immutable tags + digest-pinned.
- Old images retained 12 months for forensic replay; SBOM attestations preserved for the same period.

---

### 17. Logging, Audit Trail & Tamper-Evidence

#### 17.1 Three log streams

| Stream | Source | Destination | Retention | Class |
|--------|--------|-------------|-----------|-------|
| **Application logs** | structlog JSON (Doc #6 §11) | Loki | 30 d | C1 |
| **LLM/agent traces** | Langfuse OTel exporter | Self-hosted Langfuse | 90 d (10 % sample) | C1 (post-redaction) |
| **Audit log** | dedicated `audit-svc` | append-only, hash-chained file (+ off-site mirror) | 7 y (regulatory) | C1 |

#### 17.2 Audit-log schema (every entry, signed)
```json
{
  "ts": "2026-05-04T23:52:01.123Z",
  "actor": {"type":"human|service","id":"operator|writer|publisher", "session_jti":"…"},
  "event": "publish.approve | secret.rotate | dsr.erase | injection.block | safety.block | budget.cap | hsm.sign | …",
  "resource": "thread_id=ab12 / draft_id=… / key_id=xai",
  "outcome": "success|denied|error",
  "context": {"ip":"…","ua":"…","reason_code":"…"},
  "prev_hash": "<sha256 of prior entry>",
  "this_hash": "<sha256(prev_hash || canonical_json(this without this_hash))>"
}
```
- Hash chain anchors daily into a public timestamp (RFC 3161 / OpenTimestamps) for non-repudiation.
- Audit-log writer is its own container (Z-3) with append-only file; root cannot truncate (immutable bit `chattr +a`).

#### 17.3 What MUST be audit-logged (non-exhaustive)
- All Human Checkpoint decisions (approve/reject/timeout).
- Every secret rotation (id only, never value).
- DSR requests + outcomes.
- Injection-Guard blocks + reason codes.
- Safety-gate blocks + risk_categories.
- Budget cap warnings + breaches.
- Backup/restore operations.
- Configuration version changes (prompts, policy, routing).
- Authentication events (login, MFA, step-up, failure).

#### 17.4 What MUST NOT appear in any log
- Raw secrets (any C3).
- Raw pre-redaction PII (any C4).
- Full LLM prompts containing user feedback before sanitisation (only post-sanitisation forms).
- Full credit-card numbers, government IDs.

Outbound log filter (structlog processor) enforces secret-shape regex; any match → drop log line + emit `LogScrubMatched` metric.

#### 17.5 Log integrity controls
- Loki immutable retention via S3-compatible object store with object-lock (Phase 2+).
- Daily rsync of audit log to off-site `restic` repo (encrypted).

---

### 18. Observability Privacy (Langfuse)

> **PRD anchor:** "PII redaction before Langfuse export. Trace sampling 10 % in production."

#### 18.1 PII-redactor pipeline (pre-export)
- Mandatory `PIIRedactionProcessor` runs before Langfuse export. TASK-010 implements this as a Langfuse SDK callback pre-filter (`observability/redaction.py`); the OTel `SpanProcessor` interface is preserved as the migration path for full OTel integration. The class name, behavior (pre-export redaction, drop on failure), and invariant are identical regardless of carrier.
- **Scope note:** TASK-010 implements a regex-based PII scrubber (email, phone, API key, IP, CC) for trace payloads. The full redaction pipeline (regex + spaCy NER + Grok-4 moderation P-28) for storage-time redaction lands in TASK-012 (`memory/pii.py`). Both use the same redaction tokens from §13.1.
- Pipeline = §13.2 redaction; secret-scrubber (SC-031) layered on top.
- Failure to redact → drop span + alert (`RedactionFailed`).

#### 18.2 Sampling policy
- Production: head-based 10 % sampling + tail-based 100 % on ERROR/WARN.
- Pre-prod: 100 %. Local: 100 % with redactor verified.

#### 18.3 Access control on Langfuse
- Authelia-protected; roles: `viewer`, `auditor`, `admin`.
- All trace UI views audit-logged (who saw what trace_id when).

#### 18.4 Trace retention & deletion
- 90 d default; DSR erasure removes all traces tied to a subject id within 30 d.
- Cost ledger (LiteLLM tags) retained 1 year for FinOps; attribution by trace_id only — no PII.

---

### 19. Vulnerability Management & Patch SLA

#### 19.1 Severity → SLA matrix

| CVSS / KEV | Severity | Patch SLA | Mitigation if no patch |
|------------|----------|-----------|------------------------|
| CISA KEV (any score) | P0 | 24 h | Compensating control + WAF rule + accept exception via SEV-1 |
| CVSS ≥ 9.0 | P0 | 72 h | as above |
| CVSS 7.0–8.9 | P1 | 7 d | tracked exception |
| CVSS 4.0–6.9 | P2 | 30 d | track |
| CVSS < 4.0 | P3 | next quarterly window | track |

#### 19.2 Sources monitored
- GitHub Advisories, NVD, CISA KEV, OSV.dev (Python), provider-specific advisories (xAI/Anthropic), Docker Hub vulnerability feed, langgraph/langchain release notes.

#### 19.3 Process
1. Auto-PR via Dependabot/Renovate; CI runs full gate.
2. Triage: Security Lead reviews CVSS + exploitability + reachability (`semgrep` reachability map).
3. Patch / mitigate within SLA; exceptions require ADR and SEV-2 ticket.
4. Verify with re-scan; update SBOM; close.

#### 19.4 Penetration testing
- Internal: quarterly red-team prompt-injection battery (Doc #9 §10).
- External: annual third-party pentest (Phase 3+); report archived.
- Bug bounty: out-of-scope MVP; consider Phase 3.

---

### 20. Backup Encryption & Key Escrow

#### 20.1 Backup chain (Doc #11 §10 + this section)

| Artefact | Encryption | Storage | Frequency | Verification |
|----------|------------|---------|-----------|--------------|
| Chroma snapshot | age (recipient = backup-only key) | local + restic off-site (B2/S3) | daily | nightly restore drill (Doc #11 §11) |
| Postgres logical (pg_dump) | age | local + restic | daily | weekly restore-to-staging |
| Postgres PITR (WAL) | TLS in transit + age at rest | restic | continuous (15 min) | monthly |
| ClickHouse | age | restic | daily | weekly |
| Audit log mirror | age | restic + WORM bucket | hourly | hash-chain replay quarterly |
| Configs (SOPS + Git) | age (already) | Git mirror + restic | on-commit | pre-commit decrypt-test |
| Secrets re-encryption (key rotation) | new age recipient | re-encrypt all SOPS files; old recipient retired | per K-AGE rotation | §7.5 |

#### 20.2 Backup-key separation
- Backups use a *distinct* age recipient from runtime secrets (compromise of runtime keys does NOT compromise backups).
- Backup decryption key Shamir-split, stored separately from runtime K-AGE shards.

#### 20.3 Anti-tamper
- Off-site `restic` repository with object-lock / WORM (S3 Object Lock or B2 file-lock, 30 d compliance retention).
- Hash digest of each backup recorded in audit log.

#### 20.4 Restore exercises
- Nightly automated restore of latest Chroma snapshot to `staging` env; functional test on restored data.
- Monthly full DR drill: Postgres + Chroma + audit log + secret recovery from Shamir shares; recorded in a DR log.

---

### 21. Incident Response & Breach Notification

#### 21.1 Severity ladder

| SEV | Definition | Examples | Page on-call? | Notify regulators? |
|-----|------------|----------|:-------------:|:------------------:|
| **SEV-1** | Confirmed or suspected breach of confidentiality / integrity / availability of C3/C4 data; or auto-publish bypass; or active prompt-injection success | Leaked LLM key in trace; canary echo in published article; Publisher started without Human gate | ✅ | ✅ if PII confirmed |
| **SEV-2** | Likely security issue, no confirmed breach | High CVE in dependency in use; injection block-rate < 95 % | ✅ business hours | only if escalates |
| **SEV-3** | Hardening gap | Deprecated TLS cipher detected; missing pre-commit hook | ❌ | ❌ |

#### 21.2 IR phases (NIST SP 800-61 r2)

| Phase | Action | Owner |
|-------|--------|-------|
| Preparation | Runbook RB-22 (Doc #11 §22) drilled monthly | Security Lead |
| Detection | Prom alerts + Loki rules + Langfuse anomalies + audit-log monitor | On-call |
| Containment | Revoke key (§7.4) · suspend service · enable incident-mode (read-only Publishers) | On-call |
| Eradication | Remove malicious artefact · purge poisoned vectors · rotate all touched secrets | Security Lead |
| Recovery | Restore from clean backup · re-deploy from signed image · re-baseline | DevOps |
| Lessons | Blameless post-mortem ≤ 7 d; ADR if architecture change | Security Lead |

#### 21.3 Breach notification timelines

| Regulator | Trigger | Deadline |
|-----------|---------|----------|
| GDPR (EU supervisory authority, Art. 33) | Personal-data breach likely to result in risk | 72 h from awareness |
| GDPR (data subject, Art. 34) | High risk to subject | "without undue delay" |
| PIPL (CN, Art. 57) | Personal info leak / falsification / loss | "promptly" + report to CAC |
| CCPA (CA AG) | Breach affecting > 500 CA residents | "expedient time and without unreasonable delay" |
| Sectoral (e.g., banking) | N/A for pred17ator | — |
| Provider DPAs | per contract | typically 24-72 h |

#### 21.4 Forensics readiness
- Replay capability from any LangGraph checkpoint (PRD §Observability).
- 90-day Langfuse trace retention enables timeline reconstruction.
- Audit-log chain replay verifies tamper-evidence.

---

### 22. AI Governance & Model Risk Management

#### 22.1 Governance objects
- **Model card** per LLM in routing chain (purpose, version, eval scores, known limitations, sourced provider DPA + safety evals).
- **System card** for pred17ator as a whole (purpose, scope of use, oversight, evals, known failure modes).
- **Eval gates** locked to PRD KPIs: Critic ρ ≥ 0.7, CLIP ≥ 0.85, Safety P/R ≥ 0.95.
- **Drift monitoring**: weekly re-eval on golden set; if any KPI degrades > 5 %, auto-open SEV-2 + freeze relevant prompt/model promotion.

#### 22.2 NIST AI RMF mapping (GOVERN / MAP / MEASURE / MANAGE)

| Function | Implementation |
|----------|----------------|
| GOVERN-1 | This document + ADR ledger + AI Acceptable Use Policy |
| GOVERN-3 | Roles defined (Security Lead, Prompt Eng, DPO) |
| MAP-1 | Use-case context: solo creator content automation; non-high-risk per EU AI Act Annex III |
| MAP-3 | Tasks, capabilities, limitations documented per agent (Doc #2 §4) |
| MEASURE-2 | Eval pyramid Doc #9 + this §22.1 |
| MEASURE-4 | Continuous monitoring (Langfuse + Prom) |
| MANAGE-1 | Risk register (§26) + ADR superseding |
| MANAGE-4 | Incident handling §21 |

#### 22.3 EU AI Act classification
- **Risk tier:** *Limited risk* (Art. 50) — content marked as AI-generated; not Annex III high-risk.
- **GPAI obligations:** apply to upstream model providers, not pred17ator.
- **Transparency:** UI labels every published draft "AI-assisted"; user notice at first run; logs retain provenance.

#### 22.4 Human oversight
- Human Checkpoint = *human-in-the-loop* control as required by NIST AI RMF + EU AI Act Art. 14 mapping.
- Operator can override / abort at any iteration; UI exposes "kill switch" (halts all running graphs).

#### 22.5 Bias & fairness
- Counterfactual probes weekly; significant deltas trigger ADR.
- Multilingual evaluation (EN/ZH parity within ±10 % on quality KPIs).

---

### 23. Privacy DPIA (LINDDUN)

#### 23.1 Trigger
DPIA executed before any processing of `user_feedback_history`; refreshed annually or upon material change.

#### 23.2 DPIA artefact location
`docs/dpia/2026-Q2-pred17ator-dpia.md` — separate document; this §23 is the operative summary.

#### 23.3 Risk-rating (residual after controls)

| LINDDUN risk | Likelihood | Severity | Residual | Control(s) |
|-------------|:----------:|:--------:|:--------:|------------|
| Identifying via raw PII in trace | L | H | Low | §13 + §18 redactor |
| Linking across feedback entries | L | M | Low | single-user MVP; pseudonymous IDs Phase 2 |
| Disclosure via LLM provider | L | M | Low-Med | redact-by-default; SCCs |
| Non-compliance cross-border | L | H | Low | §14 SCCs/PIPL contract |
| Detecting via timing | VL | L | VLow | constant-time redaction |
| Unawareness | L | M | Low | privacy notice + DSR endpoints |
| Non-repudiation | VL | M | VLow | consent log |

All residual risks are **acceptable** under defined controls; revisit upon Phase 2 multi-tenant.

#### 23.4 DPIA approval
DPO sign-off; record stored in `docs/dpia/`. Triggers revision: new PII type, new provider region, multi-tenant launch, regulator inquiry.

---

### 24. Compliance Mapping

#### 24.1 Aggregate mapping table

| Requirement | Standard | This doc § / control |
|-------------|----------|----------------------|
| Information security policy | ISO 27001 A.5 | §2 + Doc #6 §1 |
| Asset management | ISO 27001 A.5.9-A.5.13 | §3 |
| Access control | ISO 27001 A.5.15-A.8.5; SOC 2 CC6 | §6 |
| Cryptography | ISO 27001 A.8.24; SOC 2 CC6.1 | §8 |
| Operations security | ISO 27001 A.8.6-A.8.16 | §9, §17, §19 |
| Communications security | ISO 27001 A.8.20-A.8.23 | §9 |
| System acquisition / dev | ISO 27001 A.8.25-A.8.34; NIST SSDF | §15, §16 |
| Supplier relations | ISO 27001 A.5.19-A.5.22 | §14, §22 |
| Incident management | ISO 27001 A.5.24-A.5.28; SOC 2 CC7 | §21 |
| Business continuity | ISO 27001 A.5.29-A.5.30 | §20 + Doc #11 §11 |
| Compliance | ISO 27001 A.5.31-A.5.36 | §13, §14, §23, §24 |
| AI Management | ISO 42001 | §22 |
| Privacy info mgmt | ISO 27701 | §13, §23 |
| AI Risk | NIST AI RMF + ISO 23894 | §22 |
| GDPR Articles 5/6/13/15-22/25/30/32/33/34/35/44 | GDPR | §13, §14, §17, §21, §23 |
| PIPL Articles 13/15/24/38/44/47/55/57 | PIPL | §13, §14, §17, §21, §23 |
| CCPA/CPRA notice + opt-out + delete | CCPA/CPRA | §13.4 |
| EU AI Act Art. 50 (transparency) | EU AI Act | §22.3 |
| OWASP LLM Top 10 | OWASP | §5.3 + §10 |
| MITRE ATLAS | MITRE | §5.4 |
| NIST CSF 2.0 (Govern/Identify/Protect/Detect/Respond/Recover) | NIST CSF | full doc — see §27 |
| SOC 2 TSC (Security/Availability/Confidentiality/Privacy/Processing Integrity) | AICPA TSC | full doc — see §27 |

#### 24.2 SOC 2 CC mapping highlights

| TSC CC | Control | Evidence |
|--------|---------|----------|
| CC1.x Control environment | RBAC, code of conduct | §6, Doc #6 |
| CC2.x Communication | this doc + ADR ledger | full |
| CC3.x Risk assessment | §5 threat model + §23 DPIA | full |
| CC4.x Monitoring | Prom + Langfuse + audit log | §17, §18 |
| CC5.x Control activities | All §-controls | full |
| CC6.x Logical access | OIDC + RBAC + MFA + step-up | §6 |
| CC7.x System operations | Runbook + IR | §21, Doc #11 |
| CC8.x Change management | CI/CD gates + ADR | §16, Doc #10 |
| CC9.x Risk mitigation | Vendor mgmt + DPIA | §14, §23 |

#### 24.3 NIST CSF 2.0 alignment

| Function | Coverage |
|----------|----------|
| **GV** Govern | §2 principles, §22 AI governance, §24 compliance, ADR ledger |
| **ID** Identify | §3 asset inventory, §5 threat model, §23 DPIA |
| **PR** Protect | §6–10, §13–16, §18, §20 |
| **DE** Detect | §17 audit, §18 traces, §19 vuln, §10.1 L4 canary |
| **RS** Respond | §21 IR + §10.3 fail-closed |
| **RC** Recover | §20 backups + Doc #11 §11 restore |

---

### 25. Phase 1 / 2 / 3 Security Evolution

| Control | Phase 1 (MVP, single VPS, Compose) | Phase 2 (multi-tenant, Compose+managed DB) | Phase 3 (K8s, scale, external reviewers) |
|---------|------------------------------------|--------------------------------------------|------------------------------------------|
| AuthN | Basic + TOTP | OIDC (Authelia) | OIDC + WebAuthn passkeys |
| Service mesh / mTLS | optional | required | required + SPIFFE/SPIRE |
| Secrets backend | SOPS+age | Vault / SOPS+age | KMS-backed Vault + HSM-stored age master |
| Egress control | LiteLLM proxy | + Squid | + NetworkPolicy + cilium L7 |
| Image policy | cosign verify | + Connaisseur | + Kyverno admission policies |
| Pentest | none external | annual external | quarterly + bug bounty |
| Compliance certifications | none | SOC 2 readiness | SOC 2 Type II + ISO 27001 + 42001 |
| Multi-tenant isolation | N/A | per-thread pseudonymous ID | namespace-per-tenant + per-tenant KMS keys |
| Backup WORM | optional | required | required + immutable |
| AI risk reviews | self-assessment | external advisor | independent audit |
| Distroless images | revisit | adopt | mandatory |
| KEV patch SLA | 24 h | 12 h | 4 h |

---

### 26. Open Security Risks & Deferred Items

| OQ-S | Item | Owner | Decision deadline |
|------|------|-------|-------------------|
| OQ-S-01 | Adopt distroless base image (Phase 2) | DevOps | Phase 2 kickoff |
| OQ-S-02 | Self-hosted Llama-Guard L3 vs. remote — trade latency vs. cost | Security Lead | end of Phase 1 |
| OQ-S-03 | Multi-tenant isolation model (namespace vs. cluster) | Architect | Phase 2 plan |
| OQ-S-04 | Bug-bounty programme rules | Security Lead | Phase 3 |
| OQ-S-05 | HSM-backed audit-log signing (current is software signature) | Security Lead | Phase 2 |
| OQ-S-06 | Continuous SOC 2 monitoring (Drata / Vanta) — vendor selection | Operator | Phase 2 |
| OQ-S-07 | Adoption of SBOM VEX statements (CSAF) for fast triage | Security Lead | Phase 2 |
| OQ-S-08 | Quantum-safe TLS (hybrid X25519+Kyber) | DevOps | when stable in Caddy/Traefik |
| OQ-S-09 | Pinecone region selection per tenant residency | Architect | Phase 3 |
| OQ-S-10 | Telegram/Slack/Discord webhook URL exposure mitigation (proxy gateway) | DevOps | Phase 2 |

#### 26.1 Accepted residual risks (with rationale)
- LLM-provider compromise (insider) — accepted via DPA + redact-by-default; mitigation cost prohibitive.
- Operator workstation compromise — accepted; recommendation: full-disk encryption + hardware key for SSH/Git signing.
- Kernel 0-day on host — accepted; mitigation: Phase 3 gVisor/Kata.

---

### 27. Traceability Matrix (PRD ↔ Threat ↔ Control ↔ Test)

#### 27.1 Master matrix (every PRD security clause → control → test)

| PRD anchor / clause                                                                        | Threat (§5) | Control(s) | Test/AT id |
|--------------------------------------------------------------------------------------------|-------------|------------|------------|
| §Security & Prompt-Injection Defense — pre-Supervisor guard                                | LLM01, AML.T0051 | §10 5-stack, P-30, sanitiser §13.2 | Doc #9 §10 redteam, AT-070..075 |
| §Security & Prompt-Injection Defense — tool-call validation                                | LLM07 | Pydantic Tool envelope, whitelist | Doc #7 §16 contract tests, AT-073 |
| §Security & Prompt-Injection Defense — Scout output sanitised                              | LLM01 indirect, AML.T0048 | §10 L1+L2 with `source="external_web"` | AT-074 |
| §WeChat Policy Engine — `wechat_policy_safe`                                               | content compliance | §12 dual-pass + golden CN set | AT-075, AT-076 |
| §WeChat Policy Engine — quarterly rule update                                              | drift | §12.2 cadence + ADR | governance review |
| §Observability — PII redaction before Langfuse                                             | LINDDUN-D, LLM06 | §13 + §18 PIIRedactionProcessor | AT-090..092 |
| §Observability — 10 % sampling                                                             | volume + privacy | §18.2 | AT-093 |
| §Observability — replay capability                                                         | forensics | LangGraph checkpoint, §21.4 | AT-095 |
| §Memory Layer — daily Chroma backup                                                        | T-D | §20 + Doc #11 §10 | AT-101 (restore drill) |
| §Memory Layer — weekly JSON export                                                         | T-D | §20 + Doc #11 §10 | AT-102 |
| §Memory Layer — `user_feedback_history` PII redacted                                       | LINDDUN-I | §13.2 BR-12 | AT-090 |
| §NFRs/Security — API keys encrypted at rest                                                | T-I, LLM05 | §7 SOPS+age + Docker secret | AT-103 |
| §NFRs/Security — data residency: no persistent storage outside user infra                  | non-compliance | §14.1 + §3 inventory | audit (manual quarterly) |
| §Cost Model — $20 hard cap                                                                 | LLM04 | LiteLLM cap + Supervisor pre-flight + Prom alert (3-layer) | AT-061, BudgetCapBreached alert |
| §Human Checkpoint & Supervisor Resilience — no auto-publish                                | LLM08 | §11 triple-gate + Publisher /readyz wired to Safety+Human | AT-080..082 |
| §Human Checkpoint & Supervisor Resilience — 30/60/120 timeout escalation                   | excessive agency | Notifier + state machine | AT-083 |
| §Error Handling & Resilience — fallback chain Grok-4 → Claude → Zhipu → MiniMax → DeepSeek | provider outage | LiteLLM fallback config | AT-104 |
| §Phase 1 KPIs — Critic Spearman ρ ≥ 0.7                                                    | quality | §22.1 eval gate | Doc #9 §11 |
| §Phase 1 KPIs — CLIP ≥ 0.85                                                                | quality | §22.1 eval gate | Doc #9 §11 |
| §Phase 1 KPIs — Safety P/R ≥ 0.95                                                          | safety | §22.1 + §12.1 | Doc #9 §11 |
| §Cycle Bounds 3/2/5/2                                                                      | DoS / cost bomb | Supervisor deterministic | AT-040 |
| §Configuration Versioning — prompts.lock + ADR                                             | tamper | Doc #8 + §15 signed commits | CI gate 12, 17 |
| §Single-writer invariant — `routing_decision`, `iteration_count`                           | LLM08 | Doc #7 §11 reducer | AT-105 |
| §Idempotency-key contract `f"{thread_id}:{stage}:{iteration}"`                             | LLM07 | Doc #7 §16 + §15 | AT-106 |
| §Python 3.13 enforcement                                                                   | supply-chain drift | Doc #6 six-layer pin + §15 | AT-107 |

#### 27.2 Coverage check
- **PRD anchors covered:** all of {Security & Prompt-Injection Defense, WeChat Policy Engine, Observability, Memory Layer, NFRs/Security, Cost Model, Human Checkpoint, Error Handling & Resilience, Cycle Bounds, Configuration Versioning, Phase 1 KPIs}.
- **OWASP LLM Top 10 (2025):** 9/10 directly mapped (LLM03 N/A — no training); 0 unmitigated.
- **STRIDE classes:** all 6 have ≥ 1 control + test.
- **LINDDUN classes:** all 7 have ≥ 1 control.
- **Orphan check:** zero security PRD clauses without a SC-NNN control + test pointer.

---

### Appendix A — Security Control Catalogue (SC-001 … SC-080)

> Each control is a *binding* requirement. CI/runtime probes verify each where automatable.

| SC | Family | Control | Auto-verifiable? |
|----|--------|---------|------------------|
| SC-001 | Auth | OIDC SSO (or Basic+TOTP MVP) on UI | partial (config lint) |
| SC-002 | Auth | TOTP enrolled for `operator` role | yes (login probe) |
| SC-003 | Auth | Step-up auth before publish-approval / secret-rotate | yes (E2E test) |
| SC-004 | Auth | Session JWT TTL 15 min | yes (integration test) |
| SC-005 | Auth | CSRF token on state-changing routes | yes (DAST) |
| SC-006 | Auth | Service-to-service RS256 JWT, aud-bound | yes (contract test) |
| SC-007 | Auth | JWKS rotation 30 d | yes (cron audit) |
| SC-008 | Authz | RBAC role matrix enforced | yes (policy unit tests) |
| SC-009 | Authz | Tool whitelist per agent | yes (Doc #7 §16 tests) |
| SC-010 | Crypto | TLS 1.3 only on inbound | yes (sslscan) |
| SC-011 | Crypto | At-rest age encryption for C2/C3 | yes (file-mode + ext check) |
| SC-012 | Crypto | LUKS2 host disk | yes (host probe) |
| SC-013 | Crypto | argon2id password hashing | yes (unit) |
| SC-014 | Crypto | RS256 / EdDSA JWT | yes (lint) |
| SC-015 | Crypto | OS CSPRNG only for security RNG | yes (semgrep) |
| SC-016 | Crypto | No banned algorithms | yes (bandit + ruff) |
| SC-017 | Secrets | SOPS+age for repo secrets | yes (pre-commit) |
| SC-018 | Secrets | Docker/K8s secret tmpfs mount mode 0400 | yes (Compose lint) |
| SC-019 | Secrets | No `*_KEY` env vars; `*_FILE` convention | yes (lint) |
| SC-020 | Secrets | gitleaks pre-commit + CI | yes |
| SC-021 | Secrets | trufflehog full-history on PR | yes |
| SC-022 | Secrets | LLM key rotation 90 d (Phase 1) | yes (audit-log query) |
| SC-023 | Secrets | Publisher token rotation 60 d | yes (audit-log query) |
| SC-024 | Secrets | age master Shamir 3-of-5 | annual drill |
| SC-025 | Secrets | Backup-key separation from runtime | yes (recipient diff) |
| SC-026 | Network | Default-deny egress + allow-list | yes (network probe) |
| SC-027 | Network | DNSSEC + DNS-rebinding guard | yes (unit) |
| SC-028 | Network | SSRF block-list for Scout | yes (unit) |
| SC-029 | Network | WAF OWASP CRS 4.0 PL2 | yes (request probe) |
| SC-030 | Network | Rate-limits 60/10/5 | yes (probe) |
| SC-031 | Output | Outbound secret-shape regex scrubber | yes (unit + integration) |
| SC-032 | Output | Canary-token echo detector | yes (redteam) |
| SC-033 | Output | Pydantic frozen-anchor byte-equality | yes (CI gate 17) |
| SC-034 | Output | LLM JSON-only structured output mode | yes (unit) |
| SC-035 | Output | No-auto-publish triple-gate | yes (E2E AT-080..082) |
| SC-036 | Output | Publisher /readyz wired to Safety + Human | yes (probe) |
| SC-037 | Injection | L1 source-tag wrap on every untrusted | yes (unit) |
| SC-038 | Injection | L2 sanitiser pipeline | yes (unit) |
| SC-039 | Injection | L3 P-30 classifier τ ≥ 0.85 | yes (eval) |
| SC-040 | Injection | L4 regex blocklist + Unicode Tag block | yes (unit) |
| SC-041 | Injection | L5 tool-envelope + output schema | yes (contract) |
| SC-042 | Injection | Injection-Guard /healthz on critical path | yes (probe) |
| SC-043 | Injection | Weekly redteam suite ≥ 95 % block | yes (CI nightly) |
| SC-044 | Safety | Safety P ≥ 0.95, R ≥ 0.95 | yes (eval) |
| SC-045 | Safety | Confidence ECE ≤ 0.05 | yes (eval) |
| SC-046 | Safety | WeChat dual-pass + human review on disagreement | yes (E2E) |
| SC-047 | Safety | Cycle Bounds 3/2/5/2 enforced | yes (state-machine test) |
| SC-048 | Safety | $20 hard cap (LiteLLM + Supervisor + Prom) | yes (E2E AT-061) |
| SC-049 | PII | Write-time redaction (regex+NER+LLM) | yes (unit + property tests) |
| SC-050 | PII | RawFeedbackBuffer ≤ 24 h | yes (unit) |
| SC-051 | PII | DSR endpoints (access/erase/portability) | yes (E2E) |
| SC-052 | PII | Redaction event audit-logged (counts only) | yes (audit-log query) |
| SC-053 | PII | No raw PII in logs/traces | yes (regex scrubber + sample audit) |
| SC-054 | PII | Opt-in raw-PII flag with consent banner | yes (UI test) |
| SC-055 | Residency | All durable storage user-controlled | manual quarterly |
| SC-056 | Residency | DPA + SCCs/PIPL contract recorded per provider | manual quarterly |
| SC-057 | Residency | Pinecone region pin (Phase 3) | yes (config) |
| SC-058 | Supply-chain | SLSA L3 provenance + cosign verify | yes (deploy gate) |
| SC-059 | Supply-chain | SBOM (CycloneDX) attached + signed | yes (CI) |
| SC-060 | Supply-chain | Distroless or `slim` digest-pinned base | yes (lint) |
| SC-061 | Supply-chain | Container non-root + cap_drop ALL + read-only rootfs | yes (probe) |
| SC-062 | Supply-chain | License allow-list enforced | yes (CI) |
| SC-063 | Supply-chain | Model SHA-256 pin + verify on start | yes (init log) |
| SC-064 | CI | Branch protection: signed + reviewed + gates green | yes (GH config) |
| SC-065 | CI | OIDC federation; no static deploy keys | yes (audit) |
| SC-066 | CI | All 17 pipeline gates pass | yes |
| SC-067 | CI | CODEOWNERS for security-sensitive paths | yes |
| SC-068 | Audit | Hash-chained append-only audit log | yes (unit + replay) |
| SC-069 | Audit | OpenTimestamps daily anchor | yes (cron) |
| SC-070 | Audit | 7-year retention regulated; off-site mirror | yes (storage probe) |
| SC-071 | Logs | structlog secret scrubber | yes (unit) |
| SC-072 | Traces | PIIRedactionProcessor before Langfuse | yes (unit) |
| SC-073 | Traces | 10 % sampling prod, 100 % errors | yes (config) |
| SC-074 | VulnMgmt | KEV patch SLA 24 h | yes (cron) |
| SC-075 | VulnMgmt | Quarterly internal redteam | yes (CI nightly cumulative) |
| SC-076 | Backup | age + restic + WORM | yes (probe) |
| SC-077 | Backup | Nightly restore drill | yes (CI nightly) |
| SC-078 | IR | SEV-1 page + breach-notification timers | yes (alertmanager) |
| SC-079 | AI Gov | Model + system cards published | manual review |
| SC-080 | AI Gov | KPI drift monitor + auto-freeze on > 5 % | yes (cron) |

---

### Appendix B — STRIDE × Asset Threat-Model Worksheet (excerpt)

| Asset | S | T | R | I | D | E | Top control |
|-------|---|---|---|---|---|---|-------------|
| A-01 LLM keys | M-OIDC | low | — | **scrubber + sanitiser** | rate-limit | non-root | §7 |
| A-02 Publisher tokens | M-OIDC | low | — | scrubber | rate-limit | non-root | §7, §21 |
| A-03 Chroma | low | LUKS+age | low | egress allow-list | replicas+backup | non-root | §20 |
| A-04 Raw feedback (24h) | n/a | tmpfs only | — | **redactor** | — | tmpfs | §13 |
| A-05 Postgres | role-based | LUKS+age | audit | DB role least-priv | PITR | non-root | §6, §20 |
| A-06 Langfuse | OIDC | LUKS | audit | **redactor pre-export** | DB backup | non-root | §18 |
| A-07 Audit log | OIDC | append-only + chattr +a | hash chain | ACL | mirror | non-root | §17 |
| A-08 Prompt lockfile | git signing | git signing | commit log | repo perms | git | — | §15 |
| A-09 Configs | OIDC + Shamir | SOPS | git log | SOPS | git mirror | non-root | §7 |
| A-10 Backups | OIDC | WORM | hash chain | age separate key | off-site | non-root | §20 |
| A-12 Visuals | OIDC | LUKS | log | egress allow-list | local FS | non-root | §15 |

(Full worksheet maintained as a living artefact under `docs/threat-model/stride-worksheet.md`; this appendix is the snapshot.)

---

### Appendix C — Glossary delta

| Term | Meaning in this document |
|------|--------------------------|
| **C0..C4** | Data classification tiers (§3.1) |
| **Z-0..Z-4** | Trust-zone identifiers (§4.1) |
| **BC-NN** | Boundary control id (§4.3) |
| **SC-NNN** | Security control id (Appendix A) |
| **DSR** | Data-Subject Request (GDPR/PIPL/CCPA right) |
| **DPA** | Data Processing Agreement |
| **SCC** | Standard Contractual Clauses (GDPR cross-border) |
| **DPIA** | Data Protection Impact Assessment (GDPR Art. 35) |
| **KEV** | Known Exploited Vulnerabilities (CISA) |
| **SLSA** | Supply-chain Levels for Software Artifacts |
| **SBOM** | Software Bill of Materials |
| **CSAF/VEX** | Common Security Advisory Framework / Vulnerability Exploitability eXchange |
| **MFA / TOTP / WebAuthn** | Multi-factor / time-based OTP / passkey-grade auth |
| **age** | Modern asymmetric file-encryption tool used inside SOPS |
| **SOPS** | Mozilla Secrets Operations: encrypted key/value files in Git |
| **Cosign / Sigstore / Fulcio / Rekor** | Signing / transparency-log infrastructure |
| **gVisor / Kata** | Sandbox runtimes for stronger container isolation (Phase 3) |
| **Authelia / Keycloak** | OIDC providers usable for `operator` SSO |
| **Connaisseur / Kyverno** | K8s admission policy enforcers |
| **PIPL** | Personal Information Protection Law (CN 2021) |
| **CAC** | Cyberspace Administration of China |
| **WORM** | Write-Once-Read-Many (immutable storage) |
| **ECE** | Expected Calibration Error (model probability calibration metric) |

---

*End of document — pred17ator Security & Compliance Specification v1.0.*
