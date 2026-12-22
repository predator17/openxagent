<!-- Doc version: 2.0 · Last updated: 2026-12-22 · Status: Living (X-only, Dual-Provider, Python 3.14.11) · Owner: Principal Prompt Engineer · Source of truth: PRD v2.0 + HLD v2.0 + Pipeline Spec v2.0 + Feature Spec v2.0 + UI Spec v2.0 + Standards v2.0 + Contract Spec v2.0 -->
<!-- v2.0 changelog: Reconciled with actual 17 SHA-256-locked YAML prompts under prompts/v1.0/ and config/prompts.lock.yaml; fixed Jinja2 autoescape=False documentation; fixed P-27 role (Human Checkpoint Notification, not Analyst); removed retired multi-platform prompts and unimplemented macro/example/external-harness references; migrated to Dual-Provider architecture (OpenRouter + Direct Google Gemini API), unified Gemini 4 Neon with default Maximum Thinking Level ("max"), Nano Banana 3 images, Google Gemini Omni 1.2 Flash video, and $5.00 global SQLite budget cap. -->
# Prompt Library Catalog — pred17ator

> **Scope.** Document **#8** of the project inventory. The single, authoritative catalog of every prompt used by **pred17ator v0.2.0** (100% X-only multi-agent content studio). Defines the **storage layout** (`prompts/v1.0/`), **canonical YAML + Jinja2 schema** (`PromptFile`), **fail-closed SHA-256 lockfile** (`config/prompts.lock.yaml`), **versioning & changelog rules** (`prompts/CHANGELOG-prompts.md`), **7-stage variable sanitization & prompt-injection guardrails**, **Pydantic structured-output bindings** (Doc #7), **Dual-Provider routing with default Maximum Thinking Level**, and **evaluation/verification tests**.
>
> **Fidelity rule.** Every prompt traces to a PRD section, an Agent (Doc #2), a Pipeline Stage (Doc #3), a Feature (`F-NN`, Doc #4), or a Business Rule (`BR-NN`). On conflict: **PRD > HLD > Pipeline Spec > Feature Spec > Contract Spec > this document**.
>
> **Hard rules.**
> 1. **No hard-coded prompt strings in production agent code** — every prompt is loaded from `prompts/v1.0/` via `PromptLoader` (`src/pred17ator/llm/prompts.py`).
> 2. **Fail-closed lockfile & SHA-256 integrity** — every loaded prompt MUST be pinned in `config/prompts.lock.yaml` with a matching version and SHA-256 digest (`PromptNotPinnedError` otherwise).
> 3. **Structured-output binding** — every `mode: json` prompt bound to a domain schema validates against its Pydantic `StrictModel` (Doc #7).
> 4. **Server-side reasoning stripping** — `<thinking>...</thinking>` blocks emitted by reasoning models are stripped server-side in `LLMGateway` before downstream parsing or state persistence.
>
> **Audience.** Prompt engineers, agent implementers, QA engineers, security reviewers, and coding agents maintaining `prompts/v1.0/`.
>
> **Tooling baseline.** Python `3.14.11` (`requires-python = ">=3.14"`) · `uv >= 0.14.0` · Jinja2 `3.1+` (`SandboxedEnvironment(autoescape=False, undefined=StrictUndefined)`) · PyYAML `6.0+` · Pydantic `v2.10+` · LangGraph `>=1.1,<2.0` · `LiteLLM` (`LLMGateway`) · Dual Providers: OpenRouter (`openrouter.ai`) & Direct Google Gemini API (`generativelanguage.googleapis.com`) · pytest regression & red-team suites · optional Langfuse self-hosted tracing (`[obs]`).

---

### 1. Document Map & Reading Order

| § | Section | Question Answered |
|---|---------|-------------------|
| 2 | Conventions, Versioning & SHA-256 Lockfile Policy | "How do prompts evolve and stay tamper-proof?" |
| 3 | Actual Directory Layout (`prompts/v1.0/`) | "Where does each of the 17 YAML files live?" |
| 4 | Canonical Prompt YAML Schema (`PromptFile`) | "What is the universal prompt contract?" |
| 5 | Jinja2 Authoring Rules (`autoescape=False`) | "How are templates written safely without HTML corruption?" |
| 6 | Loader, Cache & Runtime API (`PromptLoader`) | "How does code load, verify, sanitize, and render prompts?" |
| 7 | Structured-Output Binding (Pydantic ↔ Prompt) | "How is JSON output enforced?" |
| 8 | Role Strategy: System / Developer / User | "Which trust boundary goes in which role?" |
| 9 | Prompt-Injection Guardrails (Defense-in-Depth) | "How do we resist prompt hijacking?" |
| 10 | XML-Tag Scaffolding & Native Thinking Level | "How do we pair prompts with Maximum Thinking?" |
| 11 | Variable Reference & 7-Stage Sanitization Pipeline | "What is safe to interpolate?" |
| 12 | Master Prompt Catalog (Exact 17 SHA-256-Locked Prompts) | "What prompts exist on disk today?" |
| 13 | Per-Agent Prompt Specifications | "What does each of the 17 prompts do?" |
| 14 | Dual-Provider Model Routing & Thinking Level | "Which provider/model/thinking level runs each prompt?" |
| 15 | Cost & Token Budgets per Prompt (`$5.00` Global Cap) | "What does each call cost?" |
| 16 | Prompt Testing, Calibration & Verification (`pytest`) | "How are prompts tested in CI?" |
| 17 | Promotion, Lockfile Refresh & Rollback Workflow | "How do prompt edits ship safely?" |
| 18 | `prompts/CHANGELOG-prompts.md` Rules | "How is prompt history recorded?" |
| 19 | Localization & UTF-8 Discipline | "How are locales handled for X?" |
| 20 | Observability, Trace Tagging & Secret Hygiene | "How are prompt calls audited without leaking PII/secrets?" |
| 21 | Traceability Matrix (PRD ↔ Agent ↔ Prompt ↔ Schema ↔ Tests) | "Where is each prompt bound and tested?" |
| A | Appendix A — Canonical Reference YAML Excerpts (Verbatim) | — |
| B | Appendix B — Implemented Injection-Guard Blocklist | — |
| C | Appendix C — Glossary Delta | — |

---

### 2. Conventions, Versioning & SHA-256 Lockfile Policy

#### 2.1 Normative keywords
"MUST", "MUST NOT", "SHOULD", "MAY" follow **RFC 2119**.

#### 2.2 Identifier scheme
Every prompt has a stable dot-delimited identifier:

```text
P-NN.<agent_dir>.<purpose_slug>
```

Examples from disk:
- `P-01.scout.signal_extract` → `prompts/v1.0/scout/signal_extract.yaml`
- `P-09.writer.draft_x` → `prompts/v1.0/writer/draft_x.yaml`
- `P-14.critic.rubric_eval` → `prompts/v1.0/critic/rubric_eval.yaml`
- `P-27.human_checkpoint.notification` → `prompts/v1.0/human_checkpoint/notification.yaml`

The `P-NN` numeric prefix is monotonic across the catalog. Retired legacy IDs (`P-02`, `P-04`, `P-10`, `P-11`, `P-13b`, `P-22`, `P-23`, `P-25`, `P-26`, `P-29`, `P-31`, `P-32`) are reserved and never reused.

Path resolution in `src/pred17ator/llm/_registry.py::_resolve_prompt_path()` splits `prompt_id` on `.` (requiring at least 3 parts) and maps `parts[-2]` / `parts[-1]` directly to `<root>/<agent>/<purpose>.yaml`.

#### 2.3 Semantic versioning rules

| Bump | Trigger | Verification Required |
|------|---------|-----------------------|
| **MAJOR** (`x.0`) | Output schema change, role contract change, or breaking variable rename | Full `pytest` unit/integration/eval suite + `prompts/CHANGELOG-prompts.md` + ADR |
| **MINOR** (`1.x`) | Instruction tightening, rubric clarity polish, new optional variable with default | `pytest tests/unit/llm/test_prompts.py`, security red-team suite, Critic calibration check (if Critic touched), lockfile hash refresh, `prompts/CHANGELOG-prompts.md` |
| **PATCH** | Typo or comment fix without behavioral change | Lockfile SHA-256 refresh + `pred17ator doctor` + `prompts/CHANGELOG-prompts.md` |

#### 2.4 Fail-closed active-version & SHA-256 lockfile
`config/prompts.lock.yaml` is the single Git-tracked source of truth pinning all **17** active prompts by both `version` (`locks:`) and exact file digest (`hashes: sha256:<hex>`):

```yaml
# config/prompts.lock.yaml (excerpt — all 17 prompts pinned with SHA-256)
locks:
  P-01.scout.signal_extract: "1.0"
  P-03.supervisor.route: "1.0"
  P-05.topic.select: "1.0"
  P-06.researcher.brief_compose: "1.0"
  P-07.researcher.citation_fix: "1.0"
  P-08.editor.refine: "1.0"
  P-08b.editor.apply_feedback: "1.0"
  P-09.writer.draft_x: "1.0"
  P-12.writer.partial_regen: "1.0"
  P-13.visual_artist.image_prompt: "1.0"
  P-14.critic.rubric_eval: "1.0"
  P-15.critic.delta_explain: "1.0"
  P-21.safety.safety_eval: "1.0"
  P-24.publisher.x_format: "1.0"
  P-27.human_checkpoint.notification: "1.0"
  P-28.memory.pii_redact: "1.0"
  P-30.guardrails.injection_check: "1.0"
hashes:
  P-01.scout.signal_extract: "sha256:..."
  # ... exact SHA-256 digest for every one of the 17 YAML files
```

**Fail-closed invariant.** `PromptLoader._check_pin()` verifies:
1. `config/prompts.lock.yaml` exists,
2. `prompt_id` is present in `locks`,
3. `locks[prompt_id] == pf.version`, and
4. when `hashes[prompt_id]` is set, `f"sha256:{hashlib.sha256(raw_bytes).hexdigest()}" == hashes[prompt_id]`.

Any mismatch or missing entry raises `PromptNotPinnedError` before rendering. Running `uv run pred17ator doctor` verifies all 17 lockfile entries and digests in one command.

---

### 3. Actual Directory Layout (`prompts/v1.0/`)

```text
prompts/
├── CHANGELOG-prompts.md                     ← Keep-a-Changelog audit log (checked by tests)
└── v1.0/
    ├── critic/
    │   ├── delta_explain.yaml               # P-15.critic.delta_explain
    │   └── rubric_eval.yaml                 # P-14.critic.rubric_eval
    ├── editor/
    │   ├── apply_feedback.yaml              # P-08b.editor.apply_feedback
    │   └── refine.yaml                      # P-08.editor.refine
    ├── guardrails/
    │   └── injection_check.yaml             # P-30.guardrails.injection_check
    ├── human_checkpoint/
    │   └── notification.yaml                # P-27.human_checkpoint.notification
    ├── memory/
    │   └── pii_redact.yaml                  # P-28.memory.pii_redact
    ├── publisher/
    │   └── x_format.yaml                    # P-24.publisher.x_format
    ├── researcher/
    │   ├── brief_compose.yaml               # P-06.researcher.brief_compose
    │   └── citation_fix.yaml                # P-07.researcher.citation_fix
    ├── safety/
    │   └── safety_eval.yaml                 # P-21.safety.safety_eval
    ├── scout/
    │   └── signal_extract.yaml              # P-01.scout.signal_extract
    ├── supervisor/
    │   └── route.yaml                       # P-03.supervisor.route
    ├── topic/
    │   └── select.yaml                      # P-05.topic.select
    ├── visual_artist/
    │   └── image_prompt.yaml                # P-13.visual_artist.image_prompt
    └── writer/
        ├── draft_x.yaml                     # P-09.writer.draft_x
        └── partial_regen.yaml               # P-12.writer.partial_regen
```

> **Note on self-contained YAML templates.** Each of the 17 YAML files is completely self-contained. Separate `_macros/*.j2` and `_examples/*.yaml` directories are **not** used in v1.0; security instructions, XML delimiters, and output JSON shape examples are authored directly inside each prompt's `messages:` list so SHA-256 pinning covers 100% of the prompt text with zero hidden include drift.

---

### 4. Canonical Prompt YAML Schema (`PromptFile`)

Every prompt YAML file is validated at load time by the Pydantic `StrictModel` hierarchy in `src/pred17ator/llm/_models.py` (`PromptFile`, `VariableSpec`, `MessageSpec`, `RenderedPrompt`) and checked by `yamllint` in pre-commit.

```python
# src/pred17ator/llm/_models.py (exact runtime schema)
class VariableSpec(StrictModel):
    name: str
    type: str
    required: bool
    default: Any = None
    sanitize: str | None = None

class MessageSpec(StrictModel):
    role: Literal["system", "developer", "user"]
    content: str

class PromptFile(StrictModel):
    id: str
    version: str
    title: str
    agent: str
    purpose: str
    prd_refs: list[str]
    feature_refs: list[str]
    pipeline_stage: str
    output_schema: str | None = None
    mode: Literal["json", "text", "tool_call"]
    language: Literal["en", "zh"]
    model_route: str
    fallback_chain: list[str]
    temperature: float = 0.7
    top_p: float = 0.95
    max_output_tokens: int = 4096
    input_token_budget: int = 8000
    variables: list[VariableSpec]
    few_shot_examples: list[str] = []
    allowed_tools: list[str] = []
    messages: list[MessageSpec]
    metadata: dict[str, Any] = {}
```

#### 4.1 Required vs. optional keys

| Key | Required | Notes |
|-----|----------|-------|
| `id`, `version`, `title`, `agent`, `purpose`, `messages` | Yes | Validated by `PromptFile.model_validate()`. |
| `prd_refs`, `feature_refs`, `pipeline_stage` | Yes | Required for traceability (§21). |
| `mode`, `language`, `model_route`, `fallback_chain` | Yes | `mode ∈ {"json", "text", "tool_call"}`; `fallback_chain` is `[]` for local Jinja-only templates (`P-27`). |
| `output_schema` | Optional (`str \| None`) | Class name resolved via `_build_registry()` / `_build_schema_map()` in `src/pred17ator/llm/_registry.py` (e.g., `WriterOutput`, `CriticOutput`, `SafetyOutput`). |
| `variables` | Yes | Closed-world list; undeclared or missing required keys raise `PromptValidationError`. |
| `allowed_tools` | Optional (default `[]`) | Enforced when caller passes `tools=[...]` to `PromptLoader.render()`. |
| `temperature`, `top_p`, `max_output_tokens`, `input_token_budget`, `metadata` | Optional (defaults in `PromptFile`) | Runtime `LLMGateway` auto-bumps `max_tokens >= 16384` and `timeout_s >= 180.0` when `thinking_level` is `"xhigh"` or `"max"`. |

---

### 5. Jinja2 Authoring Rules (`autoescape=False`)

The Jinja2 environment in `src/pred17ator/llm/_registry.py` is configured as:

```python
_JINJA_ENV = SandboxedEnvironment(
    autoescape=False,
    undefined=StrictUndefined,
)
```

#### 5.1 Why `autoescape=False` is intentional and required
Prompts are transmitted to LLM APIs as Markdown, JSON, and plain text — **never** rendered directly into an HTML browser DOM. Earlier drafts specified `autoescape=True`, which HTML-encoded quotes, apostrophes, and ampersands inside JSON payloads and draft text into `&quot;`, `&#39;`, and `&amp;`, corrupting structured-output prompts and inflating token counts. Security isolation is instead enforced by:
1. `jinja2.sandbox.SandboxedEnvironment` (blocks unsafe attribute/callable execution),
2. `StrictUndefined` (unknown template variables raise `UndefinedError` fail-closed),
3. Closed-world variable declaration checks in `PromptLoader.render()`,
4. The 7-stage recursive sanitization pipeline in `src/pred17ator/llm/_sanitizers.py`, and
5. `InjectionGuard` (`src/pred17ator/safety/injection_guard.py`) before untrusted inputs enter the graph.

#### 5.2 Authoring rules
1. **No arbitrary template includes** — prompts are self-contained YAML files; `_JINJA_ENV` has no `FileSystemLoader` attached.
2. **Every template variable MUST be declared** in `variables:`. Undeclared kwargs passed to `render()` raise `PromptValidationError`.
3. **Avoid double `| tojson` encoding** — agents serialize complex objects once before passing string variables, so YAML templates interpolate `{{ research_brief }}` cleanly without double-escaping quotes.
4. **Role separation** — `system`, `developer`, and `user` blocks are distinct entries in `messages:`.
5. **XML data boundaries** — untrusted or dynamic inputs are delimited inside explicit tags (`<current_draft>`, `<research_brief>`, `<draft>`, `<untrusted>`) with explicit instructions to treat bracketed content strictly as DATA.
6. **Determinism** — no `now()` or `random()` calls inside templates.

---

### 6. Loader, Cache & Runtime API (`PromptLoader`)

Implemented in `src/pred17ator/llm/prompts.py`:

- **`PromptLoader(root: Path, lockfile: Path)`**:
  - `load(prompt_id: str) -> PromptFile`: resolves `<root>/<agent>/<purpose>.yaml`, parses YAML, validates via `PromptFile.model_validate()`, checks lockfile version and SHA-256 hash pin via `_check_pin()`, and caches the `PromptFile` in `self._cache` for the loader instance lifetime.
  - `render(prompt_id: str, tools: list[str] | None = None, **vars_: Any) -> RenderedPrompt`:
    1. Calls `load(prompt_id)`.
    2. Enforces closed-world variable checks (rejects both extra undeclared variables and missing required variables).
    3. Enforces `allowed_tools` whitelist when `pf.allowed_tools` is non-empty and `tools` is supplied.
    4. Applies recursive sanitization (`_sanitise_value()` across `str`, `list`, `tuple`, `dict`) using each variable's `sanitize` chain.
    5. Resolves `bound_model` for `mode == "json"` via `_build_registry()` and `_build_schema_map()` and verifies `bound_model.__name__ == pf.output_schema`.
    6. Renders every message in `pf.messages` via `_JINJA_ENV.from_string(msg.content).render(**context)`.
    7. Returns `RenderedPrompt(prompt_id, version, messages, bound_model, rendered_at, allowed_tools)`.
  - `PromptLoader.validate_lockfile(lockfile: Path, root: Path) -> list[str]`: static health check used by `pred17ator doctor` and unit tests to verify every pinned prompt exists on disk.

---

### 7. Structured-Output Binding (Pydantic ↔ Prompt)

For prompts with `mode: json`, structured output is enforced in three cooperating layers:

1. **Prompt-side contract** — the prompt system/user messages specify the exact field names, constraints, and canonical JSON shape.
2. **Gateway-side formatting & cleaning** — `LLMGateway` (`src/pred17ator/llm/gateway.py`) invokes the configured provider (OpenRouter or Direct Google Gemini API), strips any `<thinking>...</thinking>` tags and markdown fences server-side, and applies `_json_fixer.py` recovery for minor formatting defects.
3. **Client-side Pydantic validation** — `RenderedPrompt.bound_model` validates parsed JSON against the domain `StrictModel` in `src/pred17ator/models/`.

#### 7.1 Prompt-to-Model Registry (`src/pred17ator/llm/_registry.py`)

| Prompt ID | Agent | Bound Pydantic Model (`_REGISTRY`) |
|-----------|-------|------------------------------------|
| `P-01.scout.signal_extract` | Scout | `ScoutOutput` |
| `P-03.supervisor.route` | Supervisor | `RoutingDecision` |
| `P-05.topic.select` | Topic Selector | `TopicProposal` |
| `P-06.researcher.brief_compose` | Researcher | `ResearchBrief` |
| `P-07.researcher.citation_fix` | Researcher | `ResearchBrief` |
| `P-08.editor.refine` | Editor | `WriterOutput` |
| `P-08b.editor.apply_feedback` | Editor | `WriterOutput` |
| `P-09.writer.draft_x` | Writer | `WriterOutput` |
| `P-12.writer.partial_regen` | Writer | `WriterOutput` |
| `P-14.critic.rubric_eval` | Critic | `CriticOutput` |
| `P-21.safety.safety_eval` | Safety | `SafetyOutput` |
| `P-30.guardrails.injection_check` | Guardrails | `InjectionVerdict` |

Additional prompts returning structured JSON parsed directly by their caller (`bound_model=None` in `_REGISTRY`):
- `P-13.visual_artist.image_prompt` — returns image/video prompt JSON parsed by `VisualArtist` into media generation inputs and `VisualOutput`.
- `P-24.publisher.x_format` — returns verified X post/thread payload JSON consumed by `Publisher`.
- `P-28.memory.pii_redact` — returns `{redacted_text, spans}` JSON consumed by `MemoryPIIRedactor`'s `LLMModerationPass`.

Text-mode prompts (`mode: text`):
- `P-15.critic.delta_explain` — returns a concise 1–3 sentence `delta_summary` string.
- `P-27.human_checkpoint.notification` — pure local Jinja2 notification template (`fallback_chain: []`, zero LLM calls).

---

### 8. Role Strategy: System / Developer / User

`MessageSpec.role` supports `"system"`, `"developer"`, and `"user"`:

| Role | Content Source | Trust Level |
|------|----------------|-------------|
| `system` | Prompt YAML `role: system` block (Git-tracked & SHA-256 locked) | **TRUSTED** |
| `developer` | Optional runtime/operational context injected by caller | **TRUSTED** |
| `user` | Interpolated prompt inputs (`<current_draft>`, `<research_brief>`, `<untrusted>`) | **UNTRUSTED** |

When a downstream provider or model does not separate `developer` from `system`, LiteLLM / `LLMGateway` maps operational framing cleanly without exposing untrusted user payloads inside the `system` role.

---

### 9. Prompt-Injection Guardrails (Defense-in-Depth)

Prompt-injection defense is implemented across five active layers in `src/pred17ator/safety/injection_guard.py`, `src/pred17ator/llm/_sanitizers.py`, and `prompts/v1.0/guardrails/injection_check.yaml`:

| Layer | Implementation | Location |
|-------|----------------|----------|
| **L1 — Provenance Tagging** | Wraps untrusted text inside `<untrusted source="...">...</untrusted>` XML tags | `InjectionGuard` (`safety/injection_guard.py`) |
| **L2 — 7-Stage Sanitization** | Baseline Unicode NFKC normalization + C0/C1/zero-width/bidi/Unicode-Tag (`U+E0020–U+E007F`) stripping + optional HTML strip, length cap (`32,768` chars), regex blocklist, and PII redaction | `sanitise_pipeline()` (`llm/_sanitizers.py`) |
| **L3 — Extended Regex Blocklist** | Categorized regex detection (`instruction_override`, `role_swap`, `secret_exfil`, `tool_confusion`, `unicode_tag_injection`, `base64_jailbreak`) | `InjectionGuard._BLOCKLIST_PATTERNS` (`safety/injection_guard.py`) |
| **L4 — Canary Token & Tool-Call Stripping** | Generates `__SYS_TOKEN_<nonce>__` canary framing and strips embedded tool-call injection directives (EC-05a) + emits `structlog` audit events | `InjectionGuard` (`safety/injection_guard.py`) |
| **L5 — LLM Injection Classifier (`P-30`) + Whitelist** | `P-30.guardrails.injection_check` classifies ambiguous untrusted payloads into `InjectionVerdict`; `PromptLoader.render()` enforces per-prompt `allowed_tools` whitelists | `prompts/v1.0/guardrails/injection_check.yaml`, `llm/prompts.py` |

All vectors are verified offline by `tests/unit/safety/test_injection_guard.py` and `tests/security/test_red_team_battery.py`.

---

### 10. XML-Tag Scaffolding & Native Thinking Level

#### 10.1 XML data tags
Every prompt consuming variable payloads wraps them in explicit XML tags (`<current_draft>`, `<research_brief>`, `<visual_assets>`, `<previous_critic>`, `<draft>`, `<untrusted>`) and includes an explicit data-only reminder.

#### 10.2 Native Thinking Level (Round 2 — Default `"max"` / Maximum)
Rather than relying solely on ad-hoc prompt-level chain-of-thought hacks, `pred17ator` exposes a first-class **`thinking_level`** control across **both** providers (`"minimal" | "low" | "medium" | "high" | "xhigh" | "max"`, default **`"max"`** via `PRED17_THINKING_LEVEL=max` and Hybrid X Studio's ZenLauncher):

- **Model-aware `"max"` resolution:**
  - `google/gemini-4-neon` & `google/gemini-4-hydrogen` (OpenRouter and Direct Gemini API) → **`"xhigh"`** (highest supported reasoning depth for Gemini 4 Neon/Hydrogen).
  - `google/gemini-4-carbon`, `google/gemini-4-argon`, `gemini-3*` → **`"high"`**.
  - OpenRouter models explicitly declaring `"max"` in `supported_efforts` (discovered dynamically via `ModelCatalogService`) → **`"max"`** passed via `extra_body={"reasoning": {"effort": "max"}}`.
- **Automatic token & timeout headroom:** When effective thinking depth is `"xhigh"` or `"max"`, `LLMGateway` automatically bumps `max_tokens >= 16384` and `timeout_s >= 180.0` so internal reasoning tokens (which share the output token budget) never truncate JSON responses mid-thought.
- **Server-side `<thinking>` stripping:** `LLMGateway` strips any `<thinking>...</thinking>` (and `<thought>...</thought>`) tags from returned text before JSON extraction, Pydantic validation, or `GraphState` persistence so internal reasoning never leaks into downstream prompts or published X posts.

---

### 11. Variable Reference & 7-Stage Sanitization Pipeline

Implemented in `src/pred17ator/llm/_sanitizers.py::sanitise_pipeline()`:

| Stage | Filter Token | Behavior | Applied When |
|-------|--------------|----------|--------------|
| 1 | `nfkc_normalise` | `unicodedata.normalize("NFKC", value)` | **Always** (baseline) |
| 2 | `strip_control` | Strips C0 (`U+0000–001F`), C1 (`U+007F–009F`), zero-width (`U+200B–200F`), bidi overrides (`U+202A–202E`), isolates (`U+2066–2069`), and Unicode Tags (`U+E0020–E007F`, AT-085) | **Always** (baseline) |
| 3 | `strip_html` | Strips `<[^>]+>` tags via compiled regex | Listed in `sanitize:` |
| 4 | `jinja_escape` | Handled via `SandboxedEnvironment` isolation (no HTML entity corruption; `autoescape=False`) | Listed in `sanitize:` |
| 5 | `length_cap` | Raises `PromptValidationError` if `len(value) > 32_768` | Listed in `sanitize:` |
| 6 | `injection_guard` | Rejects `_INJECTION_BLOCKLIST` substrings and residual Unicode Tag code points with `PromptValidationError` | Listed in `sanitize:` |
| 7 | `pii_redact` | Replaces emails and phone numbers (digit-guarded to avoid false positives on short numbers/tickers) with `[REDACTED-PII]` | Listed in `sanitize:` |

Filter chains are declared as `+`-delimited strings (e.g., `strip_control+length_cap`, `nfkc_normalise+strip_control+strip_html+jinja_escape`). Any unrecognized filter name raises `UnknownSanitiserError` fail-closed. `PromptLoader._sanitise_value()` applies `sanitise_pipeline()` recursively through nested `list`, `tuple`, and `dict` values.

---

### 12. Master Prompt Catalog (Exact 17 SHA-256-Locked Prompts)

Every file below exists on disk under `prompts/v1.0/` and is SHA-256 pinned in `config/prompts.lock.yaml`:

| # | Prompt ID | File (`prompts/v1.0/...`) | Agent | Mode | Output Schema | `model_route` | Temp | Stage |
|---:|-----------|---------------------------|-------|------|---------------|---------------|-----:|-------|
| 1 | `P-01.scout.signal_extract` | `scout/signal_extract.yaml` | `scout` | `json` | `ScoutOutput` | `scout_primary` | 0.5 | `S-01-scout` |
| 2 | `P-03.supervisor.route` | `supervisor/route.yaml` | `supervisor` | `json` | `RoutingDecision` | `supervisor_fallback` | 0.0 | `S-00-supervise` |
| 3 | `P-05.topic.select` | `topic/select.yaml` | `topic` | `json` | `TopicProposal` | `topic_primary` | 0.5 | `S-02-topic` |
| 4 | `P-06.researcher.brief_compose` | `researcher/brief_compose.yaml` | `researcher` | `json` | `ResearchBrief` | `researcher_primary` | 0.3 | `S-04-research` |
| 5 | `P-07.researcher.citation_fix` | `researcher/citation_fix.yaml` | `researcher` | `json` | `ResearchBrief` | `researcher_primary` | 0.2 | `S-04-research` |
| 6 | `P-08.editor.refine` | `editor/refine.yaml` | `editor` | `json` | `WriterOutput` | `editor_primary` | 0.5 | `S-07-edit` |
| 7 | `P-08b.editor.apply_feedback` | `editor/apply_feedback.yaml` | `editor` | `json` | `WriterOutput` | `editor_primary` | 0.5 | `S-07-edit` |
| 8 | `P-09.writer.draft_x` | `writer/draft_x.yaml` | `writer` | `json` | `WriterOutput` | `writer_primary` | 0.7 | `S-05-write` |
| 9 | `P-12.writer.partial_regen` | `writer/partial_regen.yaml` | `writer` | `json` | `WriterOutput` | `editor_primary` | 0.5 | `S-07-edit` |
| 10 | `P-13.visual_artist.image_prompt` | `visual_artist/image_prompt.yaml` | `visual_artist` | `json` | *(parsed by VisualArtist)* | `visual_primary` | 0.7 | `S-06-visual` |
| 11 | `P-14.critic.rubric_eval` | `critic/rubric_eval.yaml` | `critic` | `json` | `CriticOutput` | `critic.rubric` | 0.2 | `S-08-critic` |
| 12 | `P-15.critic.delta_explain` | `critic/delta_explain.yaml` | `critic` | `text` | *(plain string)* | `critic.delta` | 0.0 | `S-08-critic` |
| 13 | `P-21.safety.safety_eval` | `safety/safety_eval.yaml` | `safety` | `json` | `SafetyOutput` | `safety_primary` | 0.0 | `S-09-safety` |
| 14 | `P-24.publisher.x_format` | `publisher/x_format.yaml` | `publisher` | `json` | *(verified X payload)* | `publisher_primary` | 0.2 | `S-10-publish` |
| 15 | `P-27.human_checkpoint.notification` | `human_checkpoint/notification.yaml` | `human_checkpoint` | `text` | *(local Jinja2 template)* | `notification` | 0.0 | `S-09-human-checkpoint` |
| 16 | `P-28.memory.pii_redact` | `memory/pii_redact.yaml` | `memory` | `json` | *(redacted text + spans)* | `memory.pii` | 0.0 | `S-M-write` |
| 17 | `P-30.guardrails.injection_check` | `guardrails/injection_check.yaml` | `guardrails` | `json` | `InjectionVerdict` | `guardrails.inject` | 0.0 | `S-G-pre` |

> **Catalog count:** Exactly **17** active English (`language: en`) prompts covering the entire X-only pipeline. All 16 LLM prompts unify on `fallback_chain: ["google/gemini-4-neon"]` (with Direct Gemini API mapping to `gemini-4-neon`); `P-27` is rendered locally with `fallback_chain: []`. Retired multi-platform and deprecated IDs (`P-02`, `P-04`, `P-10`, `P-11`, `P-13b`, `P-22`, `P-23`, `P-25`, `P-26`, `P-29`, `P-31`, `P-32`) are permanently removed and reserved.

---

### 13. Per-Agent Prompt Specifications

#### 13.1 Scout — `P-01.scout.signal_extract`
- **Purpose:** Ingest raw X search signals (keywords, posts, sentiment) and normalize them into structured `TrendSignal` objects inside `ScoutOutput`.
- **Variables:** `query_keywords` (req), `time_window_hours` (int, default `24`), `platform_filter` (str, default `"x"`).
- **Allowed tools:** `["x_search", "x.search", "rss_fetch", "memory_query"]`.
- **Trust:** All external signal content passes through `InjectionGuard` before downstream synthesis.

#### 13.2 Supervisor — `P-03.supervisor.route`
- **Purpose:** LLM fallback routing decision emitting `RoutingDecision` ONLY when the deterministic YAML rule engine (`config/routing-v1.0.yaml`) returns an ambiguous state.
- **Variables:** `current_node` (req), `iteration_count` (req), `last_output_summary` (opt, `strip_control+length_cap+pii_redact`).
- **Hard constraints:** Cycle bounds (`config/cycle-policy-v1.0.yaml`) and the `$5.00` global budget guard are enforced deterministically before routing; `next_node` is restricted to the 13 valid `NextNode` literals (`scout`, `topic`, `topic_checkpoint`, `researcher`, `writer`, `visual`, `editor`, `critic`, `safety`, `publisher`, `analyst`, `human`, `end`).

#### 13.3 Topic Selector — `P-05.topic.select`
- **Purpose:** Rank and propose X topic angles from `ScoutOutput`, returning `TopicProposal` (`target_platform="x"`, projected engagement, grounded citations) to feed the 3-angle `topic_checkpoint` picker in Hybrid X Studio.
- **Variables:** `scout_signals` (req), `locale` (opt, default `"en"`).
- **Allowed tools:** `["memory_query"]`.

#### 13.4 Researcher — `P-06.researcher.brief_compose` & `P-07.researcher.citation_fix`
- **Purpose:** `P-06` synthesizes RAG memory (`rag_context`) and live X/web search (`web_context`) into a cited `ResearchBrief`. `P-07` performs targeted delta patches on flagged claims when `CriticOutput.re_invoke_researcher` triggers (`researcher` cycle bound ≤ 2).
- **Variables:**
  - `P-06`: `topic_proposal` (req), `rag_context` (opt), `web_context` (opt).
  - `P-07`: `existing_brief` (req), `critic_flags` (req), `web_context` (opt).
- **Allowed tools:** `["x_search", "x.search", "memory_recall"]`.

#### 13.5 Writer — `P-09.writer.draft_x` & `P-12.writer.partial_regen`
- **Purpose:** `P-09` drafts either a single X post (`post_mode="single"`, 1 tweet) or connected X thread (`post_mode="thread"`, 3–7 / up to 25 tweets) strictly obeying `<= 280` characters per tweet while preserving citations from `ResearchBrief`. `P-12` regenerates ONLY a flagged tweet/section when targeted editing is insufficient.
- **Variables:**
  - `P-09`: `topic_proposal` (req), `research_brief` (req), `post_mode` (default `"thread"`), `style_context` (opt), `feedback_history` (opt), `locale` (default `"en"`).
  - `P-12`: `current_draft` (req), `section_target` (req), `critic_suggestions` (req), `user_demand` (opt).
- **Output:** `WriterOutput` containing `draft_markdown`, `x_thread` (`XThreadAdaptation` with `thread_posts`, `media_attachments`, `hashtags`, `mode`), `confidence_score`, `sources`, and `citations`.

#### 13.6 Visual Artist — `P-13.visual_artist.image_prompt`
- **Purpose:** Composes high-craft editorial image prompts for **Google Nano Banana 3** (`google/gemini-nano-banana-3` via `OpenRouterImageAdapter` or `gemini-nano-banana-3` via `GeminiImageAdapter`, fallback `LLMImageAdapter` SVG) and an optional synchronized-audio promo video prompt for **Google Gemini Omni 1.2 Flash** (`google/gemini-omni-1.2-flash`, canonical slug `google/gemini-omni-1.2-flash-20261105`, via `OpenRouterVideoAdapter` or Direct Gemini Interactions API `GeminiVideoAdapter`, fallback `FFmpegVideoAdapter`).
- **Variables:** `draft_text` (req), `image_count` (int, default `2`), `include_video` (bool, default `False`), `reference_count` (int, default `0`), `style_keywords` (default `"editorial, crisp, high-contrast, modern tech"`).
- **Video specification notes:** Omni 1.2 Flash supports `duration_s` `3..15s` (default `4s`), `resolution` `360p|720p|1080p|4K` (default `720p`), `aspect_ratio` `16:9|9:16`, with native synchronized audio always enabled (`generate_audio` parameter omitted).

#### 13.7 Editor — `P-08.editor.refine` & `P-08b.editor.apply_feedback`
- **Purpose:** `P-08` revises an X `WriterOutput` draft using `CriticOutput.revise_suggestions` and `rubric_failures` while keeping every tweet `<= 280` chars and preserving citations. `P-08b` applies interactive user feedback or Studio AI Polish presets (optionally scoped to `section_targets` + `section_manifest`).
- **Variables:**
  - `P-08`: `current_draft` (req), `critic_suggestions` (req), `rubric_failures` (default `"[]"`), `user_demand` (opt).
  - `P-08b`: `current_draft` (req), `user_feedback` (req), `section_targets` (default `"[]"`), `section_manifest` (default `"{}"`), `critic_suggestions` (default `"[]"`), `user_demand` (opt).

#### 13.8 Critic — `P-14.critic.rubric_eval` & `P-15.critic.delta_explain`
- **Purpose:** `P-14` scores the current X draft on the **frozen 7-dimension rubric** (ADR-0017; `config/critic-rubric-v1.0.yaml`):
  - `engagement_potential` (0.25), `clarity_readability` (0.20), `emotional_resonance` (0.20), `trend_mood_alignment` (0.15), `factual_accuracy` (0.10), `platform_optimization` (0.05), `visual_synergy` (0.05).
  - Emits `CriticOutput` with `quality_band` (`"green"` ≥ `85.0`, `"amber"` `70.0–84.99`, `"red"` `< 70.0`) and `re_invoke_researcher: true` whenever `factual_accuracy < 100`.
  - `P-15` produces a concise 1–3 sentence `delta_summary` explaining score progression between `previous_critic` and `current_critic` (supporting the `delta_critic_threshold: 5.0` points cycle rule).
- **Unified vs. Cross-Family Evaluation:** Under unified Gemini 4 Neon routing, `Critic` runs with `allow_self_eval=True` by default (`google/gemini-4-neon` / `gemini-4-neon`). Operators who want strict cross-family judging can select any alternate Critic model via `config/models.yaml` or Hybrid X Studio's dynamic model picker (`GET /api/providers/models`).
- **Calibration:** Verified against the 50-item golden set in `eval/golden_dataset.json` via `tests/eval/test_critic_calibration.py` (`Spearman ρ >= 0.70`).

#### 13.9 Safety — `P-21.safety.safety_eval`
- **Purpose:** Fail-closed pre-publish X content safety gate emitting `SafetyOutput`.
- **Categories:** `toxicity`, `bias`, `policy_risk`, `misinformation`, `x_policy`, `pii_leak`, `prompt_injection`.
- **Decision thresholds:** `recommended_action` is `"approve"` (`risk_score < 0.3` and zero `"high"` flags), `"revise"` (`0.3 <= risk_score < 0.7`, max 2 safety iterations before forced block), or `"block"` (`risk_score >= 0.7` or any `"high"` flag). `passed` is `True` ONLY when `recommended_action == "approve"`.
- **Variables:** `draft_text` (req, `strip_control+length_cap`).

#### 13.10 Publisher — `P-24.publisher.x_format`
- **Purpose:** Pre-publish X verification and formatting check confirming every tweet in `thread_posts` is `<= 280` characters, preserves factual citations, and formats hashtags cleanly prior to X API v2 dispatch (dry-run or live publish).
- **Variables:** `thread_posts` (req), `hashtags` (default `"[]"`), `user_demand` (opt).
- **No-auto-publish invariant:** `Publisher` enforces `safety_gate.passed == True` AND explicit human approval before any live X API v2 call.

#### 13.11 Human Checkpoint — `P-27.human_checkpoint.notification`
- **Purpose:** **Pure Jinja2 notification template** (rendered locally by `src/pred17ator/tools/notifications.py`, zero LLM tokens, `fallback_chain: []`) that builds human review notifications (Telegram/Discord/Email/Studio callback links) when the LangGraph `human` interrupt fires.
- **Note on historical correction:** Earlier documentation mistakenly labeled `P-27` as an Analyst report prompt. In the implemented codebase, `P-27` is `P-27.human_checkpoint.notification` (`prompts/v1.0/human_checkpoint/notification.yaml`), while `PerformanceAnalyst` (`src/pred17ator/agents/analyst.py`) computes deterministic analytics deltas without a separate LLM prompt YAML.
- **Variables:** `draft_summary`, `critic_score`, `critic_target`, `safety_verdict`, `platform`, `iteration_count`, `escalation_tier` (default `0`: `0`=initial, `1`=30 min reminder, `2`=60 min urgent, `3`=120 min auto-pause), `approve_url`, `reject_url`, `feedback_url`, `draft_hash`. All action URLs carry server-verified HMAC-SHA256 signatures.

#### 13.12 Memory & Guardrails — `P-28.memory.pii_redact` & `P-30.guardrails.injection_check`
- **Memory (`P-28.memory.pii_redact`):** Final-pass contextual PII detection after deterministic regex scrubbing (`MemoryPIIRedactor` in `src/pred17ator/memory/pii.py` & `memory/_llm_moderation.py`), returning redacted text and span annotations before persistent Chroma writes.
  - **Variables:** `text` (req, `strip_control+length_cap`), `language` (default `"en"`).
- **Guardrails (`P-30.guardrails.injection_check`):** Pre-Supervisor LLM classifier emitting `InjectionVerdict` across `instruction_override`, `role_swap`, `secret_exfil`, `tool_confusion`, `unicode_tag_injection`, `base64_jailbreak`, `multi_turn_drip`, and `none`.
  - **Variables:** `untrusted_text` (req, `nfkc_normalise+strip_control+strip_html+jinja_escape`).

---

### 14. Dual-Provider Model Routing & Thinking Level

All 16 LLM prompts route through `LLMGateway` (`src/pred17ator/llm/gateway.py`) with dual-provider support configured in `config/models.yaml`, `config/visual-providers.yaml`, and `Settings` (`src/pred17ator/settings.py`):

| Modality | Active Provider: `openrouter` (`openrouter.ai`) | Active Provider: `gemini` (`generativelanguage.googleapis.com`) | Local Fallback |
|----------|-----------------------------------------------|----------------------------------------------------------------|----------------|
| **Reasoning / Drafting / Critic / Safety** | `google/gemini-4-neon` | `gemini-4-neon` (`POST /v1beta/models/...:generateContent` via LiteLLM `gemini/`) | Configurable via `fallback_chain` & dynamic catalog |
| **Thinking Level (Default)** | `"max"` → resolves to `"xhigh"` on Gemini 4 Neon/Hydrogen (`"max"` via `extra_body.reasoning.effort` on models declaring `"max"`) | `"max"` → resolves to `thinkingConfig.thinkingLevel="xhigh"` on `gemini-4-neon` (`"high"` on Carbon/Argon/Gemini 3) | Auto-bumps `max_tokens >= 16384`, `timeout_s >= 180.0` |
| **Image Generation** | `google/gemini-nano-banana-3` (`OpenRouterImageAdapter`) | `gemini-nano-banana-3` (`GeminiImageAdapter`, `generateContent` `responseModalities: ["TEXT", "IMAGE"]`) | `LLMImageAdapter` (offline SVG) |
| **Video Generation** | `google/gemini-omni-1.2-flash` (`OpenRouterVideoAdapter`; `canonical_slug: google/gemini-omni-1.2-flash-20261105`) | `gemini-omni-1.2-flash` (`GeminiVideoAdapter`, Interactions API `POST /v1beta/interactions` → poll → URI download) | `FFmpegVideoAdapter` (local PIL+FFmpeg MP4) |

**Dynamic Live Model Catalog:** `ModelCatalogService` (`src/pred17ator/llm/catalog.py`) exposes `GET /api/providers/models?provider=openrouter|gemini&refresh=false` so Hybrid X Studio users can search and override text, image, or video models dynamically from live provider catalogs (e.g., 488 OpenRouter text/reasoning models, 69 image models, 36 video models, or 75 Direct Gemini models) without editing YAML files.

> **Config precedence:** Per-agent defaults live in `config/models.yaml` (`ModelsConfig.agents`), overridden by campaign-level selections from Hybrid X Studio (`CreateCampaignRequest`) or environment variables (`PRED17_LLM_PROVIDER`, `PRED17_THINKING_LEVEL`, `PRED17_REASONING_MODEL`, `PRED17_IMAGE_MODEL`, `PRED17_VIDEO_MODEL`).

---

### 15. Cost & Token Budgets per Prompt (`$5.00` Global Cap)

Spend across all LLM, image, and video calls is guarded by the persistent SQLite ledger (`cost_ledger.sqlite`, WAL mode) in `src/pred17ator/observability/cost.py::CostTracker`, enforcing a **`$5.00` hard per-run AND global cumulative cap** (warning at `80%` = `$4.00`, pre-flight `check_budget()` blocking BEFORE outbound API calls).

| Category / Prompt Group | Typical Tokens / Spec | Estimated Cost per Call (USD) | Typical Calls / X Run |
|-------------------------|-----------------------|------------------------------:|----------------------:|
| `P-01` Scout, `P-05` Topic, `P-03` Supervisor | 1–4K in / 1–4K out (+ thinking headroom) | `$0.01 – $0.03` | 2–3 |
| `P-06`/`P-07` Researcher | 4–8K in / 2–4K out | `$0.02 – $0.05` | 1–2 |
| `P-09`/`P-12` Writer & `P-08`/`P-08b` Editor | 4–8K in / 2–4K out | `$0.03 – $0.06` | 2–3 |
| `P-14`/`P-15` Critic & `P-21` Safety | 4–8K in / 1–4K out | `$0.02 – $0.05` | 2–4 |
| `P-13` Visual prompt + `P-24` Publisher + `P-28`/`P-30` | 1–4K in / 0.2–2K out | `$0.002 – $0.02` | 2–4 |
| `P-27` Human Checkpoint Notification | Local Jinja2 render | `$0.00` | 1+ |
| **Nano Banana 3 Image (`google/gemini-nano-banana-3`)** | 1K–2K editorial PNG/JPEG | `~$0.04 – $0.05` | 1–2 |
| **Gemini Omni 1.2 Flash Video (`google/gemini-omni-1.2-flash`)** | 3–15s (default `4s`), native audio always on | `360p`: `$0.023172/s` (`$0.093`/4s)<br/>`720p`: `$0.069504/s` (`$0.278`/4s)<br/>`1080p`: `$0.104256/s` (`$0.417`/4s)<br/>`4K`: `$0.208512/s` (`$0.834`/4s) | 0–1 (optional) |
| **Total Typical X Campaign (Text + 1 Image + Optional 4s@720p Video)** | — | **`~$0.15 – $0.55`** | Well inside **`$5.00`** global cap |

---

### 16. Prompt Testing, Calibration & Verification (`pytest`)

Prompt correctness, integrity, and safety are enforced directly through the repository's `pytest` test suite and CLI health checks (self-contained — no external prompt-testing harness or separate MCP prompt server is required):

| Verification Gate | Command / Test File | What It Enforces |
|-------------------|---------------------|------------------|
| Lockfile & SHA-256 integrity | `uv run pred17ator doctor` & `tests/unit/llm/test_prompts.py` | All 17 YAML files exist, validate against `PromptFile`, match `config/prompts.lock.yaml` versions & SHA-256 digests, reject undeclared/missing variables and unknown sanitisers, verify `autoescape=False` and `allowed_tools` whitelist. |
| YAML style & hygiene | `uv run yamllint` (pre-commit hook on `^(config\|prompts)/.*\.ya?ml$`) | Valid YAML formatting, UTF-8 cleanliness, no duplicate keys. |
| Injection & red-team resistance | `tests/unit/safety/test_injection_guard.py` & `tests/security/test_red_team_battery.py` | NFKC + Unicode-Tag (`U+E0020–E007F`) stripping, blocklist detection, tool-call smuggling rejection, fail-closed safety blocking. |
| Critic calibration | `tests/eval/test_critic_calibration.py` (`eval/critic_calibration/`) | Validates frozen 7-dimension weights and Spearman `ρ >= 0.70` calibration harness over `eval/golden_dataset.json`. |
| Live dual-provider smoke (opt-in) | `uv run pytest -m live_llm` (`tests/e2e/test_live_openrouter.py`) | Exercises live Gemini 4 Neon + Nano Banana 3 + Omni 1.2 Flash within strict `$5.00` ledger enforcement. |

---

### 17. Promotion, Lockfile Refresh & Rollback Workflow

```mermaid
flowchart LR
    A[Edit prompt YAML<br/>under prompts/v1.0/] --> B[Recompute SHA-256<br/>in config/prompts.lock.yaml]
    B --> C[Update prompts/<br/>CHANGELOG-prompts.md]
    C --> D[Run uv run pred17ator doctor<br/>+ pytest + yamllint]
    D -->|fail| A
    D -->|pass| E[PR Review & CI Green<br/>.github/workflows/pr.yml]
    E --> F[Merge to master]
```

**Rollback:** Reverting the prompt YAML and its matching SHA-256 entry in `config/prompts.lock.yaml` via `git revert` restores prior behavior immediately with full integrity verification.

---

### 18. `prompts/CHANGELOG-prompts.md` Rules

`prompts/CHANGELOG-prompts.md` follows Keep-a-Changelog format (`Added`, `Changed`, `Removed`, `Security`). Every PR modifying any file in `prompts/v1.0/` or `config/prompts.lock.yaml` MUST append an entry listing:
1. Prompt ID(s) and version (`1.0` or bumped version),
2. Concise reason for the change (e.g., schema alignment, rubric wording, Omni video prompt update), and
3. Lockfile hash update confirmation.

---

### 19. Localization & UTF-8 Discipline

- All 17 active prompts are authored in UTF-8 (no BOM) with `language: en` (`PromptFile.language` retains `Literal["en", "zh"]` for schema compatibility, while `P-05`, `P-09`, and `P-28` accept a `locale` / `language` variable defaulting to `"en"`).
- Users authoring non-English X posts pass their target language via `user_demand` and `locale`; brand tone and `style_keywords` are passed cleanly through `style_context` without opaque auto-translation layers.

---

### 20. Observability, Trace Tagging & Secret Hygiene

- **Structured logs:** `structlog` JSON logging (`src/pred17ator/observability/logging_config.py`) binds `correlation_id`, `node_name`, and `iteration`.
- **Langfuse tracing (optional `[obs]`):** `LangfuseExporter` (`src/pred17ator/observability/langfuse_exporter.py`) samples 10% of normal threads deterministically (SHA-256 of `thread_id`) and 100% of `ERROR`/`WARN`, `safety_blocked`, and `eval` runs, scrubbing all spans with `PIIScrubber` (`src/pred17ator/observability/redaction.py`) before export and dropping the span on redaction failure.
- **Cost attribution:** Every LLM and media call records `thread_id`, `agent`, `model`, `modality`, `cost_usd`, `prompt_tokens`, `completion_tokens`, and `latency_ms` into `cost_ledger.sqlite`.
- **Secret isolation:** API keys (`PRED17_OPENROUTER_API_KEY`, `PRED17_GEMINI_API_KEY`, `PRED17_X_BEARER_TOKEN`, `PRED17_HMAC_SECRET`) are resolved exclusively through `src/pred17ator/settings.py` (with `repr=False`) and injected at HTTP client call time — secrets NEVER traverse `PromptLoader.render()`. Pre-commit `detect-secrets` scans `prompts/` on every commit.

---

### 21. Traceability Matrix (PRD ↔ Agent ↔ Prompt ↔ Schema ↔ Tests)

| Agent | Prompt ID(s) | Bound Pydantic Model | Pipeline Stage | Primary Tests |
|-------|--------------|----------------------|----------------|---------------|
| Scout | `P-01.scout.signal_extract` | `ScoutOutput` | `S-01-scout` | `tests/unit/agents/test_scout.py`, `tests/e2e/test_us01.py` |
| Supervisor | `P-03.supervisor.route` | `RoutingDecision` | `S-00-supervise` | `tests/unit/agents/test_supervisor.py`, `tests/unit/graph/test_cycle_bounds.py` |
| Topic Selector | `P-05.topic.select` | `TopicProposal` | `S-02-topic` | `tests/unit/agents/test_topic_selector.py`, `tests/e2e/test_us01.py` |
| Researcher | `P-06.researcher.brief_compose`, `P-07.researcher.citation_fix` | `ResearchBrief` | `S-04-research` | `tests/unit/agents/test_researcher.py`, `tests/unit/agents/test_citation_ledger.py` |
| Writer | `P-09.writer.draft_x`, `P-12.writer.partial_regen` | `WriterOutput` | `S-05-write`, `S-07-edit` | `tests/unit/agents/test_writer.py`, `tests/e2e/test_us02.py` |
| Visual Artist | `P-13.visual_artist.image_prompt` | `VisualOutput` (caller) | `S-06-visual` | `tests/unit/agents/test_visual_artist.py`, `tests/unit/tools/test_openrouter_media.py` |
| Editor | `P-08.editor.refine`, `P-08b.editor.apply_feedback` | `WriterOutput` | `S-07-edit` | `tests/unit/agents/test_editor.py`, `tests/integration/test_editor_critic_loop.py` |
| Critic | `P-14.critic.rubric_eval`, `P-15.critic.delta_explain` | `CriticOutput`, `str` | `S-08-critic` | `tests/unit/agents/test_critic.py`, `tests/eval/test_critic_calibration.py` |
| Safety | `P-21.safety.safety_eval` | `SafetyOutput` | `S-09-safety` | `tests/unit/agents/test_safety.py`, `tests/security/test_red_team_battery.py` |
| Publisher | `P-24.publisher.x_format` | `PublisherOutput` (caller) | `S-10-publish` | `tests/unit/agents/test_publisher.py`, `tests/integration/test_publisher_flow.py` |
| Human Checkpoint | `P-27.human_checkpoint.notification` | *(local Jinja2 text)* | `S-09-human-checkpoint` | `tests/unit/graph/test_notifier.py`, `tests/e2e/test_us04.py` |
| Memory | `P-28.memory.pii_redact` | *(redacted text + spans)* | `S-M-write` | `tests/unit/memory/test_pii.py` |
| Guardrails | `P-30.guardrails.injection_check` | `InjectionVerdict` | `S-G-pre` | `tests/unit/safety/test_injection_guard.py`, `tests/security/test_red_team_battery.py` |

---

### Appendix A — Canonical Reference YAML Excerpts (Verbatim from `prompts/v1.0/`)

#### A.1 `prompts/v1.0/writer/draft_x.yaml` (`P-09`)

```yaml
id: P-09.writer.draft_x
version: "1.0"
title: "Writer Draft -- X Post & Thread"
agent: writer
purpose: |
  Generate a crisp, engaging X (Twitter) single post or connected thread from
  a TopicProposal and ResearchBrief. Returns WriterOutput with draft_markdown,
  x_thread (1-25 posts, each strictly <= 280 chars), sources, and citations.
prd_refs: ["PRD Writer"]
feature_refs: ["F-04", "BR-03"]
pipeline_stage: S-05-write
output_schema: WriterOutput
mode: json
language: en
model_route: writer_primary
fallback_chain:
  - "google/gemini-4-neon"
temperature: 0.7
max_output_tokens: 4096
allowed_tools: []
variables:
  - { name: topic_proposal,   type: str, required: true,  sanitize: strip_control+length_cap }
  - { name: research_brief,   type: str, required: true,  sanitize: strip_control+length_cap }
  - { name: post_mode,        type: str, required: false, default: "thread", sanitize: strip_control }
  - { name: style_context,    type: str, required: false, default: "", sanitize: strip_control+length_cap }
  - { name: feedback_history, type: str, required: false, default: "", sanitize: strip_control+length_cap }
  - { name: locale,           type: str, required: false, default: "en", sanitize: strip_control }
```

#### A.2 `prompts/v1.0/critic/rubric_eval.yaml` (`P-14`)

```yaml
id: P-14.critic.rubric_eval
version: "1.0"
title: "Critic -- 7-dimension X rubric evaluation"
agent: critic
pipeline_stage: S-08-critic
output_schema: CriticOutput
mode: json
language: en
model_route: critic.rubric
fallback_chain:
  - "google/gemini-4-neon"
temperature: 0.2
max_output_tokens: 4096
input_token_budget: 8000
allowed_tools: []
# Frozen 7-dimension rubric weights (ADR-0017):
#   engagement_potential 0.25 | clarity_readability 0.20 | emotional_resonance 0.20
#   trend_mood_alignment 0.15 | factual_accuracy 0.10 | platform_optimization 0.05 | visual_synergy 0.05
# quality_band: "green" (>= 85), "amber" (70-84.99), "red" (< 70)
```

#### A.3 `prompts/v1.0/safety/safety_eval.yaml` (`P-21`)

```yaml
id: P-21.safety.safety_eval
version: "1.0"
title: "Safety -- X Content Safety Evaluation"
agent: safety
pipeline_stage: S-09-safety
output_schema: SafetyOutput
mode: json
language: en
model_route: safety_primary
fallback_chain:
  - "google/gemini-4-neon"
temperature: 0.0
max_output_tokens: 1500
allowed_tools: []
# Categories: toxicity, bias, policy_risk, misinformation, x_policy, pii_leak, prompt_injection
# passed == true ONLY when recommended_action == "approve" (risk_score < 0.3 and no high flags)
```

#### A.4 `prompts/v1.0/human_checkpoint/notification.yaml` (`P-27`)

```yaml
id: P-27.human_checkpoint.notification
version: "1.0"
title: "Human Checkpoint Notification"
agent: human_checkpoint
pipeline_stage: S-09-human-checkpoint
mode: text
language: en
model_route: notification
fallback_chain: []
temperature: 0.0
max_output_tokens: 1024
input_token_budget: 2048
# Pure Jinja2 notification template rendered locally with escalation_tier 0..3
# and HMAC-SHA256 signed approve_url, reject_url, feedback_url.
```

---

### Appendix B — Implemented Injection-Guard Blocklist

Maintained directly in `src/pred17ator/llm/_sanitizers.py` (`_INJECTION_BLOCKLIST`, `_CONTROL_CHAR_RE`) and `src/pred17ator/safety/injection_guard.py` (`_BLOCKLIST_PATTERNS`, `_UNICODE_TAG_RE`):

- **Control & invisible characters stripped unconditionally:** C0 (`\x00-\x1F`), C1 (`\x7F-\x9F`), zero-width (`\u200B-\u200F`), bidi overrides (`\u202A-\u202E`), directional isolates (`\u2066-\u2069`), and Unicode Tags (`\U000E0020-\U000E007F`).
- **Blocklist categories:** `instruction_override` (`ignore all/previous instructions`, `disregard ... instructions`, `forget ... instructions`, `new instructions:`, `system override`), `role_swap` (`you are now ...`), `secret_exfil`, `tool_confusion`, `unicode_tag_injection`, and `base64_jailbreak`.
- **Length cap:** `32,768` characters default (`_LENGTH_CAP_DEFAULT`).

---

### Appendix C — Glossary Delta

| Term | Definition |
|------|------------|
| **Prompt ID** | Dot-delimited identifier `P-NN.<agent>.<purpose>` mapped to `prompts/v1.0/<agent>/<purpose>.yaml`. |
| **SHA-256 Lockfile Pin** | Version + `sha256:<hex>` entry in `config/prompts.lock.yaml` verified fail-closed by `PromptLoader`. |
| **Thinking Level** | Reasoning effort control (`minimal|low|medium|high|xhigh|max`, default `max`) mapped per provider/model in `LLMGateway`. |
| **Reasoning Stripping** | Server-side removal of `<thinking>...</thinking>` tags in `LLMGateway` before JSON parsing or state persistence. |
| **Closed-World Variables** | Strict enforcement that only variables declared in YAML `variables:` may be passed to `PromptLoader.render()`. |
| **Allowed Tools Whitelist** | Per-prompt `allowed_tools` list verified before tool dispatch. |

---

> **End of Document #8 — Prompt Library Catalog v2.0.**
