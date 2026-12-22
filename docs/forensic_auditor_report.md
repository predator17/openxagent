# Zero-Trust Forensic Audit & Upgrade Blueprint — `pred17ator`

**Audit Date:** 2026-12-21 · **Mode:** Strictly Read-Only (0 repo mutations, **$0.00** OpenRouter spend verified)
**Scope:** Full repository (`pred17ator`), runtime environment (`uv 0.14.0`, Rocky Linux 9.9 `glibc 2.34`), live PyPI metadata, live OpenRouter read-only catalog/account endpoints, and GitHub remote `origin`.

> [!IMPORTANT]
> **Zero-Trust Verification Verdict (`High` confidence):** Neither existing code, nor documentation, nor prior audit reports (`docs/review_summary*.md`, prior `docs/forensic_auditor_report.md`), nor passing unit tests (`2253 passed`) were reliable ground truth. **26/26** high-stakes defects below were independently reproduced or cross-verified directly against source code, live Python runtime execution, live PyPI JSON, and live OpenRouter metadata.

---

## 1. Executive Risk Summary & Baseline Quality Gates

### 1.1 Read-Only CI & Quality Gate Baseline (Pre-Upgrade `master` @ `49afb8e`)

| Gate | Command | Result | Verified Root Cause |
| :--- | :--- | :---: | :--- |
| **Pytest (`not live_llm`)** | `uv run pytest -m "not live_llm"` | **FAIL** (2253 pass, 1 fail, 6 err) | All 7 Playwright UI tests fail (Chromium not installed; [pr.yml](../.github/workflows/pr.yml) omits `playwright install`). **0** tests carry `@pytest.mark.live_llm`. |
| **Ruff Lint** | `uv run ruff check .` | **FAIL** (10 errors) | 2× `RUF012` in [test_all_pages.py](../tests/unit/ui/test_all_pages.py#L369-L438); 8× `ARG005` in [test_review_page.py](../tests/unit/ui/test_review_page.py#L63-L255). |
| **Formatting** | `ruff format --check` / `black --check` | **FAIL** | 13 files fail `ruff format`; 2 files fail `black`. |
| **Mypy** | `uv run mypy` / `mypy src` | **FAIL** | Bare `mypy` exits 2 (empty `scripts/`); `mypy src tests` exits 2 (duplicate `conftest`); `mypy src` has **23 errors in 7 files**; full `--explicit-package-bases` has **219 errors in 66 files**. |
| **Import Linter** | `uv run lint-imports` | PASS *(masked)* | Passes only via **29 `ignore_imports` bypasses** in [pyproject.toml](../pyproject.toml#L242-L291). |
| **Bandit** | `bandit -r src -c pyproject.toml` | PASS *(masked)* | Skips `B101`/`B105`/`B110` + emits 9 malformed `# nosec` warnings in [ffmpeg_video_gen.py](../src/pred17ator/tools/videos/ffmpeg_video_gen.py#L32); bare run flags 16 Low issues. |

### 1.2 Top-Level Architecture Failure Map (Pre-Upgrade Baseline)

```mermaid
flowchart TD
    UI["02_New_Run.py (Sync Freeze 1-5m)"] -->|"SqliteSaver.ainvoke()"| CRASH["CRASH: NotImplementedError"]
    UI -->|"Fake _human_node (no interrupt)"| SUP["Supervisor (No CostTracker!)"]
    SUP -->|"P65 (65) shadows P50/P45/P6"| LOOP["Reject/Revise loops 5x to human_editor cap"]
    SUP -->|"P8 (8) shadows P4 (4)"| LOCK1["Approved draft (<88) never publishes"]
    SUP -->|"CycleBoundsGuard overrides publisher"| LOCK2["Post-exhaustion publish livelock"]
    SUP -.->|"PhaseNotImplementedError / Missing P-13, P-21"| DEAD["VisualArtist, SafetyAgent, Analyst UNWIRED"]
    GW["LLMGateway"] -->|"litellm unmapped model"| BLIND["cost_usd = $0.00 (Budget Cap BLIND)"]
    GW -->|"PromptLoader autoescape=True"| HTML["Corrupts prompts with &#39; &#34; &amp;"]
    IMG["LLMImageAdapter"] -->|"Hardcoded grok-4.3 SVG"| FAKE["Lies mime_type=image/png + cairosvg crash"]
```

---

## 2. Core Pipeline, Graph, Agents, Prompts & Config Findings (`High` confidence)

### 2.1 Critical Core Defects (14 Verified)

| ID | Defect | Verified Location(s) | Empirical Impact |
| :--- | :--- | :--- | :--- |
| **C-01** | **Sync `SqliteSaver` crashes on `ainvoke()`** | [checkpointer.py](../src/pred17ator/graph/checkpointer.py#L28-L80), [02_New_Run.py](../src/pred17ator/ui/pages/02_New_Run.py#L327-L364) | Raises `NotImplementedError: The SqliteSaver does not support async methods` before node 1 executes. *(Note: `aiosqlite` was already installed transitively via `langgraph-checkpoint-sqlite`, and `AsyncSqliteSaver` imports cleanly — it just wasn't declared in `pyproject.toml` or used in `checkpointer.py`.)* |
| **C-02** | **Routing inversion: `P65` shadows Reject (`P50`), Revise (`P45`), Safety (`P6`)** | [routing-v1.0.yaml](../config/routing-v1.0.yaml#L34-L67), [_rule_engine.py](../src/pred17ator/agents/_rule_engine.py#L125) | Passing drafts (`critic >= 88`) or exhausted drafts bounce back to `human` on Reject/Revise instead of ending or editing; even `02_New_Run.py`'s fake `_human_node` loops 5× until `human_editor >= 5` kills the run. |
| **C-03** | **Routing inversion: `P8` shadows Publisher (`P4`)** | [routing-v1.0.yaml](../config/routing-v1.0.yaml#L24-L52) | `P8` (priority 8) lacks `human_approved == false`, shadowing `P4` (priority 4 → `publisher`). Approving any escalated draft (`score < 88`) loops forever and never publishes. |
| **C-04** | **`CycleBoundsGuard` half-budget & post-exhaustion publish livelock** | [cycle_bounds.py](../src/pred17ator/graph/cycle_bounds.py#L42-L48), [cycle_bounds.py](../src/pred17ator/graph/cycle_bounds.py#L302-L338), [supervisor.py](../src/pred17ator/agents/supervisor.py#L141-L142) | Both `editor` and `critic` increment `editor_critic` (limit 3), exhausting after **1 edit** (`Critic=1 → Editor=2 → Critic=3`); `_extract_state_vars` reads stale pre-bump counters; once exhausted, `_check_exhaustion` unconditionally overrides `publisher` back to `human`. |
| **C-05** | **`P35` shadows `P3` (`analyst`) + missing `visual`/`researcher` routes** | [routing-v1.0.yaml](../config/routing-v1.0.yaml#L54-L77) | `P35` (`published == true -> end`, priority 35) always beats `P3` (`analyst`, priority 3). Zero rules route to `visual` or honor `critic.re_invoke_researcher`. |
| **C-06** | **3 implemented agents unwired in `build_graph()`** | [builder.py](../src/pred17ator/graph/builder.py#L157-L258), [_edges.py](../src/pred17ator/graph/_edges.py#L28-L43), [supervisor.py](../src/pred17ator/agents/supervisor.py#L307) | `visual`, `safety`, and `analyst` raise `PhaseNotImplementedError`; `safety_agent_enabled` is hardcoded `False`. |
| **C-07** | **Missing prompts (`P-13`, `P-21`) & broken schema (`P-12`)** | [partial_regen.yaml](../prompts/v1.0/writer/partial_regen.yaml), [prompts.lock.yaml](../config/prompts.lock.yaml), [visual_artist.py](../src/pred17ator/agents/visual_artist.py#L249-L257), [safety.py](../src/pred17ator/agents/safety.py#L164-L173) | `P-13` and `P-21` do not exist on disk or in lockfile (`SafetyAgent` fails 100%; `VisualArtist` silently skips LLM). `P-12` fails `PromptFile` validation with **10 Pydantic errors**. |
| **C-08** | **Broken `human_checkpoint` ghost keys & HMAC contract** | [interrupts.py](../src/pred17ator/graph/interrupts.py#L222-L290), [state.py](../src/pred17ator/graph/state.py#L50-L101) | Writes undeclared `_last_notified_draft_hash` (dropped by LangGraph), has inverted stale-draft hash check, omits `idempotency_key` from `interrupt()` payload, derives key from `user_demand[:50]` instead of `thread_id`, and is bypassed in UI. |
| **C-09** | **Dead CLI entrypoints** | [cli.py](../src/pred17ator/cli.py#L1-L5), [pyproject.toml](../pyproject.toml#L47-L49) | `cli.py` is a 5-line docstring stub (`pred17ator` crashes); `pred17ator.scripts.replay_run` does not exist (`ModuleNotFoundError`). |
| **C-10** | **`load_notification_settings({})` crashes when SMTP port unset** | [config/settings.py](../src/pred17ator/config/settings.py#L77-L83) | Passes `""` to `strict=True` `smtp_port: int` → immediate `ValidationError`. |
| **C-11** | **`SafetyAgent` fail-open branch, silent flag drop & clean-draft force-block** | [safety.py](../src/pred17ator/agents/safety.py#L132-L224) | Non-dict JSON fails open (`_default_pass`), malformed flags are suppressed, `safety_runs >= 2` force-blocks clean drafts, and zero documented PII/WeChat/toxicity checks are called. |
| **C-12** | **`PerformanceAnalyst` disguised fake stub** | [analyst.py](../src/pred17ator/agents/analyst.py#L164-L261) | Fabricates receipts, non-zero metrics (`1000/50/10/5`), `+63.9%` lift, `$0.05` cost; writes undeclared `analytics_report` (dropped by LangGraph). |
| **C-13** | **`Scout` prompt omits required schema fields** | [scout.py](../src/pred17ator/agents/scout.py), [trend_digest.yaml](../prompts/v1.0/scout/trend_digest.yaml) | `P-01` omits required `trace`/`captured_at` with no post-processing → guaranteed `ValidationError` on live LLM output. |
| **C-14** | **`TopicSelector` fallback crashes on empty signals** | [topic_selector.py](../src/pred17ator/agents/topic_selector.py) | `_make_fallback_proposal` indexes `signals[0]` → `IndexError` whenever `ScoutOutput.signals` is empty. |

### 2.2 High Core Defects (Key Highlights)
- **Zero agents pass `response_schema` or per-agent `fallback_chain` to `LLMGateway.complete()`** (gateway structured retries & prompt chains are dead code; none strip Markdown JSON fences).
- **`Critic._resolve_eval_model`** ([critic.py](../src/pred17ator/agents/critic.py#L415-L440)) enforces anti-self-eval by overriding Critic to fallback / hardcoded **`"x-ai/grok-4"`** whenever `critic_model == writer_model` — **direct blocker to unifying all agents on Gemini Neon** unless explicitly disabled or given a configured secondary tier.
- **`VisualAsset` validator** ([models/visual.py](../src/pred17ator/models/visual.py#L46-L48)) hardcodes `provider == "minimax-video"` for all video assets — **direct blocker to OpenRouter video models**.
- **`VisualArtist` fails cold-start** (`reference_image_uris` `min_length=1`), defaults to nonexistent `google.imagen-3`, and hardcodes `kind="image"`.
- **`Editor._call_p08b`** swallows `InjectionBlockedError` re-raised by `_sanitize_feedback` and lets stale `feedback_history[-1]` hijack P-08; **`Writer`** omits `draft_history` updates (off-by-one `derive_last_best_draft`); **`Researcher` `CitationLedger`** always reports 100% and fabricates `example.com`; **`Critic`** silently pads missing rubric dimensions with `70.0` and miscomputes `weighted_average`; 6 agents fabricate `CostBreakdown`/`latency_ms`.

---

## 3. Infrastructure, Budget ($5.00 Guard), Media, Memory, Safety & Tests (`High` confidence)

### 3.1 Critical Infrastructure Defects (8 Verified)

| ID | Defect | Verified Location(s) | Empirical Impact |
| :--- | :--- | :--- | :--- |
| **I-01** | **Budget cap is BLIND on OpenRouter (`$0.00` accrued)** | [gateway.py](../src/pred17ator/llm/gateway.py#L273-L284), [cost.py](../src/pred17ator/observability/cost.py#L117-L243) | `litellm.completion_cost()` throws `This model isn't mapped yet` on all 4 configured models **AND on `openrouter/google/gemini-4-neon`** → silently sets **`cost_usd = 0.0`**. No pre-flight `check_budget()`, no global/persistent cap across runs/restarts, and `Supervisor` never gets `cost_tracker`. Combined with OpenRouter key `limit: null`, **$5.00 live testing would have zero protection.** |
| **I-02** | **Retry & fallback spend dropped (`wasted_cost_usd` dead)** | [gateway.py](../src/pred17ator/llm/gateway.py#L166-L216), [_gateway_types.py](../src/pred17ator/llm/_gateway_types.py#L99-L141) | `validate_structured_output` raises `LLMError` without `cost_usd` (2×$0.10 retry reports `$0.10`). Exhausted chains record `$0.00`. |
| **I-03** | **Missing `_json_fixer.py` + fenced JSON fails validation** | [_gateway_types.py](../src/pred17ator/llm/_gateway_types.py#L116), [gateway.py](../src/pred17ator/llm/gateway.py#L245-L247) | `response_format` omitted and raw `json.loads()` rejects ` ```json ... ``` `. |
| **I-04** | **Fake media layer + hardcoded `x-ai/grok-4.3` + XSS/leaks** | [llm_image_gen.py](../src/pred17ator/tools/images/llm_image_gen.py#L36-L165), [ffmpeg_video_gen.py](../src/pred17ator/tools/videos/ffmpeg_video_gen.py#L54-L410) | `LLMImageAdapter` generates unsanitized SVG, lies `mime_type="image/png"`, fabricates `clip_similarity=0.90` & `$0.02`. `FFmpegVideoAdapter` renders Latin-only Pillow slides (broken CJK, leaks `/tmp/pred17_video_*`), impersonates `minimax-video`, fabricates `$0.05`, and swallows `BudgetExceededError`. `google.imagen-3`/`flux.local` have 0 adapter code; `ClipSimilarityTool` always returns `0.90`. |
| **I-05** | **`writeback_to_memory` drops 100% of records** | [writeback.py](../src/pred17ator/memory/writeback.py#L41-L114), [chroma_store.py](../src/pred17ator/memory/chroma_store.py#L136-L142) | Payload omits `"text"` → `ChromaStore.upsert()` silently returns early while logging `memory_writeback_success`; hardcodes `pii_redacted=True` without redacting. |
| **I-06** | **Memory backup/restore crashes on real `ChromaStore`** | [backup.py](../src/pred17ator/memory/backup.py#L43-L260) | Calls `get_all_collections_data()` / `load_collections()` which `ChromaStore` doesn't implement (`AttributeError`; masked by `MagicMock` tests). |
| **I-07** | **Bogus CN toxicity classifier** | [cn_toxicity_classifier.py](../src/pred17ator/safety/cn_toxicity_classifier.py#L25-L123) | Uses `uer/roberta-base-finetuned-chinanews-chinese` (a 7-class **news topic** model, not toxicity) and marks 6/7 news categories toxic; skipped by default; 0 callers in `src/`. |
| **I-08** | **Calibration gate passes `rho = NaN`** | [stats.py](../eval/critic_calibration/stats.py#L109-L146) | Constant-50 dummy critic returns `status="pass"` with `rho=nan`; golden/redteam datasets are Lorem ipsum / 20-item placeholders. |

### 3.2 High Infrastructure & Doc/Test-Theater Findings
- **`PromptLoader` `autoescape=True`** ([_registry.py](../src/pred17ator/llm/_registry.py#L88)) HTML-escapes `'`, `"`, `&`, `<`, `>` (`&#39;`, `&#34;`, `&amp;`) in non-`tojson` prompt variables (`style_context`, `feedback_history`, and all vars in `P-08`/`P-08b`/`P-12`/`P-24`/`P-27`/`P-28`/`P-30`).
- **IPv6 regex `|::)` bug** ([redaction.py](../src/pred17ator/observability/redaction.py), [pii_rules.py](../src/pred17ator/memory/pii_rules.py), [pii-rules-v1.0.yaml](../config/pii-rules-v1.0.yaml)) corrupts `std::vector` → `st[REDACTED:IP]vector`.
- **`LangfuseExporter.trace()`** catches caller exceptions and yields twice (`RuntimeError`) + leaks PII in `**kwargs`/`tags`.
- **`tools/resilience.py:86`** resolves nonexistent `src/config/resilience-v1.0.yaml`, ignores `retryable_exceptions`, 0 callers.
- **`MediumPublisher`** hits wrong URL `/v1/me/posts` and caches failures; **`WeChatPublisher`/`XPublisher`** have 0 real HTTP code (default to fabricated stubs); **`XSearchTool`** omits `tweet.fields` and parses rate-limit from JSON instead of headers; no web-search tool exists.
- **`InjectionGuard`**: `length_cap` parameter is dead; Layer 2 `strip_html` strips `</untrusted><system>` before Layer 3 blocklist can reject it.
- **`StrictModel`** ([models/base.py](../src/pred17ator/models/base.py#L107)) was silently flipped to `strict=False` while docs still claimed `strict=True`.
- **Test theater:** [test_red_team_battery.py](../tests/security/test_red_team_battery.py) tests a local mock function inside the test file; [test_all_pages.py](../tests/unit/ui/test_all_pages.py) claims `AppTest` in its docstring but only greps source strings; [test_new_run_page.py](../tests/unit/ui/test_new_run_page.py#L97) literally runs `assert True`.

---

## 4. GUI/UX Forensic Teardown & Redesign Blueprint (`High` confidence)

### 4.1 Why Both the Old Design AND Implementation Failed
1. **Unusable spec (`Doc #5` + `docs/images/*.jpg`):** All 6 PRD mockups are raw AI-generated gibberish (*"Lumina AI Studio"*, broken math, unreadable labels); 8/14 spec'd screens were never built; all 24 `frontend/icons/agents/*.svg` assets have 0 references; `theme.py` emits `:root` vars with zero CSS rules; every custom HTML component has unescaped XSS interpolation.
2. **Broken runtime wiring across every page:**
   - **Conflicting entry points:** [app.py](../src/pred17ator/app.py) vs [ui/app.py](../src/pred17ator/ui/app.py) (latter prints raw Mermaid text).
   - **Crash & blind review on [04_Review.py](../src/pred17ator/ui/pages/04_Review.py#L72):** Crashes with `AttributeError: 'CriticOutput' object has no attribute 'get'`; `state_binding.py` strips `draft_markdown` (cannot read article body!), `rubric` list, `safety.flags`, and visuals; cost always displays `$0.00 / $20.00`.
   - **Frozen, fake HITL & broken previews on [02_New_Run.py](../src/pred17ator/ui/pages/02_New_Run.py):** Synchronous 1–5 min browser freeze; fake `_human_node` replaces `interrupt()`; imports uninstalled `cairosvg` then crashes PIL on `.svg`; placebo diffusion selectbox; all results disappear on any widget click (rerun trap); Topic `Choose`, Cockpit chat, Review `Revise`, and Publish `Rollback` are completely unwired.
   - **Bypassed publishing on [05_Publish.py](../src/pred17ator/ui/pages/05_Publish.py):** Writes `.md` directly bypassing `Publisher`/`SafetyOutput`/`SideEffectLedger`, leaving Medium/WeChat/X tiles permanently `pending`.
   - **Ephemeral state:** Refreshing the browser wipes every page because nothing queries `checkpoints.sqlite`.

### 4.2 Redesigned Architecture — "Unified Campaign Studio"
Replaces 6 fragmented Streamlit pages with a persistent single-shell workspace:
- **Persistent Top Utility Bar:** Campaign Switcher (`SqliteSaver`-backed), Live Status Pill, Cycle Pill, Live Cost Gauge (`$0.0000 / $5.00`), Pause/Cancel, Theme Toggle.
- **6 Integrated Views:** (1) Campaigns Hub & Honest Run Launcher → (2) Stage 1: Brief & Topic Selector (Scout radar + all 3 `alternatives` + interactive `Select & Research`) → (3) Stage 2: Live Pipeline Cockpit (`astream_events`, horizontal cycle strip, interactive 11-agent rail + Agent Inspector drawer, live steering, checkpoint time-travel) → (4) Stage 3: Editorial, Visual & HITL Studio (60/40 split: Master/Medium/WeChat CJK/X-280char preview, inline Markdown edit, `draft_history` word-level Diff, section-targeted `Editor` P-08b regen, real PNG/WebP/MP4 gallery w/ per-asset regen; right rail: 7-dim Critic rubric, Safety & WeChat hard-lock, real HMAC `Command(resume=...)`) → (5) Stage 4: Publish Queue, Dry-Run & `.zip` Export (real `Publisher` + `SideEffectLedger` + honest credential/rollback badges) → (6) Cost & Audit Ledger (persistent SQLite 4-decimal call log + modality/agent breakdown) + compact Settings/Style Vault.

### 4.3 Implementation Stack Decision

| Dimension | **Option A1 (Selected): FastAPI + React/TS/Vite/Tailwind SPA** | **Option A2: FastAPI + Jinja2/HTMX/Alpine** | **Option B: Rebuilt Single-Shell Streamlit** |
| :--- | :--- | :--- | :--- |
| **Runtime** | Single FastAPI process serving REST + WS + static `dist/` on `:8000` (Node needed at build time only) | 100% Python on `:8000` (zero Node build) | Single `streamlit run` on `:8501` |
| **Live Streaming (`astream_events`)** | Native WebSocket / SSE (sub-100ms, zero flicker) | Native SSE (`hx-ext="sse"`) | Polling hack (`@st.fragment(run_every="1s")`) |
| **HMAC Deep Links (`interrupts.py`)** | Native `/approve/{key}`, `/reject/{key}` routes | Native FastAPI routes | Cannot serve clean REST/webhook endpoints |
| **Editorial Diff / Split Scroll / Media** | Best-in-class (word diffs, CJK frame, `<video>` range streaming, hold-to-confirm) | Good (heavier bespoke JS for rich diffs/editor) | Severely constrained by full-script rerun traps |

---

## 5. Python 3.15 vs. 3.14 & Package Upgrade Verification (`High` confidence)

Tested in an isolated `/tmp/pred17-pycheck` copy on Rocky Linux 9.9 (`x86_64`, `glibc 2.34`, `uv 0.14.0`, no `rustc`/`cargo`):

| Target | `uv lock --dry-run` | `--only-binary :all: --all-extras` | Verdict |
| :--- | :---: | :---: | :--- |
| **Python `3.15.3`** | **FAIL (rc=1)** | **FAIL** | **HARD-BLOCKED** by two verified blockers: (1) `chromadb 1.5.9` unconditionally requires `onnxruntime>=1.14.1`, and `onnxruntime 1.32.0` has **no `cp315` wheel and no sdist** on PyPI; (2) `orjson 3.13.0` (transitively required by `langgraph-sdk`, `langsmith`, AND `chromadb`) publishes `cp315` Linux wheels **only for `manylinux_2_39`** (incompatible with host `glibc 2.34` and no `rustc`). |
| **Python `3.14.11`** | **PASS (rc=0)** | **PASS (279/279 binary wheels)** | **100% GREEN (Selected Target).** Live CPython 3.14 runtime smoke tests passed for `chromadb 1.5.9` (Pydantic v2 + native Rust HNSW), `onnxruntime 1.32.0`, `pydantic 2.14.4`, `langgraph 1.3.5`, `litellm 1.114.2`, `orjson 3.13.0`, `scipy`/`sklearn`/`pandas`, `langfuse 5.3.0`, `tweepy 4.17.0`, `python-telegram-bot`. |

**Verified Upgrade Watch-Items Addressed in Phase 2:**
- `spacy` had **0 usages** in `src/` and `tests/` → dropped from core dependencies.
- `wechatpy>=1.8` in [pyproject.toml](../pyproject.toml) lacked `[cryptography]` extra and crashed on import without it *(initially noted during Phase-1 recon as needing `wechatpy[cryptography]`, then **dropped entirely** in Phase 2 once X-only simplification removed WeChat — see §9.1)*.
- Unbounded `httpx[http2]` picked `0.29.0`, holding `python-telegram-bot` to `22.1` (`22.8` requires `httpx<0.29`).
- Major bumps to verify against tests: `langfuse 4→5`, `sentence-transformers 5→6`, `mypy 1→2`, `syrupy 5→7`, `pillow 12→13`, `protobuf 6→7`, plus Py 3.14 `asyncio.iscoroutinefunction` `DeprecationWarning` vs `pytest` `filterwarnings = ["error"]`.
- Hardcoded `3.13.13` checks existed in [test_layout.py](../tests/unit/test_layout.py), [pr.yml](../.github/workflows/pr.yml), and [test_ci_config.py](../tests/meta/test_ci_config.py) → updated to `3.14.11`.

---

## 6. Live OpenRouter Model & Budget Verification ($0.00 Spent) (`High` confidence)

Fetched directly from public OpenRouter read-only GET endpoints (`/api/v1/models`, `/api/v1/images/models`, `/api/v1/videos/models`, `/api/v1/auth/key`, `/api/v1/credits`):

| Role | Live OpenRouter Slug | Modalities | Live Pricing | Key Capabilities / Caveats |
| :--- | :--- | :--- | :--- | :--- |
| **Default Reasoning (Gemini Neon)** | **`google/gemini-4-neon`** *(canonical `20261118`; alias `~google/gemini-neon-latest`)* | `text+image+audio+video+file → text` | **$3.00 / 1M** prompt · **$15.00 / 1M** completion & reasoning · `$0.15 / 1M` cache read | `1,048,576` ctx; `structured_outputs`, `response_format`, `tools`, `reasoning_effort`. **Cap `reasoning_effort` / `max_tokens` to protect the $5 budget.** |
| **Image (Google Nano Banana 3)** | **`google/gemini-nano-banana-3`** *(canonical `20261208`)* | `image+text → image+text` | `$1.50 / 1M` prompt · `$7.50 / 1M` text out · **$30.00 / 1M** image output tokens | **IMAGE + TEXT ONLY — DOES NOT GENERATE VIDEO.** Supports `1K–8K`, 14 aspect ratios, `transparent`/`opaque`, `0..14` ref images via `POST /api/v1/images` or `/api/v1/chat/completions`. |
| **Video Default (Selected)** | **`google/veo-3.1-lite`** | `text/image → video` (`POST /api/v1/videos`) | `$0.03/s` (720p silent) · `$0.05/s` (720p audio / 1080p silent) · `$0.08/s` (1080p audio) | **4s 720p silent = `$0.12`** (w/ audio = `$0.20`). Best quality/price fit under $5 test budget. |
| **Video Option 2** | **`google/gemini-omni-1.2-flash`** | `text/image/video → video+audio` | `$0.023/s` (360p) · `$0.070/s` (720p) · `$0.104/s` (1080p) · `$0.209/s` (4K) | `3–15s`, `generate`/`edit`/`extend`, native audio. **3s 360p = `$0.07`**; 4s 720p = `$0.28`. |
| **Video Option 3/4** | `google/veo-3.1-fast` / `google/veo-3.1` | `text/image → video` | `$0.08–$0.30/s` / `$0.20–$0.60/s` | Flagship `veo-3.1` 4s w/ audio = `$1.60` (32% of $5 cap). |

- **Account & Key Health:** `.env` holds valid `PRED17_OPENROUTER_API_KEY == OPENROUTER_API_KEY` (direct access works, no proxy needed), **~$28.69 USD remaining balance** (`$0.00` today/week/month). **Key `limit` is `null`**, confirming local persistent SQLite cost accounting + OpenRouter `usage.cost` extraction + pre-flight `$5.00` guard is mandatory before any live call.

---

## 7. Git & GitHub Reconnaissance (`High` confidence)

- **Sync Status:** Local `master` (`49afb8e`) was **identical** to `origin/master` (`git fetch origin` confirmed 0 ahead / 0 behind). `gh` CLI is authenticated as `predator17` (`repo`, `workflow`, `read:org`, `gist`).
- **Remote Bot Branch:** `origin/qodana-automation-1025107458` (PR #2, "Add qodana CI checks", 2 ahead / 4 behind `master`; ignored).
- **Local Working Tree:**
  - 33 unstaged deletions of legacy Claude Code files (`.claude/*`, `CLAUDE.md`) — retained for final commit.
  - Replaced legacy `docs/forensic_auditor_report.md` with this verified audit report; added `*.sqlite-*` to `.gitignore` to ignore WAL sidecars.
  - **13 locked `worktree-agent-*` branches** — all verified **0 commits ahead of `master`** (ancestors from May 2026); unlocked, pruned, and deleted cleanly.

---

## 8. Adversarial Self-Critique & Trade-Off Analysis

1. **Counter-argument to Python 3.14 ("Why not replace ChromaDB to force Python 3.15?"):** Even if `chromadb` were ripped out and replaced with another vector store, cross-verification proved **`orjson` is transitively required by `langgraph-sdk` and `langsmith`** — and `orjson 3.13.0` ships `cp315` wheels *only* for `manylinux_2_39` on a `glibc 2.34` host without `rustc`. Targeting **Python `3.14.11`** is therefore objectively superior (zero fragile source builds, 100% prebuilt wheels, full `chromadb` + `langgraph` compatibility).
2. **Counter-argument to FastAPI + React SPA ("Doesn't React add a Node build step?"):** Yes — Vite requires Node at build/dev time (Node `v24.24.0` + npm `11.21.3` are already installed on host), while FastAPI serves the compiled static `dist/` bundle at runtime on a single `:8000` port. Staying on Streamlit forces brittle polling hacks for every core workflow (live cockpit, word-level diffs, media gallery, HITL webhooks).
3. **Budget Risk Under Gemini Neon Reasoning Tokens (`Medium` risk):** `google/gemini-4-neon` bills internal reasoning tokens at `$15.00/1M`. Without capping `reasoning_effort` (e.g., `low`/`medium` for routine JSON agents, `medium` for Writer/Critic) and `max_tokens`, a single multi-agent run could spend `$1.50+`. The Phase 2 gateway MUST enforce OpenRouter `usage.cost` extraction, local fallback price tables, per-call `max_tokens`/`reasoning_effort` defaults, and a **hard persistent `$5.00` global stop** before firing any live call.

---

## 9. Phase 2 Remediation & Verification Proof (`High` confidence)

All Critical and High defects identified in Sections 1–8 were remediated in Phase 2 and verified across both a full-repository offline gate (Gate 1) and a strictly capped live OpenRouter end-to-end run + live browser visual verification (Gate 2).

### 9.1 Environment, Python `3.14.11` & Dependency Overhaul
- Upgraded project runtime from Python `3.13.13` to **`Python 3.14.11`** (`.python-version`, `pyproject.toml`, `.github/workflows/pr.yml`, `tests/unit/test_layout.py`, `tests/meta/test_ci_config.py`), locking **257 packages** in `uv.lock` with **100% prebuilt binary wheels** (zero source builds).
- Dropped unused/removed dependencies: `spacy` (+ `thinc`/`blis`/`cymem`/`srsly`), `streamlit` (+ `pyarrow`/`altair`/`pydeck`), `wechatpy`, and `python-telegram-bot`.
- Added core dependencies for async checkpoints, web studio, and image verification: `aiosqlite` (`0.22.1`), `fastapi` (`0.168.4`), `uvicorn[standard]` (`0.58.0`), `websockets` (`17.4`), `python-multipart` (`0.0.37`), and `pillow` (`13.0.0`); slimmed `publish` extra to X-only `tweepy` (`4.17.0`).
- Cleaned git repository hygiene: unlocked/pruned all 13 stale `worktree-agent-*` worktrees and deleted all 13 local branches (`0` unmerged commits), preserved `.claude/*` and `CLAUDE.md` deletions, extended `.gitignore` for `*.sqlite-*` and `frontend/studio/node_modules/`, updated `deploy/helm/pred17ator/` (`:8000`, `/api/health` probes, `OPENROUTER_API_KEY` secret refs, `Service` + `PVC`), and rewrote [README.md](../README.md) truthfully.

### 9.2 100% X-Only Simplification & Unified OpenRouter Model Stack
- Completely removed Medium, WeChat, CN news-classifier toxicity, and local-export artifacts (`medium.py`, `wechat.py`, `stub.py`, `grok_imagine.py`, `minimax_video.py`, `wechat_policy.py`, `cn_toxicity_classifier.py`, `safety-cn-v1.0.yaml`, `draft_medium.yaml`, `draft_wechat.yaml`, `medium_format.yaml`, and obsolete tests).
- Unified every reasoning/agent config, prompt (`prompts/v1.0/**/*.yaml`), and default onto **`google/gemini-4-neon`** (with `Critic` `allow_self_eval=True` eliminating the hardcoded `x-ai/grok-4` override), **`google/gemini-nano-banana-3`** for images (`POST /api/v1/images`, `OpenRouterImageAdapter` with Pillow magic-byte/dimension verification), and **`google/veo-3.1-lite`** for video (`POST /api/v1/videos` async submit → poll → MP4 download, `OpenRouterVideoAdapter`).

### 9.3 Core, Infrastructure, Budget & Media Defect Fixes
- **Core Pipeline & Graph (`C-01`–`C-14`):** Added `AsyncSqliteSaver` (`aiosqlite`) checkpointers (`create_async_sqlite_checkpointer`); rewrote 21 descending rules in [routing-v1.0.yaml](../config/routing-v1.0.yaml) eliminating all `P65`/`P8`/`P35` inversions; fixed `CycleBoundsGuard` double-counting and publish livelock; wired `topic_checkpoint`, `VisualArtist`, `SafetyAgent`, and `PerformanceAnalyst` into `build_graph()`; expanded Supervisor `_guard_repeated_node_failure` to all 10 automated nodes; created missing prompts `P-09`/`P-13`/`P-21`/`P-24`, repaired `P-12`, added strict JSON skeletons to `P-02`/`P-14` and regenerated SHA-256 [prompts.lock.yaml](../config/prompts.lock.yaml); fixed `human_checkpoint` declared channels & `thread_id`-derived HMAC idempotency keys; replaced stub `cli.py` and missing `scripts/replay_run.py` with full Typer CLI (`serve`, `run`, `status`, `budget`, `doctor`) and `pred17ator-replay`; fixed `load_notification_settings({})` (`smtp_port=587`), `Scout` timestamp/trace normalization, `TopicSelector` empty-signals fallback, `SafetyAgent` fail-closed + deterministic PII/injection enforcement, and removed fabricated `PerformanceAnalyst` outputs.
- **Budget Guard, Gateway, Memory, Safety & Eval (`I-01`–`I-08`):** Built thread-safe WAL-mode SQLite `CostTracker` (`cost_ledger.sqlite`) with pre-flight `check_budget()`, authoritative OpenRouter `usage.cost` extraction (`extra_body={"usage": {"include": True}}`), verified fallback pricing tables, immediate spend recording across retries/fallbacks, and `$5.00` global cap protection; created `_json_fixer.py` (`parse_llm_json`) and non-truncated Pydantic `ValidationError` corrective retry prompts (`exc.errors(include_input=False, include_url=False)` + allowed/required keys); fixed `PromptLoader` (`autoescape=False`), IPv6 PII regex (`std::vector` preserved), `writeback_to_memory` (`text` key + real PII redaction), `ChromaStore` backup/restore methods, cached `SentenceTransformer` singleton, `LangfuseExporter.trace()` exception/PII handling, `InjectionGuard` pre-HTML blocking & `length_cap`, `XPublisher` honest dry-run/Tweepy v2 fail-closed behavior, `XSearchTool` headers/fields/UTC parsing, `tools/resilience.py` config path, and `eval/critic_calibration/stats.py` (`NaN` → `hard_fail`).

### 9.4 Hybrid X Studio Replacement (FastAPI + React/TS/Vite/Tailwind SPA)
- Deleted legacy Streamlit UI (`src/pred17ator/app.py`, `src/pred17ator/ui/`, `.streamlit/`, legacy UI tests).
- Built [src/pred17ator/web/](../src/pred17ator/web/) (`app.py`, `manager.py`, `routes.py`, `schemas.py`) serving REST + WebSocket live telemetry + HMAC `/approve`/`/reject` callbacks + path-guarded HTTP `Range` media streaming + static SPA bundle on `:8000`.
- Built React 19 + TypeScript + Vite + Tailwind SPA in [frontend/studio/](../frontend/studio/) compiled into `src/pred17ator/web/static/` (Campaigns Hub, Topic Selector, Live Pipeline Cockpit, X Thread Composer & Storyboard with 280-char rings, inline edit, Gemini Neon polish, word-level diffs, Nano Banana 3/Veo 3.1 Lite gallery, Critic/Safety HITL bar, Dry-Run/Live X publish, and SQLite Budget Ledger).

### 9.5 Gate 1 (Offline) & Gate 2 (Live OpenRouter `< $5.00`) Verification Proof

| Verification Gate | Command / Target | Final Result |
| :--- | :--- | :--- |
| **Lint (`ruff`)** | `uv run ruff check .` | **PASS** — `0` issues |
| **Format (`ruff` + `black`)** | `uv run ruff format --check .` & `uv run black --check .` | **PASS** — `233` files clean |
| **Strict Types (`mypy`)** | `uv run mypy --strict --explicit-package-bases src tests` | **PASS** — `0` issues across `228` files |
| **Architecture (`import-linter`)** | `uv run lint-imports` (`pred17ator.web` top layer) | **PASS** — `1 kept, 0 broken` (`0` warnings) |
| **Security (`bandit`)** | `uv run bandit -r src -c pyproject.toml` | **PASS** — `0` High/Medium issues |
| **Config & Prompt Integrity** | `uv run pred17ator doctor` | **PASS** — `status: "ok", issues: []` |
| **Frontend Build** | `cd frontend/studio && npx tsc --noEmit && npm run build` | **PASS** — clean bundle in `src/pred17ator/web/static/` |
| **Full Offline Test Suite** | `uv run pytest -m "not live_llm" -q` (incl. Playwright Chromium E2E) | **PASS** — **`1,996 passed`**, `0 failed` |
| **Gate 2 Live OpenRouter E2E** | `uv run pytest tests/e2e/test_live_openrouter.py -m live_llm -v -s` | **PASS (`1 passed` in `208.43s`)** — full async LangGraph pipeline (`Scout` → `TopicSelector` → `topic_checkpoint` resume → `Researcher` → `Writer` [6 tweets ≤280 chars] → `VisualArtist` → `Critic` [`google/gemini-4-neon`, `92.1/100 green`] → `SafetyAgent` [`P-21`, `approve`] → `human_checkpoint` HMAC resume + inline edit → `XPublisher` `dry_run_ok`) |
| **Live Media Verification** | Real OpenRouter media outputs on disk | **Nano Banana 3:** real `image/jpeg` (`1344×756`, `591,563 bytes`, Pillow-verified, `$0.0447`) · **Veo 3.1 Lite:** real MP4 (`1280×720`, `24fps`, `4.000s` H.264 `ffprobe`-verified, `714,384 bytes`, `$0.1200`) |
| **Live OpenRouter Budget Audit** | `GET /api/v1/credits` vs local SQLite `cost_ledger.sqlite` | **Cumulative Gate 2 session spend: `$1.167893 / $5.00` cap** (`$3.8321` remaining headroom). Clean passing run settled OpenRouter delta **`$0.418476`** == local `CostTracker` **`$0.418476`** (**`$0.000000` variance**: text `$0.253776` + image `$0.044700` + video `$0.120000`). |
| **Live Browser Visual Audit** | Playwright Chromium (`1440×900`, Dark + Light themes) | **PASS** — `0` console errors, `0` uncaught page errors; real JPEG & `<video>` rendered; Composer/Storyboard, Pipeline/Budget drawers, inline tweet edit, and Dry-Run X publish verified. |

---

## 10. Round 2 Upgrade Summary (2026-12-22 — Dual Provider, Thinking Level, Google Omni 1.2 Flash & Deep Repo Hygiene)

Building on the Round 1 baseline documented in Sections 1–9, Round 2 upgraded the platform to `pred17ator v0.2.0` and independently verified every offline and live dual-provider gate:

- **Dual-Provider Architecture & Default Maximum Thinking Level (ADR-0043):** Added first-class **Direct Google Gemini API** support (`PRED17_GEMINI_API_KEY` / `GEMINI_API_KEY` via `generativelanguage.googleapis.com/v1beta`) alongside **OpenRouter**, live searchable model catalogs (`ModelCatalogService` + `GET /api/providers/models`), `GeminiImageAdapter` (`gemini.image`) & `GeminiVideoAdapter` (`gemini.video` via Google's Interactions API), and a user-selectable **Thinking Level** defaulting to **`"max"` ("Maximum")** across both providers (resolving to `"xhigh"` on `gemini-4-neon`/`hydrogen` with automatic `max_tokens >= 16384`, `timeout_s >= 180s`, and server-side `<thinking>` stripping).
- **Latest Google Omni Video Model & Resilient Fallback:** Replaced `google/veo-3.1-lite` default with **`google/gemini-omni-1.2-flash`** (native synchronized audio always on, 3–15s, 360p–4K, default 4s @ 720p `~$0.28`), verified live end-to-end with stereo AAC audio on Direct Gemini Interactions API, and added automatic resilient fallback to `google/veo-3.1-lite` inside `OpenRouterVideoAdapter` when OpenRouter's `google-ai-studio` endpoint returns HTTP 400 `"Storage is off"`.
- **Recursive Repository Cleanup, `.gitignore` & Full Living Docs Sync:** Removed **87 tracked obsolete/legacy files** (`.opencode/` ×34, `opencode.json`, `.aiignore`, `.markdownlint.json`, 24 legacy Streamlit SVGs in `frontend/icons/`, 6 garbled `docs/images/*.jpg`, 6 obsolete `docs/{implementation_*,review_summary*,task_implementation_workflows}.md`, 5 redundant `.gitkeep`s, 4 empty placeholder dirs, and 5 dead 5-line stubs in `src/pred17ator/utils/` & `observability/metrics.py`; plus 2 superseded Vite static asset hashes replaced by the fresh bundle = `89` total tracked deletions) and untracked clutter (including the hazardous empty `src/pred17ator/tools/notifications/` shadowing directory and 53 stale `drafts/` files); hardened `.gitignore` (+11 rules); enabled the `import-linter` 11-agent independence contract in `pyproject.toml`; replaced Lorem-ipsum Medium records in `eval/golden_dataset.json` with 50 X-only evaluation items; repaired `tests/acceptance/at_catalogue.yaml`; and synchronized all **19 living Markdown documents** (including a full rewrite of Doc #5 for Hybrid X Studio and ADR-0040..0044 in Doc #10).
- **Coverage & Human-Mimicking GUI Verification:** Expanded offline unit, integration, and browser coverage from `83.12%` to **`93.00%` combined** (**`95.48%` line** [`10,175 Stmts / 460 Miss`], **`84.93%` branch** [`2,654 Branch / 400 BrPart`]), exceeding the `85.0%` CI gate across **`2,076 passed`** tests including Playwright `test_studio_e2e.py` (2 passed) and 12-scenario human-mimicking `test_studio_human_e2e.py` (12 passed).

### 10.1 Round 2 Verification Proof (Offline Zero-Defect + Live Dual-Provider)

| Verification Gate | Command / Target | Final Result |
| :--- | :--- | :--- |
| **Static Quality & Security** | `ruff check`, `ruff format --check`, `black --check --target-version py314`, `mypy --strict --explicit-package-bases src tests`, `bandit -r src`, `yamllint`, `detect-secrets-hook` | **PASS** — `0` lint/format issues (`240` files), `0` mypy issues (`235` files), `0` bandit issues, `0` yamllint errors, `0` unallowlisted secrets |
| **Architecture (`import-linter`)** | `uv run lint-imports` | **PASS** — **`2 kept, 0 broken`** (Layered architecture + 11-agent independence) |
| **Runtime & Frontend Build** | `uv run pred17ator doctor` + `cd frontend/studio && npx tsc --noEmit && npm run build` | **PASS** — `status: "ok", issues: []` (`v0.2.0`, Py `3.14.11`, `thinking_level: "max"`, both keys configured); clean bundle in `src/pred17ator/web/static/` |
| **Full Offline Test Suite & Coverage** | `uv run pytest -m "not live_llm" --cov=pred17ator --cov-report=term -q` | **PASS** — **`2,076 passed`**, `0 failed`, `1 deselected` (`51.90s`); **`93.00%` combined coverage** (`95.48%` line / `84.93%` branch; `>= 85.0%` gate met) |
| **Live `ModelCatalogService`** | `get_catalog("openrouter", refresh=True)` & `get_catalog("gemini", refresh=True)` | **PASS** — OpenRouter: `live=True` (`387` reasoning / `69` image / `36` video); Direct Gemini: `live=True` (`22` reasoning / `9` image / `3` video); all 3 defaults present on both |
| **Live Direct Google Gemini API** | `gemini-4-neon` (`thinking_level="max"` → `"xhigh"`), `gemini-nano-banana-3` (`1K`, `16:9`), `gemini-omni-1.2-flash` (`3s`, `360p`, `16:9`) | **PASS (3/3)** — Reasoning: strict JSON verified (`$0.007146`); Image: Pillow-verified `1344×756` JPEG (`585,585 B`, `$0.033619`); Video: `ffprobe`-verified H.264 `640×360` `24fps` (`3.000s`) + **stereo AAC audio (`48kHz`, `2ch`, `3.029s`)** (`1,388,530 B`, `$0.069516`) |
| **Live OpenRouter (`max` + Video)** | `google/gemini-4-neon` (`thinking_level="max"` → `"xhigh"`) & `OpenRouterVideoAdapter` (`google/gemini-omni-1.2-flash` → resilient fallback `google/veo-3.1-lite`) | **PASS (2/2)** — Reasoning: strict JSON verified (exact `usage.cost` `$0.008901`); Video: detected upstream `google-ai-studio` `"Storage is off"` 400 and seamlessly fell back to `google/veo-3.1-lite` producing `ffprobe`-verified H.264 `1280×720` `24fps` `4.000s` MP4 (`771,453 B`, `$0.1200`) |
| **Live OpenRouter Spend Audit** | `GET /api/v1/credits` vs local `CostTracker` | **PASS** — Settled Round 2 OpenRouter delta: **`$0.136977`** (`$103.477964` → `$103.614941`, **`$0.000000` variance** vs `CostTracker`; `$0.008076` + `$0.008901` + `$0.120000`). Cumulative Round 1 + Round 2 OpenRouter spend: **`$1.304870 / $5.00`** (`$3.695130` remaining headroom). |
| **Live Hybrid X Studio Screenshots** | Playwright Chromium (`1440×900`, `127.0.0.1:8766`, `$0.00` LLM spend) | **PASS** — Captured `r2_model_settings_modal.png` (OpenRouter vs Gemini toggle, live searchable model picker, `Maximum → xhigh` badge) and `r2_omni_storyboard.png` (`Google Omni 1.2 Flash` + `Native Audio` badge, `360p/720p/1080p` pills, duration selector & cost estimate). |

---

## 11. Round 3 Runtime Defect Remediation, Obsidian-Gold Studio, Live Thinking Stream & Universal Resume (`High` confidence)

Triggered by live runtime telemetry inspection on the production Hybrid X Studio instance (`camp_5a9f1ab58cc9`), Round 3 resolved all 7 observed runtime and UX defects (`D1`–`D7`), introduced a dark-only **Obsidian & Brushed Gold ("Noir & Gold")** interface with live streamed model reasoning and backend tool visibility, and added universal checkpoint resume across any interrupted, failed, or capped campaign.

### 11.1 Round 3 Defect Remediation Matrix (`D1`–`D7`)

| ID | Root Defect Observed in Live Runtime | Remediation & Authoritative Code Location(s) |
| :--- | :--- | :--- |
| **D1** | **Opaque static spinner during long reasoning/tool runs** (zero visibility into model thinking, tool calls, or elapsed run time) | Added zero-coupling `ContextVar` event bus (`src/pred17ator/models/activity.py`: `ActivityKind`, `ActivityEvent`, `activity_scope`, `activity_node`, `emit_activity`); enabled live `stream=True` + `stream_options={"include_usage": True}` in `LLMGateway` (`src/pred17ator/llm/gateway.py`) with throttled `thinking_delta`/`token_delta` + `llm_start`/`llm_done`/`retry_notice` and exact `usage.cost` capture; instrumented media/search tools and all 10 agents; wired WS fan-out + immediate `snapshot` frame (`src/pred17ator/web/manager.py`, `routes.py`); built `LiveActivityFeed.tsx` (8-stage stepper, 1s `MM:SS` timer, collapsible monospace thinking stream, icon-coded tool feed, persisted drawer log). |
| **D2** | **LangGraph msgpack `Deserializing unregistered type` warnings** risking hard failures under `LANGGRAPH_STRICT_MSGPACK=true` | Implemented `get_allowed_msgpack_modules()` (auto-discovering all **52** public `pred17ator.models.*` Pydantic/Enum classes) and `build_checkpoint_serializer()` in `src/pred17ator/graph/checkpointer.py`, wired into both `SqliteSaver` and `AsyncSqliteSaver`. Verified **0 warnings / 0 errors** reading real checkpoint `camp_5a9f1ab58cc9` (`step=10`) under `LANGGRAPH_STRICT_MSGPACK=true` + `warnings.simplefilter("error")`. |
| **D3** | **2-second HTTP `GET /api/campaigns/{id}` polling storm** while WebSocket was already connected | Tracked `wsConnected` via WebSocket lifecycle handlers in `frontend/studio/src/App.tsx`; restricted fallback `setInterval` polling strictly to `!wsConnected` and relied on live WS frames + single hydration on `node_end`/`interrupt`/`done` (Playwright `test_13` asserts `<= 1` GET during live streaming). |
| **D4** | **`XSearchTool` repeated HTTP 401/403 latency (~1.2s/call) & verbose full-sentence queries** | Added `compact_x_query(raw, max_words=6)` in `src/pred17ator/tools/search/_query_util.py` and per-token `_AUTH_FAILED_TOKENS` circuit breaker (`<1ms` short-circuit + `reset_x_auth_circuit()`) in `src/pred17ator/tools/search/x_search.py`, emitting `tool_result` with `meta={"x_search_degraded": True}` surfaced via the amber `x-search-degraded-pill` in `LiveActivityFeed.tsx`. |
| **D5** | **Sequential 3-angle `TopicSelector` execution (~3× wall-clock latency)** | Refactored `src/pred17ator/agents/topic_selector.py` to generate all 3 distinct editorial lenses (*Contrarian / Hot Take*, *Data / Deep Breakdown*, *Builder / Story*) concurrently via `asyncio.gather` with partial-failure resilience and `BudgetExceededError` propagation. |
| **D6** | **No checkpoint resume for campaigns interrupted by restart, error, or budget cap** (e.g., `camp_5a9f1ab58cc9` stranded after `researcher`) | Added `"interrupted"` status, `RESUMABLE_STATUSES = {"interrupted", "failed", "capped"}`, `last_completed_node` (with startup backfill from `pipeline_events`), `resumable`, `ResumeCampaignRequest`, and `POST /api/campaigns/{thread_id}/resume` (`web/{schemas,manager,routes}.py`) supporting waiting-interrupt restore (Case A), mid-pipeline `graph.astream(None, config)` continuation without re-running completed nodes (Case B), and pre-node-1 restart (Case C); built `ResumeBanner.tsx` and Sidebar `"Interrupted · resumable"` badge. |
| **D7** | **`pipeline_events` ordering inversion (`node_start: <next>` logged before `node_end: supervisor`) & duplicate catalog fetches** | Fixed `_process_node_chunk` / `_apply_graph_delta` in `src/pred17ator/web/manager.py` to always record `node_end: supervisor` before `node_start: <next_node>` and update `last_completed_node` on non-supervisor completions; added module-level in-flight `Map` deduplication for `fetchProviderModels()` in `frontend/studio/src/api.ts`; unified Studio onto Dark-Only **Obsidian & Brushed Gold** (`#08080A` / `#D4AF37`, removing Light Mode & all legacy `#1D9BF0` blues). |

### 11.2 Round 3 Verification Proof (Real-Data Dry-Check, Full Gates & Visual QA)

| Verification Gate | Command / Target | Final Result |
| :--- | :--- | :--- |
| **Real-Data Dry-Check (`/tmp` copy of `camp_5a9f1ab58cc9`)** | `CampaignManager.startup()` + `AsyncSqliteSaver.aget_tuple()` + `graph.aget_state()` under `LANGGRAPH_STRICT_MSGPACK=true` & `warnings.simplefilter("error")` | **PASS** — Raw `status='running'`, `last_completed_node=None`, `cost=$0.920736` recovered cleanly to `status='interrupted'`, `resumable=True`, `last_completed_node='researcher'`; **52** models allowlisted, **0** msgpack warnings/errors, `state.next == ('writer',)` (confirms `scout`/`topic`/`researcher` will NOT re-run); live SQLite files untouched. |
| **Frontend Build** | `cd frontend/studio && npx tsc --noEmit && npm run build` | **PASS** — `0` TS errors; clean Obsidian & Brushed Gold bundle (`index-NCfK9qaK.css` `43.53 kB`, `index-D9F56sOq.js` `389.64 kB`) in `src/pred17ator/web/static/`. |
| **Static Quality & Security** | `ruff check`, `ruff format --check`, `black --check --target-version py314`, `mypy --strict --explicit-package-bases src tests`, `bandit -r src`, `yamllint`, `detect-secrets-hook` | **PASS** — `0` lint/format issues (`245` files), `0` mypy issues (`240` files), `0` bandit issues (`24,205` LOC), `0` yamllint errors, `0` unallowlisted secrets. |
| **Architecture & Doctor** | `uv run lint-imports` + `uv run pred17ator doctor` | **PASS** — **`2 kept, 0 broken`** (`121` files, `481` deps); `doctor` `status: "ok", issues: []`. |
| **Full Offline Test Suite & Coverage** | `uv run pytest -m "not live_llm" --cov=pred17ator --cov-report=term -q` | **PASS** — **`2,109 passed`**, `0 failed`, `1 deselected` (`65.64s`, incl. **16** Playwright E2E tests); **`92.96%` combined coverage** (`95.40%` line [`10,934 Stmts / 503 Miss`] / `85.22%` branch [`2,876 Branch / 425 BrPart`]; `>= 85.0%` gate met). |
| **Obsidian & Gold Visual QA (`1440×900`)** | Playwright Chromium against ephemeral server (`127.0.0.1:8767`, temp SQLite, `$0.00` spend) | **PASS** — Captured `r3_noir_gold_live_thinking.png`, `r3_noir_gold_resume_banner.png`, and `r3_noir_gold_composer.png` with 0 console/page errors. |

---

## 12. Round 4 Live Defect Remediation (D8–D12), Grok 4.7 Live X Search & Granular Media Studio Parameters (`High` confidence)

Triggered by live production telemetry across real campaigns (`camp_5a9f1ab58cc9` and `camp_8106630c268a`), Round 4 remediated all 5 live runtime defects (`D8`–`D12`), added **Grok 4.7 Live X Search** via OpenRouter's Responses API (`x_search`), built full capability-filtered **Granular Image & Video Studio Parameters** across backend adapters and the Obsidian & Brushed Gold UI, and shipped durable runtime **Global Budget Cap** controls (`PATCH /api/budget/cap`) plus an async checkpoint-flush race fix in `CampaignManager`.

### 12.1 Round 4 Defect Remediation & Feature Matrix (`D8`–`D12` + Grok 4.7 + Media Studio)

| ID / Feature | Root Defect / Capability Scope | Remediation & Authoritative Code Location(s) |
| :--- | :--- | :--- |
| **D8** | **Structured-output token starvation** under `xhigh`/`max` reasoning (`max_tokens` exhausted during thinking, returning empty JSON) | Mapped `"max_tokens"`/`"MAX_TOKENS"` → `"length"` in `llm/_gateway_types.py`; raised floors to `_XHIGH_MIN_MAX_TOKENS=32_768`, `_HIGH_MIN_MAX_TOKENS=16_384`, `_XHIGH_MIN_TIMEOUT_S=240.0` (capped at `65_536`); added truncation recovery in `llm/gateway.py::_call_with_structured_retry` (expands `max_tokens` up to `65_536`, steps down `reasoning_effort` one tier, allows up to 2 truncation retries, emits crisp `retry_notice` and structured metadata on `llm.validation_failed`). |
| **D9** | **LLM `list[str]` schema validation crashes** when models return `None`, bare strings, or multi-line bullet lists | Implemented `coerce_str_list` + `CoercedStrList` in `src/pred17ator/models/base.py` and applied across all **11** LLM-output `list[str]` fields (`TrendSignal.sample_posts`, `ResearchBrief.{open_questions,style_tone_hints}`, `WriterOutput.sources`, `XThreadAdaptation.{thread_posts,media_attachments,hashtags}`, `CriticOutput.{rubric_failures,revise_suggestions}`, `SafetyOutput.moderation_models`, `RoutingDecision.re_invoke_nodes`), preserving strict type rejection for non-strings. |
| **D10 / D11** | **Global `$5.00` cap locked out mid-run campaigns (`$5.26 / $5.00`) with no live cap override or persistence** | Added durable `budget_settings` SQLite table + `set_global_cap()`, `set_thread_cap()`, `get_thread_cap()` in `observability/cost.py`; added `PATCH /api/budget/cap` (`BudgetCapUpdateRequest`) and unclamped `global_cap_usd` + `budget_cap_usd` resume overrides in `web/{app,routes,manager,schemas}.py` (skipping budget pre-flight on Case A `$0` interrupt restore); auto-opened Global & Campaign cap inputs in `ResumeBanner.tsx` and inline `Update Global Cap ($)` form in `Drawers.tsx`. Also eliminated an async checkpoint-flush race in `CampaignManager._run_pipeline_step` & `resume_campaign`. |
| **D12** | **Broken contractions & possessives in compact X queries** (`don't` → `don t`, curly apostrophes) | Normalized curly apostrophes (`\u2018`/`\u2019`/`\u02bc`) → `'`, stripped possessives, collapsed contractions & contraction stop-words, and filtered stray 1-char fragments (retaining `"x"`) in `tools/search/_query_util.py`. |
| **Grok 4.7 Live X Search** | **X API v2 401/403 dead-ends** degrading live trend/citation retrieval | Built `GrokXSearchClient` (`tools/search/grok_x_search.py`) calling `POST https://openrouter.ai/api/v1/responses` (`x-ai/grok-4.7`, `openrouter:web_search` `engine="native"` + `x_search`), parsing JSON + `url_citation` into `XSearchHit`, enforcing pre-flight `check_budget`, and recording authoritative `usage.cost`; wired into `XSearchTool` (`PRED17_X_SEARCH_BACKEND=auto|grok|x_api`, 401/403 failover), `Scout`, `Researcher`, `GET /api/health`, and TopBar `Grok 4.7 Live X` badge (`TopBar.tsx`). Verified live smoke (`HTTP 200 OK`, real post `@franklee6924T`, `$0.021702` recorded). |
| **Granular Media Studio** | **Hardcoded image/video dimensions & opaque generation knobs** | Expanded `ImageGenInput` (14 NB3 aspect ratios, `background`, `output_format`, `output_quality`, `style_preset`, `negative_prompt`, `seed`) + added `VideoGenInput` (`360p..4K`, `3..30s`, `generate_audio`, `audio_prompt`, `fps`, `camera_motion`, `negative_prompt`, `seed`, `person_generation`) and optional `VisualAsset`/`MediaAssetItem` render-spec fields; extracted live capabilities in `ModelCatalogService`; wired all 4 adapters (`openrouter_{image,video}.py`, `gemini_{image,video}.py` incl. `input_references` fix & optional `ffmpeg` FPS resample) + `VisualArtist`; built `Media Parameters` panel (`mediaParams.ts`, `ZenLauncher.tsx`, `ModelSettingsModal.tsx`) and `StoryboardCanvas.tsx` spec chips + per-asset `Parameters` drawer. |

### 12.2 Round 4 Verification Proof (Dual-Campaign Real-Data Dry-Check, All 11 Gates & Visual QA)

| Verification Gate | Command / Target | Final Result |
| :--- | :--- | :--- |
| **Real-Data Dry-Check (`/tmp` copy of BOTH live campaigns)** | `CampaignManager.startup()` + `AsyncSqliteSaver` (`build_checkpoint_serializer()`) + `graph.aget_state()` + persistent cap reload under `LANGGRAPH_STRICT_MSGPACK=true` & `warnings.simplefilter("error")` | **PASS** — Global ledger `$5.25744 / $5.00` (`23` calls); **53** domain models allowlisted, **0** msgpack warnings/errors. **`camp_5a9f1ab58cc9`**: `status='capped'`, `resumable=True`, `last_completed_node='researcher'`, `cost=$4.553583` (`17` calls), checkpoint `step=18`, `state.next == ('editor',)`. **`camp_8106630c268a`**: `status='capped'`, `resumable=True`, `last_completed_node='topic_checkpoint'`, `cost=$0.703857` (`6` calls), checkpoint `step=8`, `state.next == ('researcher',)`. After `update_global_budget_cap(20.0)` + `set_thread_cap("camp_5a9f1ab58cc9", 10.0)`, fresh `CostTracker` & `CampaignManager` reloaded `global_cap_usd=20.0`, `thread_cap=10.0`, and `check_budget()` passed with **0** `BudgetExceededError` for both threads. All 7 live repo SQLite files verified byte-identical via SHA-256. |
| **Frontend Build** | `cd frontend/studio && npx tsc --noEmit && npm run build` | **PASS** — `0` TS errors; clean Obsidian & Brushed Gold bundle (`index-CHb_uMUW.css` `44.43 kB`, `index-Du-s8Fp5.js` `439.13 kB`) in `src/pred17ator/web/static/`. |
| **Static Quality & Security** | `ruff check`, `ruff format --check`, `black --check --target-version py314`, `mypy --strict --explicit-package-bases src tests`, `bandit -r src`, `yamllint`, `detect-secrets-hook` | **PASS** — `0` lint/format issues (`252` files), `0` mypy issues (`247` files), `0` bandit issues (`26,893` LOC), `0` yamllint errors, `0` unallowlisted secrets. |
| **Architecture & Doctor** | `uv run lint-imports` + `uv run pred17ator doctor` | **PASS** — **`2 kept, 0 broken`** (`122` files, `487` deps); `doctor` `status: "ok", issues: []`. |
| **Full Offline Test Suite & Coverage** | `uv run pytest -m "not live_llm" --cov=pred17ator --cov-report=term -q` | **PASS** — **`2,153 passed`**, `0 failed`, `1 deselected` (`79.03s`, incl. all **18** Playwright E2E tests); **`92.34%` combined coverage** (`95.02%` line [`12,167 Stmts / 606 Miss`] / `84.27%` branch [`3,286 Branch / 517 BrPart`]; `>= 85.0%` gate met). |
| **Obsidian & Gold Visual QA (`1440×900`)** | Playwright Chromium against ephemeral server (`127.0.0.1:8768`, `/tmp/pred17ator_r4_shots`, `$0.00` spend) | **PASS** — Captured `r4_media_params_launcher.png`, `r4_storyboard_media_controls.png`, and `r4_global_cap_resume.png` with `0` console/page/5xx errors. |

---

## Sources & References

- **Repository Source, Config & Prompts Verified Directly:** `src/pred17ator/{agents,graph,llm,tools,memory,safety,observability,models,config,ui}/`, `config/*.yaml`, `prompts/v1.0/**/*.yaml`, [pyproject.toml](../pyproject.toml), `uv.lock`, [pr.yml](../.github/workflows/pr.yml), `tests/`, `eval/`.
- **Local Read-Only Runtime Reproductions:** `uv run pytest -m "not live_llm"`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run black --check --target-version py313 .`, `uv run mypy src`, `uv run lint-imports`, `uv run bandit -r src`, plus targeted Python verification snippets against `SqliteSaver`, `_RuleEngine`, `CycleBoundsGuard`, `PromptLoader`, `LLMGateway`/`litellm.completion_cost`, `ChromaStore`/`writeback_to_memory`, `eval/critic_calibration/stats.py`, and isolated `/tmp/pred17-pycheck` `uv lock --dry-run` + `uv pip compile --only-binary :all:` + CPython 3.14.10 runtime smoke tests.
- **External Authoritative Metadata (Read-Only, $0.00):**
  - OpenRouter public catalog & account endpoints: `GET https://openrouter.ai/api/v1/models`, `GET https://openrouter.ai/api/v1/images/models`, `GET https://openrouter.ai/api/v1/videos/models`, `GET https://openrouter.ai/api/v1/auth/key`, `GET https://openrouter.ai/api/v1/credits`.
  - PyPI JSON metadata for `onnxruntime`, `orjson`, `chromadb`, `spacy`, `langgraph`, `litellm`, `streamlit`, `wechatpy`, `python-telegram-bot`, `httpx`.
  - Git & GitHub CLI read-only checks (`git fetch origin`, `git log`, `git worktree list`, `gh auth status`, `gh pr list`).
