<!-- Doc version: 2.0 · Last updated: 2026-12-22 · Status: Production-synced (Round 2 · X-Only · Dual Provider · Hybrid X Studio) · Owner: Lead Engineer -->
<!-- v2.0 changelog: Synchronised all 19 living Markdown documents with pred17ator v0.2.0: Python 3.14.11 + uv >= 0.14.0, 100% X-only scope (removed Medium/WeChat/CN-toxicity/Streamlit), FastAPI :8000 + React 19/TS/Vite/Tailwind Hybrid X Studio (full rewrite of Doc #5), Dual-Provider gateway (OpenRouter + Direct Google Gemini API), Gemini 4 Neon with default Maximum Thinking Level ("max"), Nano Banana 3 images, latest Google Omni 1.2 Flash video (`google/gemini-omni-1.2-flash`), live dynamic model catalog, persistent SQLite $5.00 global budget cap, 17 SHA-256-locked YAML prompts, 44 ADRs (ADR-0001..0044), and deletion of obsolete build logs, superseded review summaries, and legacy agent harnesses. -->

# Comprehensive Document Inventory (`pred17ator v0.2.0`)

All **19 living Markdown documents** in the repository are indexed below and kept synchronized with the codebase. Obsolete build logs (`implementation_summary.md`, `implementation_plan.md`, `task_implementation_workflows.md`), superseded review summaries (`review_summary*.md`), and legacy agent harnesses (`.opencode/`, `.junie/`) have been permanently removed.

## Core Specifications (13 Numbered Docs)

| # | Document | Path | Version | Category | Scope & Current Ground Truth |
|---:|---|---|---:|---|---|
| 1 | **Product Requirements Document (PRD)** | [product_requirements_document.md](product_requirements_document.md) | **v2.0** | Product | X-only vision, 7 core requirements, US-01..05, cycle bounds, 7-dim Critic rubric (`>= 85.0`), `$5.00` global cap, Dual-Provider & Thinking Level requirements |
| 2 | **System Architecture Document (HLD)** | [02_system_architecture_hld.md](02_system_architecture_hld.md) | **v2.0** | Architecture | Hub-and-spoke LangGraph (`>=1.1,<2.0`) topology with `topic_checkpoint`, `AsyncSqliteSaver`, 11 agents, Dual-Provider gateway, FastAPI+React `:8000` Studio |
| 3 | **Data Pipeline & Flow Specification** | [03_data_pipeline_and_flow_specification.md](03_data_pipeline_and_flow_specification.md) | **v2.0** | Architecture | End-to-end X pipeline flow, `topic_checkpoint` & HMAC `human_checkpoint` interrupts, WebSocket live streaming, inline edit/polish, media & memory writeback |
| 4 | **Detailed Feature Specifications** | [04_detailed_feature_specifications.md](04_detailed_feature_specifications.md) | **v2.0** | Features | Actionable FR/AC/BR rules for X single/thread modes, Provider/Model/Thinking controls, 3-angle picker, inline composer, storyboard, safety gate, dry-run/live X publish |
| 5 | **UI/UX Design Specifications — Hybrid X Studio** | [05_ui_ux_design_specifications_and_mockup_deck.md](05_ui_ux_design_specifications_and_mockup_deck.md) | **v2.0** | UX / Design | Complete rewrite for FastAPI `:8000` + React 19/TS/Vite/Tailwind CSS v4 SPA (dark + light themes, `ZenLauncher`, `ModelSettingsModal`, `AnglePicker`, `XThreadComposer`, `StoryboardCanvas`, `CompanionRail`, drawers, `PublishModal`) |
| 6 | **Project Directory Structure & Coding Standards** | [06_project_directory_structure_and_coding_standards.md](06_project_directory_structure_and_coding_standards.md) | **v2.0** | Standards | Exact cleaned repo layout, Python `3.14.11`, `uv >= 0.14.0`, `ruff`/`black`/`mypy --strict`, `import-linter` (layered + agent-isolation), `autoescape=False` prompts |
| 7 | **Interface & Contract Specifications** | [07_interface_and_contract_specifications.md](07_interface_and_contract_specifications.md) | **v2.0** | Technical | Pydantic v2 contracts (`StrictModel` `strict=False`), `Platform = Literal["x"]`, 13-value `NextNode`, 38-field `GraphState`, Dual-Provider `LLMRequest`, `ModelCatalogService`, FastAPI REST/WS schemas |
| 8 | **Prompt Library Catalog** | [08_prompt_library_catalog.md](08_prompt_library_catalog.md) | **v2.0** | AI-Specific | Exact catalog of all **17 SHA-256-locked YAML prompts** (`prompts/v1.0/`), `autoescape=False` rendering, server-side `<thinking>` stripping, model/thinking routing |
| 9 | **Test Strategy & Acceptance Test Plan** | [09_test_strategy_and_acceptance_test_plan.md](09_test_strategy_and_acceptance_test_plan.md) | **v2.0** | Quality | Test pyramid, `.github/workflows/pr.yml` gates (combined line+branch `>= 85%`), verified `tests/acceptance/at_catalogue.yaml`, Playwright human-mimicking GUI E2E, `@pytest.mark.live_llm` |
| 10 | **Architecture Decision Records (ADRs)** | [10_architecture_decision_records.md](10_architecture_decision_records.md) | **v2.0** | Architecture | Immutable decision log (**ADR-0001..ADR-0044** inline in Doc #10), synchronized §8 index, superseding Round 1 & Round 2 ADRs (`ADR-0040..0044`) |
| 11 | **Deployment & Operations Runbook** | [11_deployment_and_operations_runbook.md](11_deployment_and_operations_runbook.md) | **v2.0** | Operations | Self-hosted `uv run pred17ator serve` + CLI commands + Helm chart (`deploy/helm/pred17ator/`), `.env` dual-provider setup, `HTTPS_PROXY` X bypass, SQLite `$5.00` guard + labeled Phase-3 targets |
| 12 | **Security & Compliance Specification** | [12_security_and_compliance_specification.md](12_security_and_compliance_specification.md) | **v2.0** | Security | Implemented controls (5-layer `InjectionGuard`, regex `PIIScrubber`, fail-closed X `SafetyAgent`, HMAC callbacks, CSP/path-traversal guards, egress allowlist `openrouter.ai`/`generativelanguage.googleapis.com`/`api.x.com`) vs Phase-3 enterprise targets |
| 13 | **Evaluation & Monitoring Plan** | [13_evaluation_and_monitoring_plan.md](13_evaluation_and_monitoring_plan.md) | **v2.0** | Quality | `eval/` calibration harness (`Spearman rho >= 0.70`, 50 X golden items, 20 red-team items), reconciled ADR-0017 `RubricHuman` dimensions, `structlog` + `LangfuseExporter` + `cost_ledger.sqlite` + Phase-3 targets |

---

## Supporting Living Documents (6 Files)

| # | Document | Path | Role |
|---:|---|---|---|
| 14 | **Project README** | [../README.md](../README.md) | Quickstart, architecture diagram, Dual-Provider & Thinking Level setup, CLI & quality gates |
| 15 | **Config Changelog** | [../config/CHANGELOG-config.md](../config/CHANGELOG-config.md) | Append-only governance log for `config/*.yaml` (verified by `pred17ator doctor` & `test_loader.py`) |
| 16 | **Prompts Changelog** | [../prompts/CHANGELOG-prompts.md](../prompts/CHANGELOG-prompts.md) | Append-only governance log for `prompts/v1.0/**/*.yaml` (verified by `test_release_readiness.py`) |
| 17 | **Forensic Auditor Report** | [forensic_auditor_report.md](forensic_auditor_report.md) | Dated zero-trust audit & remediation proof (Round 1 Sections 1–9 + Round 2 Section 10 summary) |
| 18 | **X API Firewall Block Note** | [notes/x-api-firewall-block.md](notes/x-api-firewall-block.md) | Operational diagnosis of egress firewall block on `api.x.com:443` and ADR-0036 `HTTPS_PROXY` tunnel workaround |
| 19 | **Document Inventory** | [document_inventory.md](document_inventory.md) | This canonical index of all 19 living Markdown files |

---

## Key Architectural Upgrades Reflected in v2.0

1. **Python 3.14.11 & `uv >= 0.14.0` (ADR-0040):** 100% prebuilt binary wheels; Python 3.15 blocked upstream by `onnxruntime` and `orjson` (`manylinux_2_39`).
2. **100% X-Only Scope (ADR-0041):** Medium, WeChat, CN toxicity classifiers, `wechatpy`, `spacy`, and `python-telegram-bot` permanently removed.
3. **Hybrid X Studio (ADR-0042):** FastAPI `:8000` + WebSockets + React 19 / TypeScript / Vite / Tailwind CSS v4 SPA replacing legacy Streamlit.
4. **Dual-Provider Gateway, Default Maximum Thinking Level & Google Omni 1.2 Flash (ADR-0043):** First-class support for both **OpenRouter** and **Direct Google Gemini API**, live searchable model pickers via `GET /api/providers/models`, default `"max"` thinking level with model-aware effort mapping and `max_tokens`/`timeout_s` auto-bumping, **Nano Banana 3** images, and **Google Omni 1.2 Flash** (`google/gemini-omni-1.2-flash`) video with native audio.
5. **Persistent SQLite `$5.00` Budget Guard & `AsyncSqliteSaver` (ADR-0044):** Replaces non-existent LiteLLM Proxy and `$20` cap with local WAL-mode SQLite ledgers.
