# Contributing to `OpenXAgent`

Thank you for your interest in contributing to **`OpenXAgent`** (`openxagent`)! We welcome bug reports, documentation improvements, security hardening, test coverage, and well-scoped feature contributions.

Before participating, please review our [Code of Conduct](CODE_OF_CONDUCT.md) and [Security Policy](SECURITY.md).

---

## 1. Prerequisites

- **Python `3.14`** (exact patch pinned in `.python-version` as `3.14.11`, installed automatically by `uv`)
- **[`uv`](https://docs.astral.sh/uv/) `>= 0.14.0`**
- **Node.js `>= 22` and `npm`** (required when editing the React 19 Studio in `frontend/`)
- **FFmpeg** (optional — only needed for offline local video fallback or framerate resampling)

---

## 2. Local Development Setup

```bash
git clone https://github.com/predator17/openxagent.git
cd openxagent

uv python install 3.14.11
uv sync --all-extras --all-groups --frozen

cp .env.example .env
chmod 600 .env
# Add at least one LLM key (OPENXAGENT_OPENROUTER_API_KEY or OPENXAGENT_GEMINI_API_KEY) for live runs.
# Offline unit, integration, security, and Playwright UI tests run at $0.00 with zero API keys.

# Install pre-commit, commit-msg, and pre-push hooks
uv run pre-commit install
uv run pre-commit install --hook-type commit-msg
uv run pre-commit install --hook-type pre-push

# Verify config, SHA-256 prompt lockfile, and environment
uv run openxagent doctor
```

To run the Studio locally:

```bash
uv run openxagent serve --host 127.0.0.1 --port 8000
```

---

## 3. Branching & Commit Conventions

1. Create a descriptive branch from `master`:
   ```bash
   git checkout -b feat/short-description
   # or fix/..., docs/..., sec/..., refactor/...
   ```
2. Follow **[Conventional Commits](https://www.conventionalcommits.org/)** (`commitizen` validates commit messages via the `commit-msg` hook):
   - `feat(web): add bearer token authentication for non-loopback studio`
   - `fix(frontend): enforce http/https allowlist on external links`
   - `docs(security): document AST routing engine and SSRF controls`
   - `test(safety): add red-team tests for SVG XML sanitizer`
3. Keep pull requests focused, atomic, and well-tested. Never commit `.env`, `data/`, API keys, or personal paths.

---

## 4. Quality Gates

Every pull request must pass all CI checks in [`.github/workflows/pr.yml`](.github/workflows/pr.yml). Run them locally before opening a PR:

```bash
# Formatting & linting
uv run ruff format --check .
uv run black --check --target-version py314 .
uv run ruff check .

# Strict static typing & architecture boundaries
uv run mypy --strict --explicit-package-bases src tests
uv run lint-imports

# Security & secret scanning
uv run bandit -r src -c pyproject.toml
uv run detect-secrets-hook --baseline .secrets.baseline
uv run yamllint config/ prompts/ .github/workflows/pr.yml .github/dependabot.yml .github/ISSUE_TEMPLATE/*.yml

# Offline test suite with >= 85% combined line+branch coverage ($0.00 cost)
uv run pytest --ignore=tests/meta -m "not slow and not live_llm and not ui" --cov=openxagent --cov-branch --cov-fail-under=85 -q

# Meta & CI contract tests
uv run pytest tests/meta/ -v
```

### Playwright UI E2E Tests

Whenever you modify `frontend/` or `src/openxagent/web/`, rebuild the SPA and run the Chromium E2E suite:

```bash
uv run playwright install chromium
uv run pytest tests/ui/test_studio_human_e2e.py -q
```

---

## 5. Frontend Development & Rebuild Workflow

The Studio SPA lives in `frontend/` (React 19, TypeScript strict mode, Vite, Tailwind CSS v4) and compiles into `src/openxagent/web/static/` so `openxagent serve` hosts everything from one process.

```bash
# Live dev server (proxies /api and WebSockets to 127.0.0.1:8000)
cd frontend && npm ci && npm run dev

# Production typecheck and clean rebuild into src/openxagent/web/static/
cd frontend && npx tsc --noEmit && npm run build
```

Commit the rebuilt `src/openxagent/web/static/` assets alongside your `frontend/src/` changes and verify no stale hashed assets remain in `src/openxagent/web/static/assets/`.

---

## 6. Config, Prompt & Living Documentation Rules

- **Prompts (`prompts/v1.0/`):** Every prompt is SHA-256 pinned in `config/prompts.lock.yaml`. After editing a prompt, update its `sha256:` entry in `config/prompts.lock.yaml` and run `uv run openxagent doctor`.
- **Configs (`config/*.yaml`):** New or versioned config files require a matching section in `config/CHANGELOG-config.md` (`uv run openxagent doctor` enforces this).
- **Living Docs (`docs/`):** Keep documentation consolidated inside the 5 canonical living documents (`architecture.md`, `studio-and-api.md`, `operations.md`, `security.md`, `testing-and-eval.md`). Do not add extra `.md` files under `docs/` without updating `tests/unit/test_release_readiness.py`.
- **Safety Invariants:** Never bypass or weaken `InjectionGuard`, fail-closed `SafetyAgent`, mandatory human approval before live X publishing, or the `$5.00` SQLite pre-flight budget cap.

---

## 7. Proposing Features, RFCs & Bug Reports

- **Bugs:** Open an issue using the [Bug Report template](.github/ISSUE_TEMPLATE/bug_report.yml) with reproduction steps and redacted logs.
- **Features & Architectural RFCs:** For substantial changes (new agents, API contracts, workflow primitives, or major UX changes), open a [Feature Request](.github/ISSUE_TEMPLATE/feature_request.yml) first to align on design, security invariants, and acceptance criteria before writing code.
- **Security Issues:** Report privately via [GitHub Security Advisories](https://github.com/predator17/openxagent/security/advisories/new) — see [SECURITY.md](SECURITY.md).
