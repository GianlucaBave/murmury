"""Local typed question decisions for Ollama and LM Studio answer providers.

The optional Laya-MLX dependency is imported lazily so non-Apple-Silicon installs and
unit tests do not download model weights or load MLX.
"""
from __future__ import annotations

from dataclasses import dataclass
import platform
import sys
from typing import Any

MODEL_ID = "aac6fef/laya-mlx"
DEFAULT_THRESHOLD = 0.80
QUESTION_ID = "is_question"
QUESTION_INSTRUCTIONS = (
    "Does the last line ask the user for information, an answer, an explanation, "
    "a decision, or an action? Treat indirect requests and follow-up questions as yes. "
    "Treat greetings, thanks, acknowledgements, rhetorical remarks, and statements "
    "that do not request a response as no."
)


@dataclass(frozen=True)
class Decision:
    is_question: bool
    probability: float

    @property
    def should_answer(self) -> bool:
        # Fail open on uncertainty: only confidently irrelevant lines are skipped.
        return self.is_question or self.probability < DEFAULT_THRESHOLD


class LayaDecisionModel:
    """Lazy, in-process Laya-MLX adapter."""

    def __init__(self, model_id: str = MODEL_ID, loader=None, threshold: float = DEFAULT_THRESHOLD):
        if not 0.5 <= threshold < 1.0:
            raise ValueError("decision threshold must be between 0.5 and 1.0")
        self.model_id = model_id
        self.threshold = threshold
        self._loader = loader
        self._model = None

    def _load(self):
        if self._model is None:
            if sys.platform != "darwin" or platform.machine() != "arm64":
                raise RuntimeError("Laya-MLX requires macOS on Apple Silicon")
            if self._loader:
                self._model = self._loader(self.model_id)
            else:
                try:
                    import laya_mlx
                except ImportError as exc:
                    raise RuntimeError("Install the optional decision dependency: uv sync --extra decision") from exc
                self._model = laya_mlx.load(self.model_id)
        return self._model

    @staticmethod
    def _true_probability(result: Any) -> float:
        """Accept the documented Laya result and small version-to-version schema variations."""
        answer = result
        if isinstance(answer, dict) and "answers" in answer:
            answer = answer["answers"]
        if isinstance(answer, dict) and QUESTION_ID in answer:
            answer = answer[QUESTION_ID]
        if isinstance(answer, dict):
            for key in ("p_true", "probability_true", "true_probability", "probability"):
                if key in answer:
                    value = answer[key]
                    if isinstance(value, dict):
                        value = value.get("true", value.get("yes"))
                    if value is not None:
                        probability = float(value)
                        if 0 <= probability <= 1:
                            return probability
            for key in ("probabilities", "probs", "scores"):
                values = answer.get(key)
                if isinstance(values, dict):
                    for label in ("true", "yes", "YES"):
                        if label in values:
                            return float(values[label])
            if "choice" in answer:
                choice = str(answer["choice"]).lower()
                confidence = float(answer.get("confidence", 1.0))
                return confidence if choice in {"yes", "true"} else 1.0 - confidence
        raise ValueError("Laya returned no usable yes/no probability")

    def predict(self, line: str, before: str = "") -> Decision:
        state = f"Previous line: {before}\nLast line: {line}" if before else line
        result = self._load().predict(state, {
            QUESTION_ID: {"type": "noul", "instructions": QUESTION_INSTRUCTIONS}
        })
        probability = self._true_probability(result)
        if not 0 <= probability <= 1:
            raise ValueError("Laya returned a probability outside [0, 1]")
        return Decision(probability >= 0.5, probability)

    def should_skip(self, line: str, before: str = "") -> bool:
        decision = self.predict(line, before)
        return not decision.is_question and decision.probability <= (1.0 - self.threshold)
