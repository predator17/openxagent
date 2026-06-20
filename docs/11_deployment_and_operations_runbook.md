<!-- Doc version: 1.2 · Last updated: 2026-05-06 · Status: Implementation-ready (Phase 1) · Owner: DevOps / Lead Engineer · Source of truth: PRD v1.4 + HLD v1.2 + Pipeline Spec v1.1 + Feature Spec v1.1 + UI Spec v1.1 + Standards v1.2 + Contract Spec v1.2 + Prompt Catalog v1.2 + Test Plan v1.2 + ADRs v1.2 -->
<!-- v1.2 changelog: tooling baseline LangGraph 0.6+ → **1.1+** (the 2026 stable line; see ADR-0029); operational behaviour unchanged. -->
<!-- v1.1 changelog: source-of-truth chain advanced to PRD v1.4 + dependent v1.1 docs; the "Daily Chroma backup + weekly JSON export" hard-rule (Hard rules #5) is the single operational mirror of PRD v1.4 §Memory Layer line 113; all other operational behaviour is unchanged. -->
# Deployment & Operations Runbook — pred17ator

> **Scope.** Document **#11** of the project inventory. The authoritative, *executable-by-an-on-call-engineer* guide for installing, operating, scaling, monitoring, backing up, restoring, upgrading, and incident-handling **pred17ator** in every environment from a developer laptop to a single-VPS Docker Compose deployment to a 50-runs/day Kubernetes cluster. Every command in this runbook is copy-paste-ready, idempotent, and gated by an explicit success check.
>
> **Fidelity rule.** Every section traces to a PRD anchor (§Tech Stack, §NFRs, §Memory Layer, §Observability, §Error Handling & Resilience, §Human Checkpoint & Supervisor Resilience, §Cost Model, §Security), an HLD §, a Pipeline Spec §, an ADR (`ADR-NNNN`), or a Feature/AT id. On conflict: **PRD > HLD > Pipeline Spec > Feature Spec > Contract Spec > Prompt Catalog > Test Plan > ADRs > this document**.
>
> **Hard rules.** (1) **No-auto-publish** is a deployment-level invariant — Publisher containers MUST refuse to start if the Human Checkpoint service is unhealthy (PRD §Human Checkpoint & Supervisor Resilience). (2) **$20 hard cost cap per campaign** is enforced by the LiteLLM proxy — operators MUST NOT bypass it. (3) **PII redaction** runs *before* Langfuse export (PRD §Observability). (4) **Secrets never enter Git, plaintext env files, image layers, or trace payloads** (PRD §Security; ADR-0017). (5) **Daily Chroma backup + weekly JSON export** are non-negotiable (PRD §Memory Layer). (6) Every deployment MUST pin Python **3.13.13** end-to-end (Doc #6 §3; ADR-0010).
>
> **Audience.** DevOps engineers, on-call SREs, the solo creator self-hosting on a VPS, security reviewers verifying defence-in-depth, future AI coding agents performing automated remediation.
>
> **Tooling baseline.** Docker 27+ · Docker Compose v2.30+ · Kubernetes 1.32+ (optional Phase 3) · Helm 3.16+ · `uv` 0.11.10+ (ADR-0030) · Python 3.13 · LangGraph 1.1+ (the 2026 stable line; `langgraph>=1.1,<2.0`) · Langfuse 3.x (self-hosted) · Prometheus 2.55+ · Grafana 11+ · Loki 3.2+ · OpenTelemetry Collector 0.110+ · LiteLLM proxy 1.50+ · Caddy 2.8+ (TLS, MVP) · Traefik 3+ (K8s) · `restic` 0.17+ (off-site backup) · `age` 1.2+ (encryption at rest) · `sops` 3.9+ (secret encryption) · GitHub Actions.
>
> **Phase-1 actual (2026-06-20):** The Docker/K8s stack above is the
> **production target** (not yet implemented). The current MVP runs with
> **`uv` + Streamlit only** — no Docker, no Compose, no K8s. Launch:
> `uv run streamlit run src/pred17ator/ui/app.py --server.port 8501`.
> See `README.md` → Getting Started for the actual quickstart.

---

### 1. Document Map & Reading Order

| § | Section | Question Answered |
|---|---------|-------------------|
| 2  | Operating Principles & SRE North-Star | "What does *operational excellence* mean here?" |
| 3  | Environment Matrix | "Which environments exist and what differs?" |
| 4  | Reference Topology Diagrams | "How are containers wired?" |
| 5  | Prerequisites & Host Sizing | "What hardware/OS do I need?" |
| 6  | Bootstrap — First-Time Install (≤ 30 min) | "How do I stand it up from zero?" |
| 7  | Configuration Management & Secrets | "Where do configs and secrets live?" |
| 8  | Service Catalogue & Healthchecks | "What runs and how do I probe it?" |
| 9  | Daily Operations (start/stop/status/logs) | "What are the everyday commands?" |
| 10 | Backup Strategy (Chroma + Postgres + configs) | "How do I avoid data loss?" |
| 11 | Restore & Disaster Recovery (RTO/RPO) | "How do I recover within SLOs?" |
| 12 | Upgrade & Rollback Procedures | "How do I roll forward/back safely?" |
| 13 | Scaling — Vertical, Horizontal, Kubernetes | "How do I grow past 5 sessions / 50 runs/day?" |
| 14 | Monitoring & Observability Stack | "How do I see what's happening?" |
| 15 | Alerting Rules & On-Call Runbook | "What pages me and what do I do?" |
| 16 | Cost Control & Budget Enforcement | "How is the $20 cap actually enforced?" |
| 17 | Security Hardening & Patch Cadence | "How do I keep it locked down?" |
| 18 | Human Checkpoint Operations | "How do I keep the human gate healthy?" |
| 19 | LLM Provider Failover & Rate-Limit Playbook | "What if Grok-4 is down?" |
| 20 | Memory Layer Operations (Chroma → Pinecone) | "How do I migrate without downtime?" |
| 21 | Publisher Operations (Medium/WeChat/X) | "How do I rotate publisher tokens?" |
| 22 | Incident Response & Post-Mortems | "How do I run a SEV-1?" |
| 23 | Maintenance Windows & Change Management | "How do I make changes safely?" |
| 24 | Phase 1 / 2 / 3 Operational Evolution | "What changes per phase?" |
| 25 | Runbook Catalogue (RB-01 … RB-30) | "Quick reference for common ops" |
| 26 | Open Operational Questions | "What is deferred?" |
| 27 | Traceability Matrix (PRD ↔ NFR ↔ Runbook) | "Where is each NFR enforced?" |
| A  | Appendix A — Reference `docker-compose.yml` skeleton | — |
| B  | Appendix B — Reference Prometheus alert rules + Grafana dashboards | — |
| C  | Appendix C — Glossary delta | — |

---

### 2. Operating Principles & SRE North-Star

#### 2.1 North-star statement
> *"Boring is beautiful: every operation is reproducible, observable, reversible, and cost-bounded — even when executed by a tired solo operator at 2 a.m."*

#### 2.2 Five operating principles

| # | Principle | Mechanism |
|---|-----------|-----------|
| O-01 | **Reproducible from Git** | Every artefact (image digest, config hash, prompt lockfile, ADR id) recorded in `deploy/manifest.json` per release; rollbacks are a `git checkout && make deploy`. |
| O-02 | **Observable by default** | Structured JSON logs (`structlog`), OTel traces, Prometheus metrics, and Langfuse LLM traces are wired before the first request — never bolted on later. |
| O-03 | **Reversible & two-door** | Any change with `Reversibility=Type-1` (one-way door) requires an ADR + maintenance window; everything else is feature-flagged and rollback-ready in ≤ 5 min. |
| O-04 | **Cost-bounded at the proxy** | $20/campaign cap is enforced *outside* agent code by LiteLLM tags + budget hooks; agents cannot exceed it even if buggy. |
| O-05 | **Fail safe, not silent** | Publisher fails *closed* on safety/human-gate uncertainty; alerts page humans rather than auto-recovering destructively. |

#### 2.3 Service-Level Objectives (SLOs)

| SLO | Target | Window | Error Budget | Source |
|-----|--------|--------|--------------|--------|
| Availability (chat UI + Supervisor) | 99.5 % | 30 d rolling | ~3 h 36 min | PRD §NFRs |
| Full-cycle latency p50 (no video) | ≤ 12 min | 7 d | 5 % | PRD §KPIs |
| Full-cycle latency p50 (committed) | ≤ 45 min | 7 d | 5 % | PRD §NFRs |
| Cost per piece p95 | ≤ $12 | monthly | 10 % | PRD §Cost Model |
| Hard cost cap breaches | 0 | always | 0 | PRD §NFRs (hard) |
| Human-gate notification SLA | < 30 s | 30 d | 1 % | US-04 / AT-004 |
| Backup success rate | 100 % | 30 d | 0 | PRD §Memory Layer |
| Safety bypass / no-auto-publish breaches | 0 | always | 0 | PRD §Cycle Bounds (hard) |

---

### 3. Environment Matrix

> **Phase-1 note (2026-06-20):** The current MVP runs **without Docker** —
> just `uv run streamlit run src/pred17ator/ui/app.py`. The Docker
> Compose / Kubernetes topology below is the **target architecture** for
> production VPS deployment (future phase). The `compose.dev.yml` and
> `compose.prod.yml` files referenced here are **not yet created**.

| Env | Purpose | Host | Compose/K8s | Data | LLM keys | Notes |
|-----|---------|------|-------------|------|----------|-------|
| `local-dev` | Engineer laptop | macOS/Linux 16 GB | `docker compose -f compose.dev.yml` | ephemeral | dev keys, $1 cap | Hot-reload Streamlit; Langfuse local. |
| `ci-fast` | PR gate | GH-hosted runner | `compose.ci.yml` | ephemeral | **none** (mocked LLMs) | Frozen-replay tests; no external calls. |
| `ci-eval` | Nightly eval | GH-hosted runner | `compose.ci.yml` + `eval` profile | seeded fixtures | sandbox keys, $5 cap | Critic/Safety/CLIP regressions. |
| `staging` | Pre-prod canary | 4 vCPU / 8 GB VPS | `compose.staging.yml` | snapshot of prod | staging keys, $10 cap | Identical image digests to prod. |
| `prod-mvp` | **Phase 1/2** single VPS | 8 vCPU / 16 GB / 200 GB SSD | `compose.prod.yml` | persistent volumes + backups | prod keys, $20 cap | Caddy TLS, daily backups, Langfuse self-hosted. |
| `prod-k8s` | **Phase 3** scale-out | K8s ≥ 3 nodes / 24 vCPU / 48 GB | Helm chart `charts/pred17ator` | Postgres + Chroma StatefulSet (or Pinecone) | prod keys, per-tenant caps | HPA, PDB, network policies, mTLS. |

---

### 4. Reference Topology Diagrams

#### 4.1 Phase 1/2 — Single-host Docker Compose (MVP)

```mermaid
flowchart LR
    subgraph Edge
        CADDY[Caddy<br/>TLS + auth]
    end
    subgraph App
        UI[Streamlit UI<br/>:8501]
        ORCH[LangGraph Orchestrator<br/>:8000]
        LITELLM[LiteLLM Proxy<br/>:4000<br/>budget cap]
    end
    subgraph Data
        PG[(Postgres<br/>checkpointer)]
        CHROMA[(Chroma<br/>vector DB)]
        REDIS[(Redis<br/>idempotency cache)]
    end
    subgraph Observability
        LF[Langfuse<br/>:3000]
        PROM[Prometheus]
        GRAF[Grafana]
        LOKI[Loki]
        OTEL[OTel Collector]
    end
    USER[User browser] --> CADDY
    CADDY --> UI
    UI <--> ORCH
    ORCH --> LITELLM
    LITELLM --> EXT[(External LLM<br/>OpenRouter / Grok / Anthropic)]
    ORCH --> PG
    ORCH --> CHROMA
    ORCH --> REDIS
    ORCH --> OTEL
    LITELLM --> OTEL
    OTEL --> PROM
    OTEL --> LOKI
    OTEL --> LF
    PROM --> GRAF
    LOKI --> GRAF
    classDef hard fill:#3a0a0a,stroke:#ff5577,color:#fff
    class LITELLM,LF hard
```

#### 4.2 Phase 3 — Kubernetes

```mermaid
flowchart LR
    subgraph Ingress
        TRAEFIK[Traefik<br/>mTLS]
    end
    subgraph App[Deployment]
        UI2[ui Deploy x2]
        ORCH2[orchestrator Deploy x3<br/>HPA cpu70]
        LL2[litellm Deploy x2]
    end
    subgraph Stateful
        PG2[(Postgres StatefulSet<br/>+ WAL archive)]
        CH2[(Chroma StatefulSet<br/>or Pinecone SaaS)]
        RD2[(Redis StatefulSet)]
    end
    subgraph Obs[Observability]
        LF2[Langfuse]
        PROM2[Prometheus + Thanos]
        LOKI2[Loki]
        TEMPO[Tempo]
    end
    TRAEFIK --> UI2 --> ORCH2 --> LL2
    ORCH2 --> PG2
    ORCH2 --> CH2
    ORCH2 --> RD2
    ORCH2 --> TEMPO
    LL2 --> LF2
```

---

### 5. Prerequisites & Host Sizing

#### 5.1 MVP single-VPS (Phase 1/2)

| Resource | Minimum | Recommended | Why |
|----------|---------|-------------|-----|
| vCPU | 4 | **8** | Concurrent agent calls, CLIP scoring, Langfuse. |
| RAM | 8 GB | **16 GB** | Chroma in-process + Postgres + Langfuse + Streamlit. |
| Disk (SSD) | 80 GB | **200 GB** | Backups (90 d × ~300 MB), traces (10 % sample, 30 d). |
| Network | 100 Mbps | 1 Gbps | LLM streaming + media uploads. |
| OS | Debian 12 / Ubuntu 24.04 LTS | Ubuntu 24.04 LTS | Kernel ≥ 6.6 for cgroup v2. |
| Public ports | 443/tcp | 443/tcp only | Caddy terminates TLS; everything else internal. |

#### 5.2 Required host packages

```bash
# Ubuntu 24.04 — run once as root
apt-get update
apt-get install -y ca-certificates curl gnupg lsb-release ufw fail2ban unattended-upgrades \
                   restic age sops jq make git
# Docker Engine + Compose v2 (official repo)
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | gpg --dearmor -o /etc/apt/keyrings/docker.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
      https://download.docker.com/linux/ubuntu $(lsb_release -cs) stable" \
  > /etc/apt/sources.list.d/docker.list
apt-get update && apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
# Firewall: only 443 + ssh
ufw default deny incoming && ufw allow 22/tcp && ufw allow 443/tcp && ufw --force enable
# Auto-security-updates
dpkg-reconfigure -f noninteractive unattended-upgrades
```

**Success check:**

```bash
docker --version          # >= 27
docker compose version    # >= v2.30
ufw status | grep -E "443|22"  # both ALLOW
```

---

### 6. Bootstrap — First-Time Install (≤ 30 min)

> **Goal.** From a freshly-provisioned VPS to a fully running, observable, backed-up `prod-mvp` accepting its first chat.

#### 6.1 Step-by-step

```bash
# 1. Create operator user (no root for app)
adduser --disabled-password --gecos "" pred && usermod -aG docker pred
sudo -iu pred

# 2. Clone repo at a tagged release
git clone https://github.com/<org>/pred17ator.git && cd pred17ator
git checkout v1.0.0   # MUST be a signed, annotated tag

# 3. Generate per-host age key for SOPS
age-keygen -o ~/.config/sops/age/keys.txt
chmod 600 ~/.config/sops/age/keys.txt

# 4. Decrypt prod secrets bundle (committed as .enc)
sops -d deploy/secrets/prod.enc.yaml > .env.prod   # 0600
chmod 600 .env.prod

# 5. Verify image digests against deploy/manifest.json (supply-chain check)
make verify-images   # fails CI if any image digest drifts from the signed manifest

# 6. Pull & start
docker compose -f compose.prod.yml --env-file .env.prod pull
docker compose -f compose.prod.yml --env-file .env.prod up -d

# 7. Wait for healthy
make wait-healthy TIMEOUT=300   # blocks until all healthchecks green

# 8. Run smoke E2E (frozen replay)
make smoke-e2e

# 9. Schedule backups
sudo cp deploy/cron/pred17ator-backup /etc/cron.d/
```

#### 6.2 Success criteria (all MUST pass)

| Check | Command | Expected |
|-------|---------|----------|
| All containers healthy | `docker compose ps` | every row `Up (healthy)` |
| Streamlit reachable | `curl -fsS https://<host>/healthz` | `200 ok` |
| Orchestrator graph compiles | `curl -fsS http://localhost:8000/internal/graph/compile` | `{"ok":true,"checksum":...}` |
| LiteLLM cap active | `curl -fsS http://localhost:4000/budget` | `{"hard_cap":20.00,...}` |
| Langfuse ingesting | `curl -fsS http://localhost:3000/api/public/health` | `{"status":"ok"}` |
| Chroma persistent | `docker volume inspect pred_chroma_data` | non-empty |
| Backup cron present | `ls /etc/cron.d/pred17ator-backup` | exists |

---

### 7. Configuration Management & Secrets

#### 7.1 Configuration layout (immutable per release)

```
deploy/
├── compose.prod.yml          # service graph, image digests pinned
├── compose.staging.yml
├── compose.dev.yml
├── compose.ci.yml
├── manifest.json             # signed: image digests, prompt lockfile, ADR ids
├── secrets/
│   ├── prod.enc.yaml         # SOPS+age-encrypted; committed
│   ├── staging.enc.yaml
│   └── .sops.yaml            # creation rules (age recipients per env)
├── cron/pred17ator-backup    # cron stanza
└── helm/                     # Phase 3 only
config/
├── routing-v1.0.yaml         # Supervisor rules (PRD §Supervisor Design)
├── safety-cn.yaml            # WeChat policy + CN classifier (PRD §WeChat Policy Engine)
├── llm-routing-v1.0.yaml     # model routing (Doc #6 §15)
├── budget-v1.0.yaml          # $6–12 / $20 cap, 80 % warn (PRD §NFRs)
├── notifications-v1.0.yaml   # Telegram/Discord/Slack/email (PRD §Human Checkpoint)
├── prompts.lock.yaml         # frozen prompt set (Doc #8 §2.4)
└── CHANGELOG-config.md       # mandatory per change (PRD §Configuration Versioning)
prompts/v1.0/                 # Doc #8
```

**Rules** (`MUST`):
- All YAML files SemVer-named; **no in-place mutation** — bump filename or commit a new version row.
- `CHANGELOG-config.md` and `CHANGELOG-prompts.md` updated in the same PR (CI gate).
- `manifest.json` signed with `cosign` and verified at boot (`make verify-images`).
- Container `env` MUST come *only* from the SOPS-decrypted file; no `docker run -e SECRET=...`.

#### 7.2 Secret taxonomy & storage

| Secret | Storage | Rotation | Owner |
|--------|---------|----------|-------|
| OpenRouter / Grok / Anthropic / Zhipu / MiniMax / DeepSeek API keys | SOPS+age, `prod.enc.yaml` → Docker secret | 90 d (or on suspicion) | DevOps |
| Medium / WeChat / X publisher tokens | Docker secret + per-platform vault entry | 30 d (Medium), 90 d (WeChat per platform), 60 d (X) | DevOps |
| Postgres password | SOPS, mounted `/run/secrets/pg_pwd` | 180 d | DevOps |
| Langfuse self-host JWT secret | SOPS | 365 d | DevOps |
| Telegram/Discord/Slack webhooks | SOPS | on compromise | DevOps |
| Backup encryption key (`age` recipient) | offline (printed + hardware token) | never (key history kept) | Owner-only |
| TLS cert | Caddy auto (Let's Encrypt) | 60 d auto | Caddy |

**Forbidden:**
- Plaintext `.env` in Git (pre-commit `detect-secrets` blocks it in Phase 0; `gitleaks` added Phase 2+ per Doc #12 §16.3).
- Secrets in image layers (CI runs `dive` + `trufflehog` on built images).
- Secrets in OTel/Langfuse spans (PII redactor strips matching regex before export — PRD §Observability).

#### 7.3 Rotating an LLM API key (RB-07)

```bash
# 1. Add new key as secondary in SOPS file (keep old one)
sops deploy/secrets/prod.enc.yaml      # edits in $EDITOR
# 2. Re-deploy LiteLLM only (orchestrator stays up)
docker compose -f compose.prod.yml --env-file .env.prod up -d --no-deps litellm
# 3. Verify both keys work
curl -fsS http://localhost:4000/health/keys | jq
# 4. After 24 h with no errors, remove old key, redeploy
```

---

### 8. Service Catalogue & Healthchecks

| Service | Image (digest pinned) | Port | Healthcheck | Restart | Depends-on |
|---------|----------------------|------|-------------|---------|------------|
| `caddy` | `caddy:2.8-alpine@sha256:…` | 80/443 | `caddy validate` + `/healthz` | always | ui |
| `ui` (Streamlit) | `ghcr.io/<org>/pred17ator-ui:1.0.0@sha256:…` | 8501 | `GET /_stcore/health` 200 | on-failure:5 | orchestrator |
| `orchestrator` (LangGraph) | `ghcr.io/<org>/pred17ator-orch:1.0.0@sha256:…` | 8000 | `GET /healthz` 200 + `GET /readyz` (graph compiled, checkpointer reachable) | on-failure:5 | postgres, chroma, redis, litellm |
| `litellm` | `ghcr.io/berriai/litellm:v1.50@sha256:…` | 4000 | `GET /health` 200 + `GET /budget` matches `budget-v1.0.yaml` | on-failure:5 | — |
| `postgres` | `postgres:16-alpine@sha256:…` | 5432 (internal) | `pg_isready` | always | — |
| `chroma` | `chromadb/chroma:0.5.x@sha256:…` | 8001 (internal) | `GET /api/v1/heartbeat` | always | — |
| `redis` | `redis:7-alpine@sha256:…` | 6379 (internal) | `redis-cli PING` | always | — |
| `langfuse-web` + `langfuse-worker` | `langfuse/langfuse:3@sha256:…` | 3000 | `GET /api/public/health` | on-failure:5 | postgres, clickhouse |
| `clickhouse` (Langfuse v3) | `clickhouse/clickhouse-server:24.x@sha256:…` | 9000 internal | `clickhouse-client --query "SELECT 1"` | always | — |
| `prometheus` | `prom/prometheus:v2.55@sha256:…` | 9090 internal | `/-/healthy` | always | — |
| `grafana` | `grafana/grafana:11@sha256:…` | 3001 internal | `/api/health` | always | prometheus, loki |
| `loki` | `grafana/loki:3.2@sha256:…` | 3100 internal | `/ready` | always | — |
| `otel-collector` | `otel/opentelemetry-collector-contrib:0.110@sha256:…` | 4317/4318 internal | `:13133/` | always | prometheus, loki, langfuse |

**Hard-rule wiring (no-auto-publish):** the `orchestrator` `/readyz` returns `503` if (a) the human-checkpoint notifier (Telegram/Discord/Slack) is unreachable, or (b) the Safety Agent service-tag is unhealthy; in that state Publisher tool calls raise `HumanGateBypassError` (Doc #7 §22) and CI blocks any image that disables this guard.

---

### 9. Daily Operations

| Task | Command | Notes |
|------|---------|-------|
| Status | `docker compose -f compose.prod.yml ps` | All `Up (healthy)`. |
| Tail logs | `docker compose logs -f --since=10m orchestrator` | JSON, pipe to `jq`. |
| Restart one service | `docker compose up -d --no-deps --force-recreate <svc>` | Zero-impact on others. |
| Pause campaigns (cost incident) | `curl -X POST http://localhost:4000/admin/freeze -H "X-Admin: $TOKEN"` | LiteLLM rejects new spend; UI shows banner. |
| Resume | `curl -X POST http://localhost:4000/admin/unfreeze ...` | Operator sign-off required. |
| Force a graph replay from a checkpoint | `make replay THREAD=<thread_id> FROM=<checkpoint_id>` | Idempotent (idempotency keys preserved). |
| Drain (graceful stop) | `make drain TIMEOUT=600` | Refuses new sessions; waits for in-flight to checkpoint. |
| Stop | `docker compose down` | Volumes preserved. |
| Full wipe (DESTRUCTIVE — staging only) | `docker compose down -v` | Requires `CONFIRM=YES_WIPE`. |

---

### 10. Backup Strategy

PRD §Memory Layer mandates *daily Chroma snapshot + weekly full JSON export*. We extend it to cover Postgres (LangGraph checkpointer, Langfuse), configs, and prompt lockfile.

#### 10.1 What is backed up

| Artefact | Method | Frequency | Retention | Encryption | Off-site |
|----------|--------|-----------|-----------|------------|----------|
| Chroma collections | `chroma export` → `tar.gz` to `./backups/chroma_YYYYMMDD.tar.gz` | daily 02:00 local | 30 d local + 90 d off-site | `age -r $RECIPIENT` | `restic` to S3-compatible |
| Chroma full JSON | `python -m pred17ator.scripts.chroma_export_json` | weekly Sun 02:30 | 26 weeks | `age` | `restic` |
| Postgres (orchestrator + Langfuse) | `pg_basebackup` + WAL archive | base nightly 02:15, WAL continuous | 7 d PITR + 30 d off-site | `age` | `restic` |
| `config/` + `prompts/` + `manifest.json` | `git bundle create` | per release tag | forever (git history) | inherits Git | GitHub + mirror |
| Langfuse ClickHouse | `clickhouse-backup create` | daily 03:00 | 14 d | `age` | `restic` |
| Audit log (`logs/audit-*.jsonl`) | `restic backup` | hourly | 365 d | `age` | `restic` |

**RPO targets:** Chroma ≤ 24 h, Postgres ≤ 5 min (WAL), audit log ≤ 1 h.

#### 10.2 Backup script entry points

```bash
# Daily
/usr/local/bin/pred17ator-backup-daily.sh
#  ├── chroma snapshot → ./backups/chroma_$(date +%F).tar.gz.age
#  ├── pg_basebackup   → ./backups/pg/base_$(date +%F)
#  ├── clickhouse-backup create
#  └── restic backup --tag daily ./backups /var/lib/pred17ator/audit

# Weekly
/usr/local/bin/pred17ator-backup-weekly.sh
#  └── full JSON export of every Chroma collection → ./backups/json/

# Cron stanza (deploy/cron/pred17ator-backup)
0 2 * * *  pred /usr/local/bin/pred17ator-backup-daily.sh   >> /var/log/pred17ator/backup.log 2>&1
30 2 * * 0 pred /usr/local/bin/pred17ator-backup-weekly.sh  >> /var/log/pred17ator/backup.log 2>&1
```

#### 10.3 Backup verification (mandatory)

- Every script ends with `restic check --read-data-subset=5%` weekly.
- A nightly **restore drill** spins up a throwaway `restore-test` profile, restores the previous day's snapshot, and runs `make smoke-e2e`. Drill failure pages on-call (alert `BackupRestoreDrillFailed`).
- Backup success metric `pred17ator_backup_success_total{kind="..."}` exported to Prometheus; SLO 100 %.

---

### 11. Restore & Disaster Recovery

#### 11.1 Targets

| Class | RTO | RPO | Procedure |
|-------|-----|-----|-----------|
| Single service crash | ≤ 2 min | 0 | `docker compose up -d --force-recreate <svc>` |
| Corrupt Chroma volume | ≤ 30 min | ≤ 24 h | RB-11 |
| Postgres corruption | ≤ 60 min | ≤ 5 min (WAL) | RB-12 |
| Full host loss | ≤ 4 h | ≤ 24 h | RB-13 (rebuild from `manifest.json` + restic restore) |
| Region/provider loss | ≤ 24 h | ≤ 24 h | RB-14 (restic restore to alt provider) |

#### 11.2 RB-11 — Restore Chroma from snapshot

```bash
docker compose stop orchestrator chroma
age -d -i ~/.config/sops/age/keys.txt \
    backups/chroma_2026-05-03.tar.gz.age | tar -xzf - -C /var/lib/pred17ator/chroma-restore
docker run --rm -v pred_chroma_data:/data -v /var/lib/pred17ator/chroma-restore:/r alpine \
    sh -c "rm -rf /data/* && cp -a /r/. /data/"
docker compose up -d chroma orchestrator
make smoke-e2e            # MUST pass
```

#### 11.3 RB-13 — Full host rebuild

1. Provision identical VPS (§5).
2. Restore SOPS age key from offline copy.
3. `restic restore latest --target /restore` for `./backups`, `./logs`, Postgres base + WAL.
4. `git clone` repo at the *exact* tag from `manifest.json`.
5. `make verify-images` (digests must match).
6. Restart Postgres in recovery mode, replay WAL to last consistent point.
7. Restore Chroma (RB-11), ClickHouse (`clickhouse-backup restore`).
8. `docker compose up -d`; `make smoke-e2e`; announce restoration in `#ops`.

---

### 12. Upgrade & Rollback

#### 12.1 Versioning

- App image tag = Git tag (`v1.2.0`); image is also addressable by digest.
- `manifest.json` (signed with cosign) lists every digest, prompt lockfile hash, config SemVer set, and ADR id range.
- ADR-required for any Type-1 (one-way) change (e.g., Postgres major upgrade, Chroma → Pinecone cutover).

#### 12.2 Upgrade procedure (zero-downtime for stateless services)

```bash
git fetch --tags && git checkout v1.2.0
make verify-images
docker compose -f compose.prod.yml --env-file .env.prod pull
# Apply DB migrations BEFORE rotating app
docker compose run --rm orchestrator python -m pred17ator.scripts.migrate --check
docker compose run --rm orchestrator python -m pred17ator.scripts.migrate --apply
# Rolling restart of stateless services
for svc in litellm orchestrator ui; do
  docker compose up -d --no-deps --force-recreate $svc
  make wait-healthy SERVICE=$svc TIMEOUT=120
done
make smoke-e2e
```

#### 12.3 Rollback (≤ 5 min for stateless)

```bash
git checkout v1.1.3                           # previous tag
make verify-images
docker compose pull && docker compose up -d
make wait-healthy && make smoke-e2e
# DB schema rollback only if a non-backwards-compatible migration ran:
docker compose run --rm orchestrator python -m pred17ator.scripts.migrate --rollback v1.1.3
```

**Rule:** every migration MUST be backwards-compatible for one MINOR version (expand → migrate → contract pattern).

---

### 13. Scaling

#### 13.1 Vertical (Phase 1/2)

| Symptom | Knob | Limit |
|---------|------|-------|
| Streamlit slow | `ui.deploy.replicas` (Compose `deploy:`) or larger VPS | 4 vCPU per UI |
| Orchestrator CPU > 70 % p95 | Add vCPU; raise `WORKERS=4 → 8` | 8 vCPU before HPA |
| Chroma RAM > 80 % | Raise host RAM; consider Pinecone migration | ≥ 12 GB → migrate |
| Postgres I/O wait | NVMe SSD; tune `shared_buffers` | move to managed PG |

#### 13.2 Horizontal (Phase 3, Kubernetes)

- **HPA** on `orchestrator` and `litellm` Deployments: target CPU 70 %, custom metric `pred17ator_active_sessions` (max 5 / replica per PRD §Throughput).
- **PDB** `minAvailable: 1` for stateless; `maxUnavailable: 0` for `postgres`/`chroma` StatefulSets.
- **Single-writer invariant** for `iteration_count`/`routing_decision` (PRD §Data Models): orchestrator replicas use Postgres advisory locks keyed by `thread_id` (Doc #7 §6) — never relax.
- **Network policies**: only `ui→orchestrator→{litellm,postgres,chroma,redis}` and `litellm→external`.
- **Cluster autoscaler** for nodes when pending pods > 0 for 5 min.

#### 13.3 Migration trigger to K8s/Pinecone

Per ADR-0021/0027 (open) and PRD §Memory Layer: trigger the `prod-mvp → prod-k8s` move when **daily runs > 30** for 7 consecutive days OR Chroma RAM > 12 GB OR p95 latency exceeds SLO for 14 d.

---

### 14. Monitoring & Observability Stack

#### 14.1 Three pillars + LLM trace

| Pillar | Tool | Source |
|--------|------|--------|
| Logs | Loki (JSON via `structlog`) | every container |
| Metrics | Prometheus (`/metrics`) | orchestrator, litellm, postgres exporter, chroma exporter, langfuse, node-exporter |
| Traces | OTel Collector → Tempo (Phase 3) / Langfuse (LLM-specific) | orchestrator (LangGraph instrumentation), litellm |
| LLM traces | Langfuse self-hosted | every LLM call (10 % sampled in prod, PRD §Observability) |

#### 14.2 Key metrics (must be present)

- `pred17ator_cycle_duration_seconds` (histogram, labels: `phase`, `with_video`)
- `pred17ator_iteration_count{cycle="editor_critic|researcher|human_editor|safety"}` (gauge)
- `pred17ator_cost_usd_total{campaign_id,model}` (counter; alert at 80 % of cap, hard-stop at 100 %)
- `pred17ator_safety_block_total{category}` (counter)
- `pred17ator_human_gate_open_seconds` (histogram; SLA 30/60/120)
- `pred17ator_clip_similarity` (histogram; alert if rolling p10 < 0.85)
- `pred17ator_critic_score{dimension}` (histogram)
- `pred17ator_publish_success_total{platform}` / `..._failure_total{platform,reason}`
- `pred17ator_llm_fallback_total{from,to}` (counter — chain Grok-4→Claude→Zhipu→MiniMax→DeepSeek)
- `pred17ator_backup_success_total{kind}` / `pred17ator_backup_age_seconds{kind}`
- `pred17ator_idempotency_hits_total` (counter)

#### 14.3 PII redaction in trace path

`otel-collector` runs the `pred17ator-redactor` processor (regex blocklist + Microsoft Presidio fallback) **before** the `langfuse` exporter. CI test `test_no_pii_in_export` verifies on fixtures (Doc #9 §14).

#### 14.4 Required Grafana dashboards (Appendix B JSON)

D-01 *Cycle health* · D-02 *Cost & budget* · D-03 *Safety & human gate* · D-04 *Quality (Critic/CLIP)* · D-05 *LLM provider mix & fallbacks* · D-06 *Memory & backups* · D-07 *Host & containers* · D-08 *Publisher status*.

---

### 15. Alerting Rules & On-Call Runbook

#### 15.1 Severity ladder

| Sev | Definition | Response | Notify |
|-----|------------|----------|--------|
| SEV-1 | User-visible outage, safety bypass, cost-cap breach, data-loss risk | ≤ 5 min ack, page | Telegram + Discord + email |
| SEV-2 | Degraded SLO (latency, fallback storm), backup drill failed | ≤ 30 min ack | Telegram + Discord |
| SEV-3 | Single noisy alert, low error budget burn | next business day | Discord |

#### 15.2 Alert catalogue (Prometheus rules)

| Alert | Expression (abridged) | Sev | Runbook |
|-------|-----------------------|-----|---------|
| `BudgetCapBreached` | `increase(pred17ator_cost_usd_total[5m]) by (campaign_id) ≥ 20` | SEV-1 | RB-16 |
| `Budget80PctWarn` | `... ≥ 16 AND < 20` | SEV-2 | RB-16 |
| `NoAutoPublishGuardDown` | `pred17ator_human_gate_healthy == 0` for 2 m | SEV-1 | RB-18 |
| `SafetyAgentDown` | `up{job="safety"} == 0` for 2 m | SEV-1 | RB-19 |
| `PublishFailureSpike` | `rate(...publish_failure_total[15m]) > 0.2` | SEV-2 | RB-21 |
| `LLMFallbackStorm` | `rate(pred17ator_llm_fallback_total[10m]) > 1` | SEV-2 | RB-19 |
| `CycleLatencyP50High` | `histogram_quantile(0.5, ...) > 2700` (45 m) | SEV-2 | RB-22 |
| `CLIPDriftLow` | rolling p10 < 0.85 over 24 h | SEV-2 | RB-23 |
| `BackupRestoreDrillFailed` | drill exit ≠ 0 | SEV-1 | RB-24 |
| `BackupAgeHigh` | `pred17ator_backup_age_seconds{kind="chroma"} > 90000` | SEV-2 | RB-24 |
| `ContainerCrashLoop` | `kube_pod_container_status_restarts_total > 5 / 10m` (or compose equivalent) | SEV-2 | RB-25 |
| `HumanGateSLAExceeded` | `pred17ator_human_gate_open_seconds > 7200` (2 h) | SEV-2 | RB-18 |
| `DiskFull80` | node_filesystem_avail < 20 % | SEV-2 | RB-26 |
| `PIIInExport` | redactor failed-match counter > 0 | SEV-1 | RB-27 |

#### 15.3 On-call response template (every runbook entry)

1. **Triage** — confirm via Grafana D-0X (15 s).
2. **Stabilise** — execute the *Stabilise* command (e.g., LiteLLM freeze).
3. **Diagnose** — pull last 10 min orchestrator logs + Langfuse trace.
4. **Mitigate** — runbook step.
5. **Communicate** — `#incidents` post; if SEV-1 ≥ 30 min, status page.
6. **Post-mortem** — within 5 business days (§22).

---

### 16. Cost Control & Budget Enforcement

PRD §NFRs: **hard $20 cap per campaign**, warn at 80 %.

#### 16.1 Three layers of defence

1. **LiteLLM proxy** — every call tagged `campaign_id`; budget hooks return HTTP 429 once tag spend ≥ cap. Bypass only via signed `X-Admin-Override` header (audit-logged).
2. **Orchestrator pre-flight** — Supervisor checks `cost_breakdown.total_usd` against `budget-v1.0.yaml` before scheduling expensive nodes (Visual / Video).
3. **Prometheus alerts** — `Budget80PctWarn` / `BudgetCapBreached` (§15.2).

#### 16.2 Operator levers

| Action | Command | Effect |
|--------|---------|--------|
| Lower global cap | edit `config/budget-v1.0.yaml` → `make reload-config` | Effective on next campaign. |
| Per-tenant override | `litellm-cli budget set --tag campaign:<id> --hard 15` | Capped lower than global. |
| Freeze all spend | `RB-15` (§9 admin/freeze) | All LLM calls reject `429`; graphs auto-pause to checkpoint. |
| Investigate cost spike | Grafana D-02 + `langfuse traces filter cost>1usd` | Identify expensive prompt. |

#### 16.3 Cost attribution

Every span MUST carry tags: `campaign_id`, `agent`, `model`, `prompt_id@version`, `iteration`. Without all five, the call is **rejected** by LiteLLM (`MissingCostTags`).

> **Unified tag set (TASK-010):** The observability `CostTags` model captures the union of this section and Doc #13 §4.3: `{thread_id, campaign_id, agent, model, prompt_version, phase, iteration}`. Required: `thread_id`, `agent`, `campaign_id`. Optional: `model`, `prompt_version`, `phase`, `iteration`. Both tag sources are satisfied.

---

### 17. Security Hardening & Patch Cadence

#### 17.1 Defence-in-depth checklist (Phase 1)

- **Network:** Caddy TLS-only on 443; UFW deny-all-incoming except 22/443; internal services bound to `127.0.0.1` or compose network only.
- **Containers:** non-root UID, `read_only: true` rootfs, `cap_drop: [ALL]`, `no-new-privileges:true`, `tmpfs:/tmp`, seccomp default profile.
- **Images:** digest-pinned; `cosign verify`; nightly `trivy image --severity HIGH,CRITICAL` gate.
- **Secrets:** SOPS+age (§7); never in env-files-on-disk unencrypted; `detect-secrets` pre-commit (Phase 0), `gitleaks` pre-commit + CI (Phase 2+, Doc #12 §16.3).
- **Auth:** Caddy basic-auth + IP allowlist for MVP; OIDC (e.g., Authelia) for staging/prod-k8s.
- **Prompt-injection:** pre-Supervisor guard (PRD §Security); Doc #8 §9 redteam suite mandatory in CI.
- **Audit log:** every Publisher tool call, human approval, admin override → append-only `logs/audit-*.jsonl`, hourly restic'd, immutable retention 365 d.
- **Backups encrypted at rest** with `age`; off-site key separate from operational keys.

#### 17.2 Patch cadence

| Component | Cadence | Mechanism |
|-----------|---------|-----------|
| Host OS | weekly | `unattended-upgrades` (security only, auto-reboot Sun 04:00 if kernel) |
| Docker engine | monthly | manual `apt upgrade docker-ce` in maintenance window |
| App images | per release tag | CI rebuilds nightly with new base; Renovate bot opens PRs |
| Critical CVE | ≤ 24 h | emergency rebuild + redeploy |
| Dependency lockfile (`uv.lock`) | weekly | Renovate PR + full CI |

---

### 18. Human Checkpoint Operations

PRD §Human Checkpoint: **30 / 60 / 120 min** escalation ladder; no auto-publish.

#### 18.1 Notifier topology

```
orchestrator → notifier-worker → {Telegram, Discord, Slack} (fan-out, all-must-succeed-once)
                              → email (fallback only if all three fail twice)
```

- Each channel has its own `*_WEBHOOK_URL` secret.
- Health endpoint `/notifier/health` returns 200 only when **at least one** channel succeeded a synthetic ping in the last 60 s. **`/readyz` of orchestrator depends on this** (§8).

#### 18.2 RB-18 — Human gate degraded

1. Check `notifier-worker` logs.
2. Test each webhook: `curl -X POST $TELEGRAM_WEBHOOK -d '{"text":"ping"}'`.
3. If a channel is broken, rotate webhook (§7.3 pattern), redeploy notifier.
4. Verify `/readyz` returns 200 within 30 s.
5. If all channels fail >5 min: enable email fallback explicitly via `make notifier-email-fallback`.

#### 18.3 SLA monitoring

- Metric `pred17ator_human_gate_open_seconds` histogram with explicit buckets `[60, 1800, 3600, 7200]`.
- Alert at 30/60/120 min escalations: each crossing fires a re-notify hook (`SupervisorRenotify` LangGraph node) — see Pipeline Spec §15.

---

### 19. LLM Provider Failover & Rate-Limit Playbook

Frozen fallback chain (PRD §Error Handling): **Grok-4 → Claude Opus → Zhipu GLM → MiniMax → DeepSeek**. High-stakes agents (Critic, Safety, Supervisor) **prefer Claude Opus**.

#### 19.1 RB-19 — Provider outage

1. Confirm via D-05 dashboard `LLMFallbackStorm`.
2. Identify failing provider in `pred17ator_llm_fallback_total{from=...}`.
3. *Stabilise*: `litellm-cli provider disable <name>` — forces fallback chain skip.
4. *Mitigate*: if Claude Opus fails AND Critic/Safety/Supervisor must run, raise SEV-1 — pipeline auto-pauses at next checkpoint per single-writer invariant.
5. Re-enable when provider recovers; verify spending tags still attached.

#### 19.2 Rate-limit handling

- LiteLLM native exponential backoff (max 3 retries per provider, jitter 0.5–2 s).
- Idempotency key `f"{thread_id}:{stage}:{iteration}"` (Doc #7 §21) means retries never duplicate side-effects.

---

### 20. Memory Layer Operations (Chroma → Pinecone)

#### 20.1 Daily ops

- Health: `curl http://chroma:8001/api/v1/heartbeat`.
- Compaction: weekly `chroma compact` during maintenance window.
- Auto-archive drafts > 90 d: cron job `pred17ator-archive-drafts` runs Sun 04:00 (PRD §Memory Layer).

#### 20.2 RB-20 — Chroma → Pinecone migration (Phase 3, zero-downtime)

Per `docs/migration-pinecone.md` (PRD-mandated):

1. Provision Pinecone index with same dim (384) and metric (cosine).
2. Enable **dual-write**: orchestrator writes to both backends (feature flag `MEMORY_DUAL_WRITE=on`).
3. Backfill: `python -m pred17ator.scripts.memory_migrate --from chroma --to pinecone`.
4. Verify equivalence on golden 1 % sample (rank-correlation ≥ 0.99).
5. Flip read traffic to Pinecone (`MEMORY_READ=pinecone`); keep dual-write 7 d.
6. Drop Chroma write; archive Chroma volume to off-site; document new ADR (supersedes ADR-0006 Chroma choice if applicable).

---

### 21. Publisher Operations

#### 21.1 Token rotation (RB-21-rot)

- Medium: 30 d; obtain integration token, swap in SOPS, redeploy publisher service only.
- WeChat: 90 d; re-auth via official console; update `WECHAT_APPID`/`WECHAT_SECRET`; smoke-test draft API.
- X: 60 d; refresh OAuth2 tokens; verify post-only scope.

#### 21.2 RB-21 — Publish failure

1. Inspect Langfuse trace; identify platform & error code.
2. If platform API outage → publisher writes draft to local "Drafts" folder (PRD §Error Handling) and notifies user.
3. Operator MAY retry once with `make publish-retry CAMPAIGN=<id>`; further retries require human acknowledgement of duplicate-publish risk (idempotency key prevents duplicates within the same `iteration_count`).

---

### 22. Incident Response & Post-Mortems

#### 22.1 SEV-1 flow

```
detect → page on-call → ack ≤ 5 min → declare in #incidents →
assign IC + scribe → stabilise (freeze, isolate) → diagnose →
mitigate → verify → all-clear → post-mortem ≤ 5 business days
```

#### 22.2 Post-mortem template (`docs/postmortems/YYYY-MM-DD-slug.md`)

- Summary · Timeline (UTC) · Detection · Impact (users, $$, safety, data) · Root cause (5-whys) · Triggers · What went well · What went poorly · Action items (owner + due date + ADR id if any) · Trace links.
- **Blameless** — focus on systems, not people.

---

### 23. Maintenance Windows & Change Management

- Default window: **Sun 04:00–05:00 local** (lowest traffic).
- Every change announced ≥ 24 h prior in `#ops` with: image digests, rollback plan, expected duration, ADR id (if any).
- **Two-person rule** for production changes touching secrets, Postgres major, Chroma volume, or Publisher tokens.
- **Freeze windows**: 24 h before major user-facing demos; no Type-1 changes.

---

### 24. Phase 1 / 2 / 3 Operational Evolution

| Capability | Phase 1 (MVP) | Phase 2 | Phase 3 |
|------------|---------------|---------|---------|
| Topology | Single-VPS Compose | Single-VPS Compose | K8s ≥ 3 nodes |
| Memory | Chroma local | Chroma local + Pinecone trial | Pinecone primary |
| Publishers | one (Medium **or** WeChat) | Medium + WeChat + X | + scheduled posting |
| Visual/video | none | Grok Imagine + MiniMax fallback | + advanced video |
| Alert channels | Telegram + email | + Discord + Slack | + PagerDuty (optional) |
| Backups | local + 1 off-site | + 2 off-site | + cross-region |
| HA | none (cold standby) | warm standby (staging snapshot) | active-active K8s |
| Cost cap | $20/campaign | $20/campaign | per-tenant caps |
| Observability | Langfuse + Prom + Grafana + Loki | + Tempo | + Thanos long-term |

---

### 25. Runbook Catalogue (RB-01 … RB-30)

| ID | Title | § | Trigger |
|----|-------|---|---------|
| RB-01 | Bootstrap fresh VPS | §6 | new install |
| RB-02 | Renew TLS (manual) | §17 | Caddy auto-renew failed |
| RB-03 | Reload config without downtime | §7 | YAML SemVer bump |
| RB-04 | Drain & stop | §9 | maintenance |
| RB-05 | Resume after pause | §9 | post-incident |
| RB-06 | Replay graph from checkpoint | §9 | crash recovery |
| RB-07 | Rotate LLM API key | §7.3 | scheduled / suspected leak |
| RB-08 | Rotate Postgres password | §7 | scheduled |
| RB-09 | Rotate publisher tokens | §21.1 | scheduled |
| RB-10 | Rotate notifier webhooks | §18 | leak / channel change |
| RB-11 | Restore Chroma | §11.2 | corruption |
| RB-12 | Restore Postgres (PITR) | §11 | corruption |
| RB-13 | Full host rebuild | §11.3 | host loss |
| RB-14 | Cross-provider DR | §11 | provider loss |
| RB-15 | Freeze / unfreeze spend | §9, §16 | cost incident |
| RB-16 | Investigate cost spike | §16 | `Budget80PctWarn` |
| RB-17 | Investigate LLM fallback storm | §19 | `LLMFallbackStorm` |
| RB-18 | Human gate degraded | §18.2 | `NoAutoPublishGuardDown` |
| RB-19 | LLM provider outage | §19.1 | provider 5xx storm |
| RB-20 | Chroma → Pinecone migration | §20.2 | trigger met |
| RB-21 | Publisher failure | §21.2 | publish 4xx/5xx |
| RB-22 | Cycle latency regression | §15 | `CycleLatencyP50High` |
| RB-23 | CLIP drift below 0.85 | §15 | `CLIPDriftLow` |
| RB-24 | Backup drill / age failure | §10.3, §15 | drill exit ≠ 0 |
| RB-25 | Container crash loop | §15 | `ContainerCrashLoop` |
| RB-26 | Disk pressure | §15 | `DiskFull80` |
| RB-27 | PII leaked into traces | §14.3 | `PIIInExport` |
| RB-28 | Upgrade with DB migration | §12.2 | minor/major release |
| RB-29 | Rollback | §12.3 | bad release |
| RB-30 | Audit-log export for compliance | §17 | request |

---

### 26. Open Operational Questions

| ID | Question | Owner | Trigger to resolve |
|----|----------|-------|--------------------|
| OO-01 | Managed Postgres provider for Phase 3 (RDS / Cloud SQL / Neon)? | DevOps | when daily runs > 30 |
| OO-02 | Long-term Prometheus storage (Thanos vs Mimir)? | DevOps | Phase 3 entry |
| OO-03 | PagerDuty vs OpsGenie for on-call paging? | DevOps | when team > 1 person |
| OO-04 | Status page provider (Statuspage.io vs self-hosted Cachet)? | DevOps | first SEV-1 with > 1 h impact |
| OO-05 | Chaos schedule cadence (LitmusChaos)? | SRE | Phase 3 |
| OO-06 | DR failover target region | DevOps | before first paying user |

---

### 27. Traceability Matrix (PRD ↔ NFR ↔ Runbook)

| PRD anchor / NFR | Runbook section | Verification |
|------------------|-----------------|--------------|
| §NFR Availability 99.5 % | §2.3, §15 | SLO dashboard D-07 |
| §NFR Latency (45 m p50 / 8 m stretch) | §2.3, §15 RB-22 | metric `cycle_duration_seconds` |
| §NFR Throughput (5 concurrent / 20 pieces/d) | §13 | HPA + load test |
| §NFR Cost ($20 cap, 80 % warn) | §16 | LiteLLM + Prom alerts |
| §NFR Security (Docker secrets) | §7, §17 | SOPS + scans |
| §NFR Observability (Langfuse, 10 % sample, PII redaction) | §14 | dashboards + redaction test |
| §Memory Layer (Chroma + daily backup + JSON weekly) | §10, §11, §20 | restore drill |
| §Human Checkpoint (30/60/120, no auto-publish) | §18, §8 (`/readyz` guard) | AT-004 |
| §Error Handling (fallback chain, retries, rollback drafts) | §19, §21 | RB-19, RB-21 |
| §Configuration Versioning | §7, §23 | CI gate |
| §Security & Prompt-Injection | §17 | redteam suite |
| §WeChat Policy Engine | §17 (config layout), §21 | safety service |
| Implementation Phases | §24 | phase gates |

Coverage check: **every PRD NFR and resilience clause has ≥ 1 runbook section** — 0 orphans.

---

### Appendix A — Reference `compose.prod.yml` skeleton

```yaml
name: pred17ator
x-logging: &logging
  driver: json-file
  options: { max-size: "20m", max-file: "5" }
x-restart: &restart on-failure:5
x-security: &security
  read_only: true
  cap_drop: [ALL]
  security_opt: [no-new-privileges:true, "seccomp=default"]
  tmpfs: ["/tmp"]

secrets:
  pg_password:        { file: ./secrets/pg_password }
  litellm_master_key: { file: ./secrets/litellm_master_key }

volumes:
  pg_data: {}
  pg_wal:  {}
  chroma_data: {}
  redis_data: {}
  langfuse_data: {}
  clickhouse_data: {}

networks:
  edge: {}
  internal: { internal: true }

services:

  caddy:
    image: caddy:2.8-alpine@sha256:...
    restart: always
    ports: ["80:80", "443:443"]
    volumes: ["./deploy/Caddyfile:/etc/caddy/Caddyfile:ro", "caddy_data:/data"]
    networks: [edge, internal]
    logging: *logging

  ui:
    image: ghcr.io/<org>/pred17ator-ui:1.0.0@sha256:...
    <<: *security
    restart: *restart
    env_file: [.env.prod]
    networks: [internal]
    healthcheck:
      test: ["CMD", "curl", "-fsS", "http://localhost:8501/_stcore/health"]
      interval: 15s; timeout: 3s; retries: 5
    depends_on: [orchestrator]
    logging: *logging

  orchestrator:
    image: ghcr.io/<org>/pred17ator-orch:1.0.0@sha256:...
    <<: *security
    restart: *restart
    env_file: [.env.prod]
    secrets: [pg_password]
    networks: [internal]
    depends_on: [postgres, chroma, redis, litellm]
    healthcheck:
      test: ["CMD", "curl", "-fsS", "http://localhost:8000/readyz"]
      interval: 15s; timeout: 5s; retries: 5; start_period: 60s
    logging: *logging

  litellm:
    image: ghcr.io/berriai/litellm:v1.50@sha256:...
    <<: *security
    restart: *restart
    env_file: [.env.prod]
    secrets: [litellm_master_key]
    command:
      - "--config=/app/config/litellm.yaml"
      - "--port=4000"
    volumes: ["./config/litellm.yaml:/app/config/litellm.yaml:ro"]
    networks: [internal]
    healthcheck:
      test: ["CMD", "curl", "-fsS", "http://localhost:4000/health"]
      interval: 15s; timeout: 3s; retries: 5
    logging: *logging

  postgres:
    image: postgres:16-alpine@sha256:...
    restart: always
    environment:
      POSTGRES_DB: pred17ator
      POSTGRES_USER: pred
      POSTGRES_PASSWORD_FILE: /run/secrets/pg_password
    secrets: [pg_password]
    volumes: ["pg_data:/var/lib/postgresql/data", "pg_wal:/wal"]
    networks: [internal]
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U pred"]
      interval: 10s; timeout: 3s; retries: 10
    logging: *logging

  chroma:
    image: chromadb/chroma:0.5@sha256:...
    restart: always
    volumes: ["chroma_data:/chroma/.chroma/index"]
    networks: [internal]
    healthcheck:
      test: ["CMD", "curl", "-fsS", "http://localhost:8000/api/v1/heartbeat"]
      interval: 15s; timeout: 3s; retries: 5
    logging: *logging

  redis:
    image: redis:7-alpine@sha256:...
    restart: always
    volumes: ["redis_data:/data"]
    networks: [internal]
    healthcheck: { test: ["CMD", "redis-cli", "PING"], interval: 10s }
    logging: *logging

  # langfuse (web + worker), clickhouse, prometheus, grafana, loki, otel-collector
  # ... see deploy/compose.prod.yml in repo for the full stack ...
```

> The full file lives in `deploy/compose.prod.yml`; this appendix is the **shape contract** verified by `make lint-compose` (CI gate).

---

### Appendix B — Reference Prometheus alert rules (excerpt)

```yaml
groups:
- name: pred17ator-budget
  rules:
  - alert: BudgetCapBreached
    expr: max by (campaign_id) (pred17ator_cost_usd_total) >= 20
    for: 1m
    labels: { severity: sev1 }
    annotations:
      summary: "Hard $20 cap breached for campaign {{ $labels.campaign_id }}"
      runbook: "docs/11_deployment_and_operations_runbook.md#16-cost-control--budget-enforcement"

- name: pred17ator-safety
  rules:
  - alert: NoAutoPublishGuardDown
    expr: pred17ator_human_gate_healthy == 0
    for: 2m
    labels: { severity: sev1 }
    annotations:
      summary: "Human-checkpoint guard unhealthy — Publisher will refuse to start"
      runbook: "...#18-human-checkpoint-operations"

- name: pred17ator-quality
  rules:
  - alert: CLIPDriftLow
    expr: histogram_quantile(0.10, sum(rate(pred17ator_clip_similarity_bucket[24h])) by (le)) < 0.85
    for: 1h
    labels: { severity: sev2 }
    annotations:
      summary: "CLIP p10 below 0.85 calibrated threshold"
      runbook: "...#15-alerting-rules--on-call-runbook"
```

> Full rules in `deploy/prometheus/rules/`. Grafana dashboards D-01..D-08 JSON in `deploy/grafana/dashboards/`.

---

### Appendix C — Glossary delta

| Term | Definition |
|------|------------|
| **RTO** | Recovery Time Objective — max tolerable downtime. |
| **RPO** | Recovery Point Objective — max tolerable data loss (in time). |
| **PITR** | Point-In-Time Recovery (Postgres WAL replay). |
| **SOPS / age** | Secrets OPerationS encrypting YAML with age public-key crypto. |
| **Restic** | Encrypted, deduplicating off-site backup tool. |
| **Cosign** | Sigstore image signing & verification. |
| **HPA / PDB** | Horizontal Pod Autoscaler / Pod Disruption Budget (K8s). |
| **Drill** | Automated, scheduled exercise that proves a procedure (e.g., restore) still works. |
| **Two-door / one-door (Type-2 / Type-1)** | Bezos reversibility classification — see ADR-0001 in Doc #10. |

---

*End of Document #11 — Deployment & Operations Runbook v1.0.*
