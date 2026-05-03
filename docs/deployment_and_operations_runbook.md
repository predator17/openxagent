<!-- Doc version: 1.0 · Last updated: 2026-05-03 · Status: Implementation-ready (Phase 1) -->

### Introduction & Scope

This runbook covers deployment, configuration, monitoring, and operational procedures for pred17ator on a single VPS (8-vCPU/16GB minimum).

### Prerequisites

**Hardware:**
- 8 vCPU, 16 GB RAM, 100 GB SSD (minimum)
- Network: outbound HTTPS to external APIs

**Software:**
- Docker Engine 24+ and Docker Compose v2+
- Git
- curl, jq (for health checks)

**Accounts needed:**
- OpenRouter (API key)
- Target publishing platform (Medium and/or WeChat API credentials)
- Notification service (Telegram bot token, Discord webhook URL, or Slack app)
- Optional: Doppler account for secret management

### Docker Compose Setup

```yaml
# docker-compose.yml
version: "3.9"

services:
  app:
    build:
      context: .
      dockerfile: docker/Dockerfile
    container_name: pred17ator-app
    restart: unless-stopped
    env_file:
      - .env
    secrets:
      - openrouter_api_key
      - medium_api_token
      - telegram_bot_token
    volumes:
      - ./config:/app/config:ro
      - ./prompts:/app/prompts:ro
      - ./backups:/app/backups
      - chroma-data:/app/chroma-data
    networks:
      - internal
      - external
    depends_on:
      chroma:
        condition: service_healthy
      langfuse:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8080/health"]
      interval: 30s
      timeout: 10s
      retries: 3

  chroma:
    image: chromadb/chroma:latest
    container_name: pred17ator-chroma
    restart: unless-stopped
    volumes:
      - chroma-data:/chroma/chroma
    networks:
      - internal
    environment:
      - CHROMA_HOST=0.0.0.0
      - CHROMA_PORT=8000
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8000/api/v1/heartbeat"]
      interval: 30s
      timeout: 10s
      retries: 3

  langfuse:
    image: langfuse/langfuse:latest
    container_name: pred17ator-langfuse
    restart: unless-stopped
    environment:
      - DATABASE_URL=postgresql://langfuse:langfuse@postgres:5432/langfuse
      - NEXTAUTH_SECRET=${LANGFUSE_SECRET}
      - SALT=${LANGFUSE_SALT}
    networks:
      - internal
    depends_on:
      postgres:
        condition: service_healthy
    ports:
      - "3100:3000"
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:3000/api/health"]
      interval: 30s
      timeout: 10s
      retries: 3

  postgres:
    image: postgres:16-alpine
    container_name: pred17ator-postgres
    restart: unless-stopped
    environment:
      - POSTGRES_DB=langfuse
      - POSTGRES_USER=langfuse
      - POSTGRES_PASSWORD=langfuse
    volumes:
      - pg-data:/var/lib/postgresql/data
    networks:
      - internal
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U langfuse"]
      interval: 30s
      timeout: 10s
      retries: 3

  streamlit:
    build:
      context: .
      dockerfile: docker/Dockerfile.streamlit
    container_name: pred17ator-frontend
    restart: unless-stopped
    ports:
      - "8501:8501"
    networks:
      - internal
      - frontend
    depends_on:
      - app

  litellm:
    image: ghcr.io/berriai/litellm:main-latest
    container_name: pred17ator-litellm
    restart: unless-stopped
    environment:
      - LITELLM_MASTER_KEY=${LITELLM_MASTER_KEY}
    volumes:
      - ./config/litellm_config.yaml:/app/config.yaml:ro
    networks:
      - internal
      - external
    ports:
      - "4000:4000"

secrets:
  openrouter_api_key:
    file: ./secrets/openrouter_api_key.txt
  medium_api_token:
    file: ./secrets/medium_api_token.txt
  telegram_bot_token:
    file: ./secrets/telegram_bot_token.txt

volumes:
  chroma-data:
  pg-data:

networks:
  internal:
    driver: bridge
    internal: true
  external:
    driver: bridge
  frontend:
    driver: bridge
```

### Initial Configuration

#### 1. Clone and set up secrets

```bash
git clone <repo-url> /opt/pred17ator
cd /opt/pred17ator

mkdir -p secrets backups

# Create secret files (one key per file, no trailing newline)
echo -n "sk-or-v1-..." > secrets/openrouter_api_key.txt
echo -n "..." > secrets/medium_api_token.txt
echo -n "123456:ABC..." > secrets/telegram_bot_token.txt

chmod 600 secrets/*
```

#### 2. Create .env file

```bash
cat > .env << 'EOF'
# Application
PRED17ATOR_ENV=production
LOG_LEVEL=INFO

# LLM
OPENROUTER_API_KEY_FILE=/run/secrets/openrouter_api_key
LLM_GATEWAY=openrouter

# Chroma
CHROMA_HOST=chroma
CHROMA_PORT=8000
CHROMA_COLLECTION=pred17ator_v1

# Langfuse
LANGFUSE_PUBLIC_KEY=lk-...
LANGFUSE_SECRET_KEY=sk-...
LANGFUSE_HOST=http://langfuse:3000
LANGFUSE_SECRET=$(openssl rand -hex 32)
LANGFUSE_SALT=$(openssl rand -hex 32)

# LiteLLM
LITELLM_MASTER_KEY=sk-...

# Notifications
TELEGRAM_BOT_TOKEN_FILE=/run/secrets/telegram_bot_token
NOTIFICATION_CHANNELS=telegram,email

# Budget
BUDGET_PER_CAMPAIGN_USD=20.0
BUDGET_WARNING_THRESHOLD_PCT=80
EOF
```

#### 3. Initialize config directory

```bash
# Config files are git-tracked; verify they exist
ls config/
# Expected: routing-v1.0.yaml, safety-cn.yaml, litellm_config.yaml
```

#### 4. Initialize Chroma

```bash
# Chroma collection is created automatically on first run
# To manually initialize:
python scripts/init_chroma.py --collection pred17ator_v1 --embedding-model sentence-transformers/all-MiniLM-L6-v2
```

#### 5. Start services

```bash
docker compose up -d
docker compose ps  # Verify all services are healthy
```

### Backup & Restore Procedures

#### Automated Backup Setup

```bash
# Add to crontab (crontab -e)
# Daily Chroma snapshot at 3 AM
0 3 * * * /opt/pred17ator/scripts/backup_chroma.sh >> /opt/pred17ator/backups/backup.log 2>&1

# Weekly JSON export at 4 AM Sunday
0 4 * * 0 /opt/pred17ator/scripts/export_chroma_json.sh >> /opt/pred17ator/backups/backup.log 2>&1
```

#### backup_chroma.sh

```bash
#!/bin/bash
set -euo pipefail
DATE=$(date +%Y%m%d)
BACKUP_DIR="/opt/pred17ator/backups"
CHROMA_DATA="/var/lib/docker/volumes/pred17ator_chroma-data/_data"

# Stop Chroma for consistent backup
docker compose stop chroma

# Create tarball
tar czf "${BACKUP_DIR}/chroma_${DATE}.tar.gz" -C "$(dirname $CHROMA_DATA)" "$(basename $CHROMA_DATA)"

# Restart Chroma
docker compose start chroma

# Keep only last 30 days of backups
find "${BACKUP_DIR}" -name "chroma_*.tar.gz" -mtime +30 -delete

echo "$(date): Backup completed: chroma_${DATE}.tar.gz"
```

#### Manual Backup

```bash
cd /opt/pred17ator
docker compose stop chroma
tar czf backups/chroma_manual_$(date +%Y%m%d_%H%M%S).tar.gz \
    -C /var/lib/docker/volumes/pred17ator_chroma-data/_data .
docker compose start chroma
```

#### Restore Procedure

```bash
cd /opt/pred17ator

# 1. Stop all services
docker compose down

# 2. Restore Chroma data
tar xzf backups/chroma_YYYYMMDD.tar.gz \
    -C /var/lib/docker/volumes/pred17ator_chroma-data/_data

# 3. Restart services
docker compose up -d

# 4. Verify
curl http://localhost:8000/api/v1/heartbeat
```

#### JSON Export/Import (for migration)

```bash
# Export
python scripts/export_chroma_json.py --output backups/json/export_$(date +%Y%m%d).json

# Import (to Pinecone or another Chroma instance)
python scripts/import_chroma_json.py --input backups/json/export_YYYYMMDD.json
```

### Monitoring & Alerting

#### Key Metrics to Monitor

| Metric | Source | Warning Threshold | Critical Threshold |
|--------|--------|-------------------|-------------------|
| LLM call latency (p50) | LiteLLM dashboard | > 10s | > 30s |
| LLM call latency (p99) | LiteLLM dashboard | > 30s | > 60s |
| Daily cost | LiteLLM dashboard | > $12/piece | > $20/campaign |
| Error rate | Langfuse traces | > 5% | > 15% |
| Chroma query latency | App health check | > 500ms | > 2s |
| Queue depth | App metrics | > 5 sessions | > 10 sessions |
| Disk usage | VPS monitoring | > 70% | > 90% |
| Memory usage | VPS monitoring | > 80% | > 95% |

#### Health Check Endpoints

```bash
# Application health
curl http://localhost:8080/health

# Chroma health
curl http://localhost:8000/api/v1/heartbeat

# Langfuse health
curl http://localhost:3100/api/health

# LiteLLM health
curl http://localhost:4000/health
```

#### Langfuse Access

```bash
# Langfuse dashboard
open http://<vps-ip>:3100

# Default credentials set during first setup
# Traces are viewable with full agent decision audit trail
```

### Cost Control Operations

#### LiteLLM Dashboard Setup

LiteLLM proxy tracks cost per request. Access the dashboard at `http://<vps-ip>:4000`.

**Budget configuration** (in `config/litellm_config.yaml`):
```yaml
model_list:
  - model_name: grok-4
    litellm_params:
      model: openrouter/x-ai/grok-4
  - model_name: claude-opus
    litellm_params:
      model: openrouter/anthropic/claude-opus-4-7

general_settings:
  max_budget: 100  # USD per day
  budget_duration: 1d

tag_budgets:
  content_generation:
    max_budget: 20  # USD per campaign
    budget_duration: 7d
```

#### Daily Cost Review

```bash
# Check today's spend
curl -s http://localhost:4000/spend/tags | jq '.'

# Check per-model breakdown
curl -s http://localhost:4000/spend/tags?group_by=model | jq '.'
```

#### Budget Alert Response

1. LiteLLM dashboard shows warning at 80% of campaign budget ($16 of $20)
2. Notification sent to configured channels
3. Review recent sessions for anomalous token usage
4. If legitimate: increase budget cap temporarily
5. If anomalous: pause active sessions, investigate via Langfuse traces

### Scaling Procedures

#### Vertical Scaling (Recommended First)

1. Upgrade VPS plan (e.g., 8 vCPU → 16 vCPU)
2. Restart Docker containers: `docker compose restart`
3. Update NFR targets in config if throughput improved

#### Horizontal Scaling to Kubernetes (Phase 3)

**Trigger:** Daily runs consistently exceed 50

**Prerequisites:**
- Kubernetes cluster (k3s or managed)
- Helm charts for pred17ator services
- PersistentVolume for Chroma data
- Ingress controller for Streamlit frontend

**Migration steps:**
1. Export Chroma data: `python scripts/export_chroma_json.py`
2. Deploy Helm charts to K8s cluster
3. Import Chroma data to new instance
4. Switch DNS to new endpoint
5. Verify all services healthy

#### Chroma to Pinecone Migration

**Trigger:** Daily runs exceed 30 OR collection exceeds 100k vectors

**Steps:**
1. Export Chroma data: `python scripts/export_chroma_json.py`
2. Create Pinecone index (384 dimensions, cosine metric)
3. Import: `python scripts/import_pinecone.py --input backups/json/export.json`
4. Update config: `CHROMA_HOST` → Pinecone API key + environment
5. Restart app: `docker compose restart app`
6. Verify with test query
7. Keep Chroma backup for rollback (30 days)

### Troubleshooting Guide

#### LLM Timeouts

```bash
# Check LiteLLM logs
docker compose logs litellm --tail=100

# Check if OpenRouter is reachable
curl -s https://openrouter.ai/api/v1/models | head -c 100

# Fallback: models switch automatically, but if all fail:
# 1. Check API key: curl -H "Authorization: Bearer $(cat secrets/openrouter_api_key.txt)" https://openrouter.ai/api/v1/models
# 2. Check rate limit status in OpenRouter dashboard
# 3. Temporarily switch primary model in config/routing-v1.0.yaml
```

#### Chroma Corruption

```bash
# Check Chroma logs
docker compose logs chroma --tail=100

# Restore from latest backup
cd /opt/pred17ator
docker compose down
tar xzf backups/chroma_YYYYMMDD.tar.gz -C /var/lib/docker/volumes/pred17ator_chroma-data/_data
docker compose up -d
```

#### Publishing Failure

```bash
# Check Publisher logs
docker compose logs app --tail=200 | grep -i publish

# Drafts folder contains failed publishes
ls -la drafts/

# Retry manually
python scripts/retry_publish.py --draft drafts/failed_YYYYMMDD.json
```

#### Notification Failure

```bash
# Test Telegram bot
curl -s "https://api.telegram.org/bot$(cat secrets/telegram_bot_token.txt)/getMe" | jq '.'

# Test Discord webhook
curl -s -X POST "<discord_webhook_url>" \
    -H "Content-Type: application/json" \
    -d '{"content":"pred17ator health check"}'
```

### Operational Runbooks

#### Deploying a New Version

```bash
cd /opt/pred17ator
git pull origin main
docker compose build app streamlit
docker compose up -d app streamlit
# Verify
docker compose ps
curl http://localhost:8080/health
```

#### Updating Prompts or Routing Config

```bash
cd /opt/pred17ator
# Edit prompts/v1.0/*.yaml or config/routing-v1.0.yaml
# No rebuild needed — files are mounted read-only
docker compose restart app
# Verify with test session
```

#### Rotating API Keys

```bash
# 1. Generate new key in provider dashboard
# 2. Update secret file
echo -n "new-key-here" > secrets/openrouter_api_key.txt
# 3. Restart app
docker compose restart app
# 4. Verify
curl -H "Authorization: Bearer $(cat secrets/openrouter_api_key.txt)" https://openrouter.ai/api/v1/models | jq '.data | length'
# 5. Revoke old key in provider dashboard
```

#### Responding to a Budget Alert

1. Check LiteLLM dashboard for cost breakdown per model/tag
2. Identify the expensive session via Langfuse trace
3. If anomalous: pause active sessions via Streamlit admin
4. If legitimate: increase budget cap in `config/litellm_config.yaml`
5. Restart LiteLLM: `docker compose restart litellm`

#### Responding to a Publishing Failure

1. Check `drafts/` folder for the failed draft
2. Review error report in the draft metadata
3. If API error: check platform status page, retry after cooldown
4. If content error: review Safety Agent flags, revise content, re-publish
5. `python scripts/retry_publish.py --draft drafts/failed_YYYYMMDD.json`

#### Full System Restart

```bash
cd /opt/pred17ator
docker compose down
docker compose up -d
# Wait for health checks
sleep 30
docker compose ps
# Verify all services healthy
```
