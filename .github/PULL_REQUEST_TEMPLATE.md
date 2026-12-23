## Summary

<!-- Describe what this PR changes, why it is needed, and any key trade-offs. -->

## Linked Issue

Closes #<!-- issue number, or N/A -->

## Type of Change

- [ ] Bug fix (non-breaking change that fixes an issue)
- [ ] New feature (non-breaking change that adds functionality)
- [ ] Security hardening / vulnerability fix
- [ ] Refactoring / performance improvement
- [ ] Documentation update
- [ ] CI / packaging / dependencies

## Security & Privacy Checklist

- [ ] No real API keys, OAuth tokens, credentials, personal emails, local filesystem paths, or `data/` files are committed.
- [ ] Preserves zero-auto-publish invariant (`SafetyAgent` + mandatory human approval before live X posting) and `$5.00` SQLite pre-flight budget guard.
- [ ] External URLs, user inputs, and file paths are strictly validated / confined.
- [ ] `uv run bandit -r src -c pyproject.toml` and `uv run detect-secrets-hook --baseline .secrets.baseline` pass cleanly.

## Quality & Testing Checklist

- [ ] `uv run ruff format --check .`, `uv run black --check --target-version py314 .`, and `uv run ruff check .` pass.
- [ ] `uv run mypy --strict --explicit-package-bases src tests` and `uv run lint-imports` pass.
- [ ] Offline tests pass with `>= 85%` branch coverage (`uv run pytest --ignore=tests/meta -m "not slow and not live_llm and not ui" --cov=pred17ator --cov-branch`).
- [ ] If `frontend/` changed: `cd frontend && npx tsc --noEmit && npm run build` ran cleanly, `src/pred17ator/web/static/` is updated with no stale assets, and Playwright UI E2E (`uv run pytest tests/ui/test_studio_human_e2e.py -q`) passes.
- [ ] If behavior, security controls, configs, or prompts changed: living `docs/*.md`, `config/prompts.lock.yaml`, and/or `config/CHANGELOG-config.md` are updated accordingly.
