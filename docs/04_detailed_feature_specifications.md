<!-- Doc version: 2.0 · Last updated: 2026-12-22 · Status: Production-synced (Round 2 · X-Only · Dual Provider · Hybrid X Studio) · Owner: Senior Product Requirements Analyst · Source of truth: docs/product_requirements_document.md v2.0 + docs/02_system_architecture_hld.md v2.0 + docs/03_data_pipeline_and_flow_specification.md v2.0 -->
<!-- v2.0 changelog: Reconciled 100% with pred17ator v0.2.0: 100% X-only scope (single post <=280 chars or 3-7 tweet thread + images/video), Dual-Provider support (OpenRouter + Direct Google Gemini API), dynamic live model pickers (ModelCatalogService), Thinking Level defaulting to "max" across both providers, 3-angle topic_checkpoint, inline X Thread Composer with 250-amber/280-red CharRing & auto-save, targeted AI Polish pills, Hybrid Storyboard (Nano Banana 3 images & Google Omni 1.2 Flash native-audio video), Critic green gate >= 85.0 (allow_self_eval=True default, delta >= 5 pts), Dry-Run default X publish, persistent SQLite $5.00 global budget ledger, and reconciled AT catalogue mapped to tests/acceptance/at_catalogue.yaml. -->

# Detailed Feature Specifications — `pred17ator`

> **Scope.** Document **#4** of the project inventory. Expands every requirement of [product_requirements_document.md](file:///mnt/wd_hdd_18t/rd/github/pred17ator/docs/product_requirements_document.md) (v2.0) into testable feature specifications, cross-cutting business rules (`BR-01`..`BR-20`), Given/When/Then acceptance criteria, edge-case tables, and traceability to `tests/acceptance/at_catalogue.yaml`.
>
> **Fidelity rule.** All schemas, thresholds, and behaviors match `pred17ator v0.2.0` (`src/pred17ator/` + `frontend/studio/`). On conflict: **PRD > HLD > Pipeline Spec > this document**.

---

### 1. Document Map & Reading Order

| § | Section | Question Answered | PRD Anchor |
|---|---------|-------------------|------------|
| 2 | Conventions, Notation & Priority Scheme | "How do I read this spec?" | — |
| 3 | Feature Decomposition Tree | "What features exist and how are they grouped?" | §1, §4 |
| 4 | Cross-Cutting Business Rules (`BR-01`..`BR-20`) | "What invariants hold everywhere?" | All |
| 5 | F-01 X Topic Selection & 3-Angle `topic_checkpoint` (Req 1, US-01) | "How are 3 ranked X angles proposed and chosen?" | Req 1 / US-01 |
| 6 | F-02 X Writing, Single/Thread Modes & Inline Composer (Req 2, US-02) | "How are X posts/threads drafted and edited?" | Req 2 / US-02 |
| 7 | F-03 Visual Storyboard: Nano Banana 3 & Google Omni 1.2 Flash (Req 3, US-03) | "How are images & native-audio videos generated and attached?" | Req 3 / US-03 |
| 8 | F-04 Quality Refinement & Targeted AI Polish (Req 4, US-02) | "How do Editor, Critic, and AI Polish improve drafts?" | Req 4 / US-02 |
| 9 | F-05 Conversational Feedback & Checkpoint Resume (Req 5, US-02) | "How are creator refinements routed?" | Req 5 / US-02 |
| 10 | F-06 Quality Critic (7-Dim Rubric) & X Performance Insights (Req 6, US-05) | "How are drafts scored and post-publish metrics analyzed?" | Req 6 / US-05 |
| 11 | F-07 X Trend & Public Mood Tracking (Req 7) | "How are X trends scanned and sanitized?" | Req 7 |
| 12 | F-08 Human Review Checkpoint & Notifications (US-04) | "How does the HMAC-signed publish gate work?" | US-04 |
| 13 | F-09 Fail-Closed X Content Safety Gate | "What blocks unsafe or policy-violating X content?" | §Content Safety |
| 14 | F-10 X Publishing (Dry-Run Default & Live Tweepy v2) | "How is publishing executed safely and idempotently?" | §Error Handling |
| 15 | F-11 Shared Memory, Style Guide & Feedback History | "How is ChromaDB memory stored, redacted, and backed up?" | §Memory Layer |
| 16 | F-12 Deterministic Supervisor, Routing & Cycle Bounds | "How is the 13-node LangGraph orchestrated?" | §4 |
| 17 | F-13 Dual-Provider Gateway, Dynamic Catalog, Max Thinking & `$5.00` Budget | "How are providers, models, thinking depth, and budget controlled?" | Req 8 / Cost |
| 18 | F-14 Observability, Tracing, Cost Ledger & PII Redaction | "What is logged, streamed, and scrubbed?" | §Observability |
| 19 | F-15 Configuration & Prompt Lockfile Governance | "How do YAMLs and 17 SHA-256-locked prompts evolve?" | §Config Versioning |
| 20 | F-16 Security, 5-Layer Injection Guard & Media Isolation | "How are inputs, tools, and served assets defended?" | §Security |
| 21 | F-17 Resilience, Fallbacks & Crash Replay | "How does the system recover from API or process failures?" | §Error Handling |
| 22 | Edge-Case & Failure-Mode Master Index | "Which edge case is handled where?" | All |
| 23 | Prioritisation (MoSCoW) & Delivery Status | "What shipped in v0.2.0 vs Phase 3?" | §Phases |
| 24 | Acceptance Test Catalogue (`AT-*`) | "Which tests verify each feature?" | `at_catalogue.yaml` |
| 25 | Traceability Matrix (Req ↔ US ↔ Feature ↔ AT ↔ Schema) | "Zero-orphan coverage proof" | All |
| 26 | Resolved & Deferred Decisions | "What is decided vs Phase-3 deferred?" | §Open Questions |
| A–B | Appendices: Glossary & INVEST Self-Audit | — | — |

---

### 2. Conventions, Notation & Priority Scheme

- **Identifiers:** `Req-N` (PRD functional requirements 1–8) · `US-NN` (`US-01`..`US-05`) · `F-NN` (`F-01`..`F-17`) · `BR-NN` (`BR-01`..`BR-20`) · `AT-NNN` (acceptance tests aligned to `tests/acceptance/at_catalogue.yaml`) · `EC-NN` (edge cases).
- **Acceptance criteria:** Atomic, threshold-bound **Given / When / Then (GWT)** triplets mappable directly to `pytest` / Playwright tests.
- **Severity scale:** **S1 Blocker** (unsafe publish, stall, data loss) · **S2 Critical** (end-to-end feature broken) · **S3 Major** (degraded quality, recoverable) · **S4 Minor** (cosmetic / telemetry gap).

---

### 3. Feature Decomposition Tree

```mermaid
graph TD
    Root["pred17ator v0.2.0 (X-Only Studio)"] --> Pipeline["Content Pipeline"]
    Root --> Platform["Platform & Dual-Provider Core"]
    Root --> Govern["Governance, Safety & Resilience"]

    Pipeline --> F01["F-01 X Topic Selection & 3 Angles"]
    Pipeline --> F02["F-02 X Writing & Inline Composer"]
    Pipeline --> F03["F-03 Visual Storyboard (Nano Banana 3 / Omni 1.2)"]
    Pipeline --> F04["F-04 Quality Refinement & AI Polish"]
    Pipeline --> F05["F-05 Conversational Feedback"]
    Pipeline --> F06["F-06 Critic Rubric & X Insights"]
    Pipeline --> F07["F-07 X Trend & Mood Tracking"]
    Pipeline --> F08["F-08 Human Checkpoint (HMAC)"]
    Pipeline --> F10["F-10 X Publishing (Dry-Run / Live)"]

    Platform --> F11["F-11 ChromaDB Memory"]
    Platform --> F12["F-12 Deterministic Supervisor"]
    Platform --> F13["F-13 Dual Provider · Max Thinking · $5 Cap"]
    Platform --> F14["F-14 Observability & Cost Ledger"]
    Platform --> F15["F-15 Config & SHA-256 Prompt Lock"]

    Govern --> F09["F-09 Fail-Closed X Safety Gate"]
    Govern --> F16["F-16 5-Layer Injection Guard & Isolation"]
    Govern --> F17["F-17 Resilience & WAL Replay"]
```

---

### 4. Cross-Cutting Business Rules (`BR-01`..`BR-20`)

| ID | Rule | Enforcement Layer |
|----|------|-------------------|
| BR-01 | **No auto-publish, ever.** Publishing requires explicit HMAC-verified human approval (`human_approved=True`) and `SafetyOutput.recommended_action == "approve"`. Dry-Run is enabled by default. | F-08 + F-10 (`models/publisher.py`) |
| BR-02 | **Single writer for `routing_decision` and `iteration_count`.** Only `supervisor` may mutate these protected fields. | F-12 (`graph/state.py`, `graph/builder.py`) |
| BR-03 | **Strict Pydantic v2 I/O.** Every domain model inherits `StrictModel` (`extra="forbid"`, `frozen=True`, `strict=False`); unknown keys fail validation. | `models/base.py` |
| BR-04 | **Cycle Bounds enforced.** `editor_critic <= 3` (with `Δ >= 5.0` pts), `researcher <= 2`, `human_editor <= 5`, `safety <= 2` (`config/cycle-policy-v1.0.yaml`). | F-04, F-09, F-12 |
| BR-05 | **No hard-coded prompts or routing rules.** All 17 prompts live in `prompts/v1.0/` (SHA-256-locked in `config/prompts.lock.yaml`) and rules in `config/routing-v1.0.yaml`. | F-15 (`llm/prompts.py`) |
| BR-06 | **PII redaction before storage and telemetry export.** | F-11 + F-14 (`memory/pii.py`, `observability/redaction.py`) |
| BR-07 | **Persistent `$5.00` global budget cap** enforced in `cost_ledger.sqlite` (80% warning at `$4.00`; `BudgetExceededError` -> HTTP 402 at `$5.00`). | F-13 (`observability/cost.py`) |
| BR-08 | **Visual quality & style consistency.** Real raster images verified via Pillow magic bytes/dimensions; MP4s verified; CLIP cosine `>= 0.85` when reference images are supplied. | F-03 (`tools/images/`, `tools/videos/`) |
| BR-09 | **Critic calibration** Spearman `ρ >= 0.70` on `eval/golden_dataset.json`; green quality gate `>= 85.0`. | F-06 (`eval/critic_calibration/`) |
| BR-10 | **Safety Agent** precision/recall `>= 0.95` on `eval/safety_redteam.json`; fail-closed on any runtime error. | F-09 (`agents/safety.py`) |
| BR-11 | **Canonical idempotency key** `f"{thread_id}:{stage}:{iteration}"` on every external side-effect tool. | F-03, F-08, F-10 (`models/tools.py`) |
| BR-12 | **Dual-provider routing & Maximum-first thinking.** OpenRouter and Direct Google Gemini API both supported; Thinking Level defaults to `"max"` with automatic per-model clamping, token/timeout floor bumping (`>= 16384` tokens, `>= 180s`), and server-side `<thinking>` stripping. | F-13 + F-17 (`llm/gateway.py`, `llm/catalog.py`) |
| BR-13 | **Human Checkpoint SLA.** Notification dispatch `< 30 s`; escalation tiers `30 / 60 / 120 min` → auto-pause (`next_node="end"`). | F-08 (`graph/escalation_timer.py`) |
| BR-14 | **Runtime tool whitelisting.** Only registered tools in `ToolRegistry` are callable, checked against per-agent allowlists at dispatch time. | F-16 (`tools/registry.py`) |
| BR-15 | **Append-only histories.** `messages` (`add_messages`), `critic_history`, `feedback_history`, and `draft_history` (`operator.add`); remaining 34 `GraphState` channels overwrite. | F-12 (`graph/state.py`) |
| BR-16 | **Replay safety.** Resuming a WAL checkpoint in `checkpoints.sqlite` never duplicates external X publishes or media charges. | F-17 (`tools/idempotency.py`) |
| BR-17 | **Source citations required.** `ResearchBrief` enforces `>= 3` claims, each with `>= 1` `Citation`; `TopicProposal` requires `>= 1` `Citation`. | F-01, F-02, F-06 |
| BR-18 | **Observability & sampling.** Structured JSON logs on 100% of hops; 10% prod Langfuse sampling with 100% capture on errors and safety blocks. | F-14 (`observability/`) |
| BR-19 | **Config governance.** Config/prompt updates require `config/CHANGELOG-config.md` / `prompts/CHANGELOG-prompts.md` entries and lockfile hash refresh. | F-15 (`config/loader.py`) |
| BR-20 | **Self-hosted data residency.** Zero third-party persistence of user drafts or checkpoints; egress limited to `openrouter.ai`, `generativelanguage.googleapis.com`, and `api.x.com`. | F-11 + F-16 |

---

### 5. F-01 — X Topic Selection & 3-Angle `topic_checkpoint` (Req 1, US-01)

**Owner nodes:** `scout` → `topic` → `topic_checkpoint`. **Schemas:** `ScoutOutput`, `TopicProposal`, `TopicSelectionDecision`.

#### 5.1 Description
The creator enters a topic brief in `ZenLauncher` (or CLI). Scout gathers X trend/mood signals and Topic Selector produces **3 ranked X angle proposals** with virality, mood alignment, projected engagement, and source citations. When `pause_for_topic=True` (default), the graph interrupts at `topic_checkpoint` so the creator can pick an angle or type a custom title/angle before research begins.

#### 5.2 Functional Requirements
- **FR-01.1** Accept free-text demand (`1..4000` chars) via `POST /api/campaigns` or `pred17ator run`.
- **FR-01.2** Sanitize input through the 5-layer `InjectionGuard` (`guard` node) before reaching `supervisor`.
- **FR-01.3** Scout queries `XSearchTool` (`x.search`, honoring `HTTPS_PROXY`) and sanitizes retrieved tweet snippets before extracting `TrendSignal[]`.
- **FR-01.4** Topic Selector ranks 3 proposals using `0.5 * virality_score + 0.3 * ((mood_alignment + 1) / 2) + 0.2 * novelty` (`config/thresholds.yaml`).
- **FR-01.5** When `pause_for_topic_selection=True`, `supervisor` routes to `topic_checkpoint` (interrupt `status="awaiting_topic"`); `POST /api/campaigns/{id}/select-topic` accepts either `index ∈ {0, 1, 2}` or `custom_title` + `custom_angle` override.

#### 5.3 Acceptance Criteria (GWT)
- **AC-01.1** Given a valid brief, When `scout` + `topic` execute, Then 3 ranked `TopicProposal` items with `>= 1` `Citation` each are returned within `<= 60 s` (`AT-089`).
- **AC-01.2** Given `pause_for_topic=True`, When `topic` completes, Then the graph pauses at `topic_checkpoint` (`status="awaiting_topic"`) until `select-topic` resumes it.
- **AC-01.3** Given a custom title/angle submitted in `AnglePicker`, When `select-topic` resumes, Then `GraphState.topic_proposal` adopts the custom direction and `topic_confirmed=True`.
- **AC-01.4** Given a prompt-injection demand, Then `InjectionGuard` strips/blocks it before `scout` runs (`AT-085`).

#### 5.4 Edge Cases

| EC | Scenario | Severity | Expected Behavior |
|----|----------|----------|-------------------|
| EC-01a | X Search API firewalled / rate-limited / missing token | S3 | Scout degrades gracefully to LLM trend synthesis; surfaces notice without failing campaign |
| EC-01b | Demand contains PII | S3 | Redacted before persistence; proposals generated cleanly |
| EC-01c | Near-duplicate recent topic in ChromaDB (`cosine >= 0.9`) | S3 | Lower novelty score; de-ranked in top-3 |
| EC-01d | `pause_for_topic=False` (automated run) | S4 | Supervisor skips `topic_checkpoint` and routes #1 angle directly to `researcher` |

---

### 6. F-02 — X Writing, Single/Thread Modes & Inline Composer (Req 2, US-02)

**Owner nodes:** `researcher` → `writer` + Hybrid X Studio `XThreadComposer`. **Schemas:** `ResearchBrief`, `WriterOutput`, `XThreadAdaptation`.

#### 6.1 Functional Requirements
- **FR-02.1** Researcher produces `ResearchBrief` with `>= 3` cited `ResearchClaim` objects verified via `CitationLedger` (BR-17).
- **FR-02.2** Writer supports two explicit X formats selectable in `ZenLauncher` (`post_mode`):
  - **`single`:** One punchy X post (`1..280` chars).
  - **`thread` (default):** Connected 3–7 tweet thread (`1..25` max schema limit), each tweet strictly `1..280` chars.
- **FR-02.3** `XThreadAdaptation` validates every post is non-empty and `<= 280` chars, plus `hashtags[]` and `media_attachments[]`.
- **FR-02.4** Hybrid X Studio `XThreadComposer` provides real-time inline tweet editing with:
  - Per-tweet circular **`CharRing`** (X-blue `< 250`, amber `250..280`, rose `> 280` blocking publish).
  - Debounced auto-save (`650 ms`) via `PATCH /api/campaigns/{id}/thread` (`saved | saving | dirty` indicator).
  - Add tweet, delete tweet (when `> 1`), reorder up/down, and media attachment badges.
- **FR-02.5** URL query synchronization (`?campaign=<thread_id>`) preserves active campaign and saved inline edits across browser reloads.

#### 6.2 Acceptance Criteria
- **AC-02.1** Given `ResearchBrief`, `WriterOutput` validates `XThreadAdaptation` with every tweet `<= 280` chars (`AT-090`).
- **AC-02.2** Given an inline edit in `XThreadComposer`, When auto-save flushes (`PATCH /thread`) and the browser reloads `?campaign=<id>`, Then the edited tweet text persists intact (`AT-111`).
- **AC-02.3** Given any tweet `> 280` chars, Then `CharRing` turns rose and the Publish action is disabled until shortened.

---

### 7. F-03 — Visual Storyboard: Nano Banana 3 & Google Omni 1.2 Flash (Req 3, US-03)

**Owner node:** `visual` (`VisualArtist`) + Hybrid X Studio `StoryboardCanvas`. **Schemas:** `VisualOutput`, `VisualAsset`, `RegenerateMediaRequest`.

#### 7.1 Functional Requirements
- **FR-03.1** **Nano Banana 3 Images (`google/gemini-nano-banana-3` / `gemini-nano-banana-3`):** Generates 1–4 raster PNG/WebP stills (`1K–8K`, aspect ratios `16:9`, `1:1`, `9:16`, `4:5`, `3:4`, `4:3`, `21:9`) via `OpenRouterImageAdapter` (`openrouter.image`) or `GeminiImageAdapter` (`gemini.image` `:generateContent`, omitting unsupported sampling parameters). Every saved image is magic-byte and dimension verified with Pillow.
- **FR-03.2** **Google Omni 1.2 Flash Native-Audio Video (`google/gemini-omni-1.2-flash` / `gemini-omni-1.2-flash`, `canonical_slug: google/gemini-omni-1.2-flash-20261105`):** Opt-in short video supporting:
  - `duration_s`: `3..15s` (default `4s`).
  - `resolution`: `360p | 720p | 1080p | 4K` (default `720p`).
  - `aspect_ratio`: `16:9 | 9:16` (default `16:9`).
  - **Native synchronized audio always enabled** (`generate_audio` omitted).
  - Live cost preview in UI based on verified rates (`$0.023172/s` 360p, `$0.069504/s` 720p [~$0.28/4s], `$0.104256/s` 1080p, `$0.208512/s` 4K).
  - Executed via `OpenRouterVideoAdapter` (`POST /api/v1/videos` -> poll) or `GeminiVideoAdapter` (Interactions API `POST /v1beta/interactions` -> poll -> download URI).
- **FR-03.3** **Offline Fallbacks:** `LLMImageAdapter` (`llm.image_gen`, SVG) and `FFmpegVideoAdapter` (`ffmpeg.video`, local MP4) remain available for offline/test execution.
- **FR-03.4** **Hybrid Storyboard Controls:** Creator can inspect assets, edit prompts, select style preset (`Editorial`, `Minimal 3D`, `Data Graphic`, `Cinematic`), change aspect ratio / video resolution / video duration, attach an asset to any tweet index (`attached_tweet_index`), and regenerate a single asset via `POST /api/campaigns/{id}/media/regenerate` without re-running the text pipeline.
- **FR-03.5** **CLIP Style Gate & Idempotency:** When `visual_references` exist, `clip.similarity` checks `>= 0.85` cosine; every generation call enforces deterministic idempotency keys and pre-flight `$5.00` budget checks.

#### 7.2 Acceptance Criteria
- **AC-03.1** Given `provider="openrouter"` or `"gemini"`, Visual Artist routes to `openrouter.image`/`openrouter.video` or `gemini.image`/`gemini.video` respectively (`AT-026`, `AT-027`).
- **AC-03.2** Generated PNG/WebP/MP4 assets stream cleanly via `GET /api/media/{kind}/{filename}` with HTTP `Range` support (`206 Partial Content`) and path-traversal protection (`AT-112`).
- **AC-03.3** Regenerating a single media card updates `CampaignDetail.media` and `cost_ledger.sqlite` without altering `x_thread.posts`.

---

### 8. F-04 — Quality Refinement & Targeted AI Polish (Req 4, US-02)

**Owner nodes:** `editor` ↔ `critic` + `POST /api/campaigns/{id}/polish`. **Schemas:** `WriterOutput`, `CriticOutput`, `PolishRequest`.

#### 8.1 Functional Requirements
- **FR-04.1** Automated loop: Critic scores draft (`0..100` across 7 frozen dimensions); if `overall_score < 85.0` AND `Δscore >= 5.0` points AND `iteration_count["editor_critic"] < 3`, Supervisor routes to `editor`.
- **FR-04.2** On exhaustion or diminishing returns (`Δ < 5.0` pts), Supervisor advances with `last_best_draft` (preventing score oscillation regressions, EC-04d).
- **FR-04.3** If Critic flags `re_invoke_researcher=True`, Supervisor re-invokes `researcher` (`<= 2` passes) and then `editor` to incorporate fixed citations.
- **FR-04.4** **Interactive AI Polish (`CompanionRail`):** Creator selects quick preset pills (`Sharpen hook`, `Make punchier`, `Lead with data`, `Trim fluff`) or enters a custom instruction targeting either the whole thread or a specific `tweet_index`. `POST /polish` rewrites only the targeted scope, preserves `draft_history` for `v1 ↔ v2` word diffing in the Pipeline Inspector drawer, and enforces `<= 280` chars.

#### 8.2 Acceptance Criteria
- **AC-04.1** Rubric weights sum to `1.0` and match `config/critic-rubric-v1.0.yaml` exactly (`AT-039`).
- **AC-04.2** After 3 Editor↔Critic passes or `Δ < 5.0` pts, loop exits cleanly without livelock (`AT-094`).
- **AC-04.3** Targeted AI Polish with `tweet_index=0` updates Tweet 1 while keeping other tweets byte-identical and recording a new `DraftHistoryItem` (`source="polish"`).

---

### 9. F-05 — Conversational Feedback & Checkpoint Resume (Req 5, US-02)

- **FR-05.1** User feedback at `human_checkpoint` (`decision="revise"`, `feedback="..."`) appends a PII-redacted `UserFeedback` record to `feedback_history` and routes to `editor` (`human_editor <= 5` cycles).
- **FR-05.2** Explicit rejection (`decision="reject"`) terminates the campaign cleanly (`next_node="end"`) with zero publishing side effects.
- **FR-05.3** Every checkpoint decision supports inline `edited_posts` synced immediately prior to resume.

---

### 10. F-06 — Quality Critic & Performance Insights (Req 6, US-05)

**Owner nodes:** `critic` (Shipped) + `analyst` (Phase 3 wired). **Schemas:** `CriticOutput`, `AnalyticsReport`.

#### 10.1 Functional Requirements
- **FR-06.1** Critic scores every draft on the 7 frozen dimensions (`engagement_potential` 25%, `clarity_readability` 20%, `emotional_resonance` 20%, `trend_mood_alignment` 15%, `factual_accuracy` 10%, `platform_optimization` 5%, `visual_synergy` 5%) with green band `>= 85.0`, amber `70.0–84.9`, red `< 70.0`.
- **FR-06.2** **Unified Model & Optional Cross-Family Critic:** Unified `google/gemini-4-neon` / `gemini-4-neon` runs with **`allow_self_eval=True`** by default so single-model Dual-Provider setups work out of the box; operators may optionally configure a distinct cross-family Critic model in `config/models.yaml` or set `allow_self_eval=False`.
- **FR-06.3** Offline calibration gate (`eval/critic_calibration/`) enforces Spearman `ρ >= 0.70` vs human golden scores (`AT-070`).
- **FR-06.4** Post-publish `PerformanceAnalyst` (when `phase3_enabled=True`) pulls genuine X engagement metrics, computes `delta_vs_baseline`, and writes PII-redacted learnings to ChromaDB (never fabricates metrics).

---

### 11. F-07 — X Trend & Public Mood Tracking (Req 7)

- **FR-07.1** Legal X API v2 authenticated search (`XSearchTool`, honoring `HTTPS_PROXY`), storing only aggregated `TrendSignal` summaries (no raw user post archival).
- **FR-07.2** Every retrieved text snippet passes through `InjectionGuard` before downstream consumption.
- **FR-07.3** On-demand listening is live; optional background scheduler (`tools/scheduler.py`) supports periodic scans.

---

### 12. F-08 — Human Review Checkpoint & Notifications (US-04)

- **FR-08.1** `human_checkpoint` interrupts execution via LangGraph `interrupt()` and pushes live `ws:interrupt` events to Hybrid X Studio plus optional Telegram, Discord, Slack webhooks, and SMTP email fallback (`P-27.human_checkpoint.notification`, `< 30 s` SLA).
- **FR-08.2** Callback URLs (`GET /api/campaigns/{id}/approve|reject?key=...&token=...`) and Studio review submissions verify constant-time **HMAC-SHA256** tokens (`verify_hmac_token()` in `tools/notifications.py`). Missing or tampered tokens return HTTP `403 Forbidden`.
- **FR-08.3** Timeout escalation (`30 / 60 / 120 min`) re-notifies on tiers 1–2 and auto-pauses (`next_node="end"`) on tier 3 — **zero auto-publish** (`AT-092`, `AT-104`).
- **FR-08.4** Stale-draft hash protection (`last_notified_draft_hash`) prevents approving an outdated revision.

---

### 13. F-09 — Fail-Closed X Content Safety Gate

**Owner node:** `safety` (`SafetyAgent`). **Schema:** `SafetyOutput`.

- **FR-09.1** Screens text and visual prompts/assets across 7 categories: `toxicity`, `bias`, `policy_risk`, `misinformation`, `x_policy`, `pii_leak`, `prompt_injection` (`P-21.safety.safety_eval`, `temperature=0.0`).
- **FR-09.2** Any HIGH-severity flag or `risk_score >= 0.7` forces `recommended_action="block"`; `passed=True` requires `recommended_action="approve"`.
- **FR-09.3** `revise` routes to `editor` (`<= 2` attempts); 3rd failure forces `block` → `human`.
- **FR-09.4** **Fail-closed:** Any safety model timeout, network error, or validation failure blocks publishing (`AT-107`).
- **FR-09.5** `PublishRequest._safety_gate` enforces defense-in-depth by rejecting construction if `safety.recommended_action != "approve"`.

---

### 14. F-10 — X Publishing (Dry-Run Default & Live Tweepy v2)

**Owner node:** `publisher` (`XPublisher`). **Schemas:** `PublishRequest`, `PublishReceipt`, `PublisherOutput`.

- **FR-10.1** **Dry-Run On By Default:** `PublishCampaignRequest.dry_run = True` validates tweet count, `<= 280` char limit, attached media files, and Safety/Human gates locally without contacting `api.x.com`, returning `PublishReceipt(status="dry_run_ok")`.
- **FR-10.2** **Deliberate Live Publish:** Toggling Dry-Run off opens `PublishModal` (Cancel button auto-focused by default, Escape closes) displaying Tweet 1 preview and thread/media counts before invoking `POST /api/campaigns/{id}/publish` with `dry_run=False`.
- **FR-10.3** Live mode uploads attached Nano Banana 3 images / Omni 1.2 Flash MP4s and posts a chained X thread via Tweepy v2 (honoring `HTTPS_PROXY`), returning `tweet_urls[]` and `external_id`.
- **FR-10.4** Idempotency ledger (`tools/idempotency.py`) prevents duplicate posts on replay; live failures retry once and write full error diagnostics to `drafts/`.

---

### 15. F-11 — Shared Memory, Style Guide & Feedback History

- **FR-11.1** Local ChromaDB (`./chroma_data`) with `all-MiniLM-L6-v2` (384-dim) and offline deterministic embedder fallback.
- **FR-11.2** `RecursiveCharacterTextSplitter` (`<= 512` tokens/chunk); 90-day archival for `draft_text`, indefinite retention for `visual_references`, `performance_metrics`, `user_feedback_history`, and `style_keywords`.
- **FR-11.3** PII redaction before every write (`PIIScrubber` + optional `P-28`).
- **FR-11.4** Snapshot backup/restore (`memory/backup.py`) and JSON export validated against `schemas/memory_export.schema.json`.

---

### 16. F-12 — Deterministic Supervisor, Routing & Cycle Bounds

- **FR-12.1** Loads `config/routing-v1.0.yaml` (21 priority-ordered rules) and `config/cycle-policy-v1.0.yaml` at startup with fail-fast schema validation.
- **FR-12.2** Sole writer of `routing_decision` and `iteration_count` (BR-02).
- **FR-12.3** Supports all 13 `NextNode` targets including `topic_checkpoint`.
- **FR-12.4** Caps repeated consecutive failures of any automated agent node at 2 to prevent livelocks.

---

### 17. F-13 — Dual-Provider Gateway, Dynamic Catalog, Max Thinking & `$5.00` Budget

**Owner modules:** `llm/gateway.py`, `llm/catalog.py`, `observability/cost.py`, `web/routes.py`, Studio `ModelSettingsModal`.

#### 17.1 Functional Requirements
- **FR-13.1 Dual Provider Support:** First-class runtime toggle between **OpenRouter** (`PRED17_OPENROUTER_API_KEY`, default when both keys are present) and **Direct Google Gemini API** (`PRED17_GEMINI_API_KEY` / `GEMINI_API_KEY` / `GOOGLE_API_KEY`). Exposed in `GET /api/health` (`providers.openrouter.configured`, `providers.gemini.configured`), `CreateCampaignRequest`, `PolishRequest`, `RegenerateMediaRequest`, and `pred17ator run --provider`.
- **FR-13.2 Dynamic Live Model Catalog:** `ModelCatalogService` fetches live reasoning, image, and video catalogs (`GET /api/providers/models?provider=openrouter|gemini&refresh=false`) with 5-minute TTL caching, live/cached metadata badges, manual Refresh button, and rich curated offline fallback.
- **FR-13.3 Maximum Thinking Level Default (`"max"`):** Supports `"minimal" | "low" | "medium" | "high" | "xhigh" | "max"`, defaulting to **`"max"` ("Maximum")** across both providers. `resolve_effective_thinking_level()` resolves `"max"` to `"xhigh"` on `gemini-4-neon`/`gemini-4-hydrogen`, `"high"` on `gemini-4-carbon`/`gemini-4-argon`/`gemini-3*`, and `"max"` via `extra_body.reasoning.effort` on OpenRouter models declaring `"max"`. Automatically bumps `max_tokens >= 16384` and `timeout_s >= 180.0`, and strips `<thinking>...</thinking>` tags server-side.
- **FR-13.4 Persistent Global `$5.00` SQLite Budget Ledger:** `CostTracker` (`cost_ledger.sqlite`) enforces a hard `$5.00` global ceiling across all campaigns and modalities (`text`, `image`, `video`), warns at `80%` (`$4.00`), blocks overspend pre-flight (`BudgetExceededError` -> HTTP `402`), and exposes itemized call logs via `GET /api/budget`, `pred17ator budget`, and the Studio Budget Ledger drawer.

#### 17.2 Acceptance Criteria
- **AC-13.1** Pre-flight check rejects any LLM, image, or video call that would breach `$5.00` global spend (`AT-101`).
- **AC-13.2** `GET /api/providers/models?provider=openrouter` and `?provider=gemini` return valid `ProviderModelsResponse` with `defaults.thinking_level == "max"` and `defaults.video` set to `google/gemini-omni-1.2-flash` / `gemini-omni-1.2-flash` (`AT-112`).
- **AC-13.3** `resolve_effective_thinking_level("google/gemini-4-neon", "max", provider="openrouter") == "xhigh"` and `resolve_effective_thinking_level("gemini-4-carbon", "max", provider="gemini") == "high"`.

---

### 18. F-14 — Observability, Tracing, Cost Ledger & PII Redaction

- **FR-14.1** `structlog` JSON logs bound with `thread_id`, `node`, `model_id`, `cost_usd_delta`, `idempotency_key`, and PII-redacted via `observability/redaction.py`.
- **FR-14.2** Optional `LangfuseExporter` (10% prod sampling, 100% errors & safety blocks).
- **FR-14.3** Real-time WebSocket `PipelineEventItem` stream (`WS /api/campaigns/{id}/stream`) feeding the Studio Pipeline Inspector drawer (`Steps` timeline + `v1 ↔ v2` word diff).

---

### 19. F-15 — Configuration & Prompt Lockfile Governance

- **FR-15.1** All 11 YAML configs under `config/` validated by strict Pydantic models (`config/loader.py`); unknown keys fail fast at boot.
- **FR-15.2** All 17 prompts under `prompts/v1.0/` pinned by version and SHA-256 hash in `config/prompts.lock.yaml`; tampered or unpinned files raise `PromptNotPinnedError`.
- **FR-15.3** `pred17ator doctor` verifies Python 3.14+, config schemas, `CHANGELOG-config.md`, prompt lockfile integrity, and provider credential readiness.

---

### 20. F-16 — Security, 5-Layer Injection Guard & Media Isolation

- **FR-16.1** 5-layer `InjectionGuard` blocks Unicode-Tag smuggling, Base64 jailbreaks, and instruction overrides (`AT-085`).
- **FR-16.2** Runtime BR-14 `ToolRegistry` allowlist rejects unauthorized tool calls (`ToolNotAllowedError`).
- **FR-16.3** `/api/media/{kind}/{filename}` and static SPA serving reject `..`, null bytes, dotfiles, and symlinks escaping `drafts/{images,videos}/`, set `X-Content-Type-Options: nosniff`, and attach `Content-Security-Policy: sandbox` to `image/svg+xml`.
- **FR-16.4** `bandit`, `pip-audit`, `detect-secrets`, and `ruff S` run in CI and pre-commit.

---

### 21. F-17 — Resilience, Fallbacks & Crash Replay

- **FR-17.1** Corrective JSON validation retry (×3) + exponential backoff (`config/resilience-v1.0.yaml`) + circuit breaker (5 failures / 60s recovery).
- **FR-17.2** Graceful offline fallbacks: curated `ModelCatalogService` catalogs, `LLMImageAdapter` SVG, `FFmpegVideoAdapter` MP4, read-only in-memory Chroma fallback, and Dry-Run X publishing.
- **FR-17.3** Crash mid-campaign resumes from last `AsyncSqliteSaver` WAL checkpoint without duplicate external side effects (`pred17ator-replay`).

---

### 22. Edge-Case & Failure-Mode Master Index

| EC | Severity | Feature | Detection | Recovery |
|----|----------|---------|-----------|----------|
| EC-09a Safety model unavailable | S1 | F-09 | `SafetyAgent` exception handler | Fail-closed (`block`); halt publish |
| EC-12c Supervisor crash mid-run | S1 | F-12, F-17 | `AsyncSqliteSaver` WAL | Resume from last stable checkpoint |
| EC-12d Malformed routing/config YAML | S1 | F-12, F-15 | Startup `ConfigLoader` | Fail-fast before serving traffic |
| EC-16a Media path traversal attempt | S1 | F-16 | `_resolve_safe_media_path` | Reject HTTP `400 Bad Request` |
| EC-13a Global `$5.00` budget breached | S2 | F-13 | `CostTracker` pre-flight | Raise `BudgetExceededError` (HTTP `402`); status `capped` |
| EC-04a Invalid LLM JSON / schema mismatch | S2 | F-04, F-17 | `validate_structured_output()` | Corrective retry ×3 with schema keys → escalate `human` |
| EC-08a Stale draft or tampered HMAC token | S2 | F-08 | `verify_hmac_token()` / hash check | Reject HTTP `403` / ask creator to refresh |
| EC-10a Live X API error / network block | S2 | F-10 | `XPublisher` | Retry ×1 → save error bundle to `drafts/`; use `HTTPS_PROXY` |
| EC-13b Unsupported thinking effort on model | S2 | F-13 | `resolve_effective_thinking_level()` | Clamp to highest supported effort (`xhigh`/`high`) |
| EC-01a X Search API unavailable | S3 | F-01, F-07 | `XSearchTool` | Degrade cleanly to LLM trend synthesis |
| EC-02a Tweet exceeds 280 chars | S3 | F-02 | `XThreadAdaptation` / `CharRing` | Rose indicator; disable publish until `<= 280` |
| EC-03a Image/Video provider 5xx | S3 | F-03 | Media adapter | Offline SVG / FFmpeg fallback or HTTP `502` retryable toast |
| EC-04d Critic score oscillates | S3 | F-04, F-12 | `derive_last_best_draft()` | Retain highest-scoring draft in `last_best_draft` |
| EC-13c Live catalog endpoint offline | S4 | F-13 | `ModelCatalogService` | Serve curated offline OpenRouter/Gemini catalog (`live=false`) |

---

### 23. Prioritisation (MoSCoW) & Delivery Status

| Feature | Priority | v0.2.0 Status | Notes |
|---------|----------|---------------|-------|
| F-01 X Topic Selection & `topic_checkpoint` | **M** | **Shipped** | 3-angle picker + custom override |
| F-02 X Writing (`single`/`thread`) & Inline Composer | **M** | **Shipped** | 280-char `CharRing`, 650ms auto-save, `?campaign=<id>` |
| F-03 Visual Storyboard (Nano Banana 3 & Omni 1.2 Flash) | **M** | **Shipped** | Dual-provider OpenRouter + Direct Gemini + fallbacks |
| F-04 Quality Refinement & Targeted AI Polish | **M** | **Shipped** | `>= 85.0` gate, `Δ >= 5` pts, `v1 ↔ v2` diff |
| F-05 Conversational Feedback | **M** | **Shipped** | `human_editor <= 5` |
| F-06 Critic (7-Dim) & X Insights | **M** / **S** | **Critic Shipped · Analyst Phase 3** | `PerformanceAnalyst` wired via `phase3_enabled` |
| F-07 X Trend & Mood Tracking | **M** | **Shipped** | `XSearchTool` + `HTTPS_PROXY` |
| F-08 Human Review Checkpoint (HMAC) | **M** | **Shipped** | Zero auto-publish + 30/60/120m escalation |
| F-09 Fail-Closed X Content Safety | **M** | **Shipped** | 7 categories incl. `x_policy` |
| F-10 X Publishing (Dry-Run & Live) | **M** | **Shipped** | Dry-Run default + `PublishModal` |
| F-11 ChromaDB Memory & Backup | **M** | **Shipped** | 384d embeddings + `memory_export.schema.json` |
| F-12 Deterministic Supervisor | **M** | **Shipped** | 21 rules, 13 `NextNode`s, BR-02 |
| F-13 Dual Provider, Catalog, `"max"` Thinking & `$5.00` Cap | **M** | **Shipped** | OpenRouter + Direct Gemini + `cost_ledger.sqlite` |
| F-14 Observability & Cost Ledger | **M** | **Shipped** | `structlog`, Langfuse, WS events, `/api/budget` |
| F-15 Config & SHA-256 Prompt Lockfile | **M** | **Shipped** | 11 configs + 17 locked YAML prompts |
| F-16 5-Layer Injection Guard & Media Isolation | **M** | **Shipped** | Unicode/base64/regex + SVG CSP sandbox |
| F-17 Resilience & WAL Replay | **M** | **Shipped** | `AsyncSqliteSaver` + `pred17ator-replay` |

---

### 24. Acceptance Test Catalogue (`tests/acceptance/at_catalogue.yaml`)

Aligned 1:1 with the machine-verified acceptance catalogue checked by `tests/unit/test_release_readiness.py`:

| AT ID | Layer | Description | Verifies | Test Path |
|-------|-------|-------------|----------|-----------|
| `AT-026` | UT | Visual Artist dual-provider routing (Nano Banana 3 & Omni 1.2 Flash) | F-03, US-03 | `tests/unit/agents/test_visual_artist.py` |
| `AT-027` | UT | OpenRouter & Direct Gemini media adapters + Pillow verification | F-03, BR-08 | `tests/unit/tools/test_openrouter_media.py` |
| `AT-039` | IT | Editor ↔ Critic bounded quality refinement cycle | F-04, F-06 | `tests/integration/test_editor_critic_loop.py` |
| `AT-070` | EVAL | Critic calibration Spearman `ρ >= 0.70` gate | F-06, BR-09 | `tests/eval/test_critic_calibration.py` |
| `AT-085` | SEC | 5-layer Injection Guard & Unicode-Tag stripping | F-16, AC-01.4 | `tests/unit/safety/test_injection_guard.py` |
| `AT-089` | E2E | US-01 X Topic Selection (3 ranked angles with citations) | F-01, US-01 | `tests/e2e/test_us01.py` |
| `AT-090` | E2E | US-02 X Thread Drafting + partial regeneration | F-02, US-02 | `tests/e2e/test_us02.py` |
| `AT-092` | E2E | US-04 Human Checkpoint (HMAC interrupt + resume) | F-08, US-04 | `tests/e2e/test_us04.py` |
| `AT-094` | UT | Cycle Bounds (`editor_critic <= 3`, `Δ >= 5` pts → `human`) | F-12, BR-04 | `tests/unit/graph/test_cycle_bounds.py` |
| `AT-101` | IT/PERF | Persistent SQLite `$5.00` global budget cap (`BudgetExceededError`) | F-13, BR-07 | `tests/integration/test_cost_cap_flow.py` |
| `AT-104` | IT | Human Checkpoint timeout escalation (auto-pause, zero auto-publish) | F-08, BR-01 | `tests/integration/test_human_timeout.py` |
| `AT-107` | UT | Fail-closed X Content Safety Agent (`x_policy` + PII + injection) | F-09, BR-10 | `tests/unit/agents/test_safety.py` |
| `AT-111` | UI | Hybrid X Studio FastAPI + React 19 E2E workflow (Playwright) | F-02, F-03, F-08, F-13 | `tests/ui/test_studio_e2e.py` |
| `AT-112` | UT | Hybrid X Studio REST/WebSocket API & Dual-Provider Model Catalog | F-13, F-14, F-16 | `tests/unit/web/test_web_api.py` |

---

### 25. Traceability Matrix (Req ↔ US ↔ Feature ↔ Schema ↔ AT)

| PRD Req | User Story | Feature(s) | Primary Schema(s) | Acceptance Test(s) |
|---------|-----------|------------|-------------------|--------------------|
| Req 1 — Topic Selection | US-01 | F-01 | `TopicProposal`, `TopicSelectionDecision`, `ScoutOutput` | `AT-089` |
| Req 2 — X Writing | US-02 | F-02, F-04, F-05 | `WriterOutput`, `XThreadAdaptation`, `ResearchBrief` | `AT-090`, `AT-039`, `AT-111` |
| Req 3 — Visuals | US-03 | F-03 | `VisualOutput`, `VisualAsset`, `ImageGenInput` | `AT-026`, `AT-027`, `AT-111` |
| Req 4 — Refine Quality | US-02 | F-04, F-06 | `CriticOutput`, `RubricScore`, `PolishRequest` | `AT-039`, `AT-070`, `AT-094` |
| Req 5 — Demands & Feedback | US-02, US-04 | F-05, F-08, F-12 | `UserFeedback`, `HumanCheckpointDecision`, `RoutingDecision` | `AT-092`, `AT-104`, `AT-094` |
| Req 6 — Feedback & Insights | US-05 | F-06 | `CriticOutput`, `AnalyticsReport` | `AT-070` |
| Req 7 — X Trend & Mood | — | F-07 | `TrendSignal`, `XSearchInput`, `XSearchOutput` | `AT-089` |
| Req 8 — Dual Provider & Max Thinking | — | F-13 | `ProviderModelCatalog`, `CatalogModelItem`, `LLMRequest` | `AT-101`, `AT-112` |
| Cross-Cutting Safety & Ops | — | F-09..F-17 | `SafetyOutput`, `PublishReceipt`, `GraphState`, `ErrorEnvelope` | `AT-085`, `AT-107`, `AT-101`, `AT-112` |

**Coverage check:** 8/8 PRD requirements + 5/5 user stories mapped → **0 orphans**.

---

### 26. Resolved & Deferred Decisions

| Item | Status | Notes |
|------|--------|-------|
| Video model choice | **Resolved** | `google/gemini-omni-1.2-flash` (OpenRouter + Direct Gemini Interactions API), replacing older video adapters |
| Platform scope | **Resolved** | 100% X-only (`Platform = Literal["x"]`) |
| Studio frontend | **Resolved** | Hybrid X Studio (FastAPI `:8000` + React 19 / TS / Vite / Tailwind CSS v4) |
| Enterprise hardening (`AT-120..AT-125`) | **Deferred (Phase 3)** | OIDC/TOTP auth, Prometheus `/metrics`, GDPR `/dsr/*` endpoints, multi-node PostgreSQL rollout |

---

### Appendix A — Glossary (Delta)

| Term | Meaning |
|------|---------|
| **GWT** | Given/When/Then atomic acceptance criterion. |
| **Hybrid X Studio** | The dual-mode (Composer + Storyboard) React 19 + FastAPI `:8000` creator application. |
| **`CharRing`** | Circular SVG 280-character progress ring (blue `< 250`, amber `250..280`, rose `> 280`). |
| **Thinking Level** | Reasoning effort (`"minimal".."max"`, default `"max"`) mapped dynamically per provider/model. |

### Appendix B — INVEST Compliance Self-Audit

All 17 features (`F-01`..`F-17`) satisfy **Independent**, **Negotiable**, **Valuable**, **Estimable**, **Small**, and **Testable** criteria, with live automated test coverage verified in `tests/acceptance/at_catalogue.yaml` (`AT-026`..`AT-112`) and CI branch+line coverage `>= 85%`.

<!-- End of Document — pred17ator Detailed Feature Specifications v2.0 -->
