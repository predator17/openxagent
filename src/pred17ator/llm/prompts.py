"""Prompt loader -- YAML + Jinja2 + structured-output binding.

Loads, validates, caches, and renders prompt YAML files from
``prompts/v1.0/`` with a 7-stage recursive sanitization pipeline and a
fail-closed lockfile design (version + optional SHA-256 hash pin).

References:
    - PRD Section Prompt Strategy
    - Doc #8 sections 3-7, 11
    - ADR-0016
"""

from __future__ import annotations

from datetime import UTC, datetime
import hashlib
from pathlib import Path  # noqa: TC003
from typing import Any

import yaml

from pred17ator.llm._models import (
    MessageSpec,
    PromptFile,
    RenderedPrompt,
    VariableSpec,
)
from pred17ator.llm._registry import (
    _JINJA_ENV,
    PromptNotPinnedError,
    _build_registry,
    _build_schema_map,
    _resolve_prompt_path,
)
from pred17ator.llm._sanitizers import (
    PromptValidationError,
    UnknownSanitiserError,
    sanitise_pipeline,
)

# Re-export models for backward compatibility (Doc #6 R-PRM-05).
__all__ = [
    "MessageSpec",
    "PromptFile",
    "PromptLoader",
    "PromptNotPinnedError",
    "PromptValidationError",
    "RenderedPrompt",
    "UnknownSanitiserError",
    "VariableSpec",
    "sanitise_pipeline",
]


def _sanitise_value(value: Any, sanitize: str | None) -> Any:  # noqa: ANN401
    """Recursively apply ``sanitise_pipeline`` to strings inside str/list/dict."""
    if isinstance(value, str):
        return sanitise_pipeline(value, sanitize)
    if isinstance(value, list):
        return [_sanitise_value(item, sanitize) for item in value]
    if isinstance(value, tuple):
        return tuple(_sanitise_value(item, sanitize) for item in value)
    if isinstance(value, dict):
        return {k: _sanitise_value(v, sanitize) for k, v in value.items()}
    return value


# ---------------------------------------------------------------------------
# PromptLoader
# ---------------------------------------------------------------------------


class PromptLoader:
    """Loads, validates, caches, and renders prompt YAML files.

    Uses a fail-closed lockfile design: every prompt must be pinned in
    ``config/prompts.lock.yaml`` with a matching version (and matching
    SHA-256 hash when ``hashes`` is present in the lockfile).

    Args:
        root: Path to ``prompts/v1.0/`` directory.
        lockfile: Path to ``config/prompts.lock.yaml``.
    """

    def __init__(self, root: Path, lockfile: Path) -> None:
        """Initialise with prompts root and lockfile paths."""
        self._root = root
        self._lockfile = lockfile
        self._cache: dict[str, PromptFile] = {}
        self._locks: dict[str, str] | None = None
        self._hashes: dict[str, str] = {}

    def _load_lockfile(self) -> dict[str, str]:
        """Load and cache the lockfile contents (versions + optional hashes)."""
        if self._locks is None:
            if not self._lockfile.exists():
                raise PromptNotPinnedError(
                    "LOCKFILE",
                    f"Lockfile not found: {self._lockfile}",
                )
            with self._lockfile.open("r", encoding="utf-8") as f:
                data = yaml.safe_load(f)
            if isinstance(data, dict):
                self._locks = dict(data.get("locks") or {})
                self._hashes = dict(data.get("hashes") or {})
            else:
                self._locks = {}
                self._hashes = {}
        return self._locks

    def _check_pin(
        self,
        prompt_id: str,
        version: str,
        *,
        raw_bytes: bytes | None = None,
    ) -> None:
        """Verify prompt is pinned in lockfile with matching version and hash."""
        locks = self._load_lockfile()
        if prompt_id not in locks:
            raise PromptNotPinnedError(prompt_id, "not present in lockfile")
        if locks[prompt_id] != version:
            raise PromptNotPinnedError(
                prompt_id,
                f"version mismatch: lock={locks[prompt_id]}, file={version}",
            )
        expected_hash = self._hashes.get(prompt_id)
        if expected_hash and raw_bytes is not None:
            actual_hash = f"sha256:{hashlib.sha256(raw_bytes).hexdigest()}"
            if actual_hash != expected_hash:
                raise PromptNotPinnedError(
                    prompt_id,
                    f"hash mismatch: lock={expected_hash}, file={actual_hash}",
                )

    def load(self, prompt_id: str) -> PromptFile:
        """Load a prompt by ID, checking lockfile pin and caching.

        Args:
            prompt_id: Dot-delimited prompt identifier.

        Returns:
            Validated PromptFile instance.

        Raises:
            PromptNotPinnedError: If prompt is not in lockfile or hash drifts.
            PromptValidationError: If YAML is invalid or file not found.
        """
        if prompt_id in self._cache:
            return self._cache[prompt_id]

        path = _resolve_prompt_path(prompt_id, self._root)

        if not path.exists():
            raise PromptValidationError(
                prompt_id,
                f"Prompt file not found: {path}",
            )

        raw_bytes = path.read_bytes()
        try:
            data = yaml.safe_load(raw_bytes.decode("utf-8"))
        except yaml.YAMLError as exc:
            raise PromptValidationError(
                prompt_id,
                f"Invalid YAML: {exc}",
            ) from exc

        if not isinstance(data, dict):
            raise PromptValidationError(
                prompt_id,
                "YAML root must be a mapping",
            )

        pf = PromptFile.model_validate(data)

        # Verify lockfile version and SHA-256 hash pin
        self._check_pin(prompt_id, pf.version, raw_bytes=raw_bytes)

        self._cache[prompt_id] = pf
        return pf

    def render(  # noqa: PLR0912
        self,
        prompt_id: str,
        tools: list[str] | None = None,
        **vars_: Any,  # noqa: ANN401
    ) -> RenderedPrompt:
        """Load, validate variables, recursively sanitise, and render a prompt.

        Args:
            prompt_id: Dot-delimited prompt identifier.
            tools: Optional list of tool names to validate against
                the prompt's ``allowed_tools`` whitelist.
            **vars_: Variable values for Jinja2 rendering.

        Returns:
            RenderedPrompt with interpolated messages and bound model.

        Raises:
            PromptValidationError: On variable, schema, or tools errors.
            PromptNotPinnedError: If prompt is not pinned.
            UnknownSanitiserError: On invalid sanitiser names.
        """
        pf = self.load(prompt_id)

        # Closed-world variable enforcement
        declared_names = {v.name for v in pf.variables}
        provided_names = set(vars_.keys())

        extra = provided_names - declared_names
        if extra:
            raise PromptValidationError(
                prompt_id,
                f"Undeclared variables: {extra}",
            )

        required_names = {v.name for v in pf.variables if v.required}
        missing_required = required_names - set(vars_.keys())
        if missing_required:
            raise PromptValidationError(
                prompt_id,
                f"Missing required variables: {missing_required}",
            )

        # allowed_tools whitelist enforcement (AC4)
        if pf.allowed_tools and tools is not None:
            disallowed = set(tools) - set(pf.allowed_tools)
            if disallowed:
                raise PromptValidationError(
                    prompt_id,
                    f"Tools not in allowed_tools whitelist: {disallowed}",
                )

        # Build render context with defaults and recursive sanitization
        context: dict[str, Any] = {}
        for var in pf.variables:
            if var.name in vars_:
                raw_value = vars_[var.name]
            elif var.default is not None:
                raw_value = var.default
            else:
                raw_value = vars_.get(var.name)

            context[var.name] = _sanitise_value(raw_value, var.sanitize)

        # Output-model binding
        registry = _build_registry()
        schema_map = _build_schema_map()
        bound_model: type[Any] | None = None

        if pf.mode == "json" and pf.output_schema:
            if prompt_id in registry:
                bound_model = registry[prompt_id]
            elif pf.output_schema in schema_map:
                bound_model = schema_map[pf.output_schema]
            else:
                raise PromptValidationError(
                    prompt_id,
                    f"Cannot resolve output_schema {pf.output_schema!r} to a known Pydantic model",
                )
        elif pf.mode == "json" and prompt_id in registry:
            bound_model = registry[prompt_id]

        # Validate output_schema matches bound model name (AC2)
        if (
            bound_model is not None
            and pf.output_schema
            and bound_model.__name__ != pf.output_schema
        ):
            raise PromptValidationError(
                prompt_id,
                f"output_schema mismatch: declared {pf.output_schema!r}"
                f" but resolved model is {bound_model.__name__!r}",
            )

        # Render messages through Jinja2
        rendered_messages: list[MessageSpec] = []
        for msg in pf.messages:
            template = _JINJA_ENV.from_string(msg.content)
            rendered_content = template.render(**context)
            rendered_messages.append(
                MessageSpec(role=msg.role, content=rendered_content),
            )

        return RenderedPrompt(
            prompt_id=pf.id,
            version=pf.version,
            messages=rendered_messages,
            bound_model=bound_model,
            rendered_at=datetime.now(UTC),
            allowed_tools=list(pf.allowed_tools),
        )

    @staticmethod
    def validate_lockfile(lockfile: Path, root: Path) -> list[str]:
        """Verify every pinned prompt file exists.

        Args:
            lockfile: Path to the lockfile.
            root: Path to ``prompts/v1.0/`` directory.

        Returns:
            List of prompt IDs that are pinned but have no corresponding file.
        """
        if not lockfile.exists():
            return []

        with lockfile.open("r", encoding="utf-8") as f:
            data = yaml.safe_load(f)

        locks = data.get("locks", {}) if isinstance(data, dict) else {}
        missing: list[str] = []

        for prompt_id in locks:
            try:
                path = _resolve_prompt_path(prompt_id, root)
                if not path.exists():
                    missing.append(prompt_id)
            except PromptValidationError:
                missing.append(prompt_id)

        return missing
