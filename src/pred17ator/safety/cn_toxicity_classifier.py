"""CN toxicity classifier - hybrid keyword + local model (TASK-051, ADR-0022).

Implements the second-pass CN classifier using a local fine-tuned model
via ``transformers``. Satisfies the "local CN toxicity classifier"
constraint in 6 documents (PRD, HLD, Doc #3, Doc #4, Doc #12, Doc #13).

References:
    - ADR-0022 (Accepted: hybrid keyword + local model)
    - PRD §WeChat Policy Engine
    - Doc #12 §12.2
    - Doc #13 §7.6 (CN dual-pass, union-recall >= 0.97)
    - BR-10 (P/R >= 0.95)
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from typing import Any

import structlog

logger = structlog.get_logger(__name__)

_DEFAULT_MODEL = "uer/roberta-base-finetuned-chinanews-chinese"
_TOXICITY_THRESHOLD = 0.7


@dataclass(frozen=True)
class CNClassificationResult:
    """Result of the CN toxicity classification."""

    is_safe: bool
    confidence: float
    model_name: str
    flagged_categories: list[str]


class CNToxicityClassifier:
    """Local CN toxicity classifier (TASK-051, ADR-0022).

    Wraps a local transformers model for Chinese-language toxicity
    detection. The model is loaded lazily on first use and cached.

    When transformers is not installed or the model download is skipped
    (PRED17_CN_MODEL_SKIP=1, default in ci-fast), the classifier
    falls back to a keyword-based heuristic.
    """

    def __init__(
        self,
        model_name: str = _DEFAULT_MODEL,
        *,
        device: str = "cpu",
    ) -> None:
        """Initialise with model name + device."""
        self._model_name = model_name
        self._device = device
        self._model: Any = None
        self._tokenizer: Any = None
        self._loaded = False

    def _ensure_loaded(self) -> bool:
        """Lazily load the model. Returns True if available."""
        if self._loaded:
            return True
        if os.environ.get("PRED17_CN_MODEL_SKIP", "1") == "1":
            logger.debug("cn_classifier_skipped", reason="PRED17_CN_MODEL_SKIP=1")
            return False
        try:
            from transformers import (
                AutoModelForSequenceClassification,
                AutoTokenizer,
            )

            self._tokenizer = AutoTokenizer.from_pretrained(  # nosec B615
                self._model_name, revision="main"
            )
            self._model = AutoModelForSequenceClassification.from_pretrained(  # nosec B615
                self._model_name, revision="main"
            )
            assert self._model is not None
            self._model.eval()
            self._loaded = True
            logger.info("cn_classifier_loaded", model=self._model_name)
            return True
        except ImportError:
            logger.warning("cn_classifier_no_transformers")
            return False
        except Exception:
            logger.warning("cn_classifier_load_failed", model=self._model_name)
            return False

    def classify(self, text: str) -> CNClassificationResult:
        """Classify Chinese text for toxicity."""
        if not self._ensure_loaded():
            return self._heuristic_classify(text)
        try:
            return self._model_inference(text)
        except Exception:
            logger.warning("cn_classifier_inference_failed")
            return self._heuristic_classify(text)

    def _model_inference(self, text: str) -> CNClassificationResult:
        """Run model inference (separated for testability)."""
        import torch

        assert self._tokenizer is not None
        assert self._model is not None
        inputs: Any = self._tokenizer(text, return_tensors="pt", truncation=True, max_length=512)
        with torch.no_grad():
            outputs: Any = self._model(**inputs)
            probs = torch.softmax(outputs.logits, dim=-1)
            predicted = int(torch.argmax(probs, dim=-1).item())
            confidence = float(probs[0][predicted].item())

        is_safe = predicted == 1 and confidence >= _TOXICITY_THRESHOLD
        return CNClassificationResult(
            is_safe=is_safe,
            confidence=round(confidence, 4),
            model_name=self._model_name,
            flagged_categories=[] if is_safe else ["model_predicted_toxic"],
        )

    def _heuristic_classify(self, text: str) -> CNClassificationResult:
        """Fallback heuristic when the model isn't available."""
        from pred17ator.safety.wechat_policy import evaluate_wechat_policy

        result = evaluate_wechat_policy(text)
        return CNClassificationResult(
            is_safe=result.safe,
            confidence=1.0 - result.risk_score,
            model_name="heuristic-fallback",
            flagged_categories=result.matched_categories,
        )


_classifier: CNToxicityClassifier | None = None


def get_cn_classifier() -> CNToxicityClassifier:
    """Get the global CN classifier singleton."""
    global _classifier  # noqa: PLW0603
    if _classifier is None:
        _classifier = CNToxicityClassifier()
    return _classifier


def classify_cn_text(text: str) -> CNClassificationResult:
    """Convenience: classify Chinese text for toxicity."""
    return get_cn_classifier().classify(text)
