"""Local typed question decisions for Ollama and LM Studio answer providers.

Laya-MLX is imported lazily so other platforms and unit tests do not load MLX
or download model weights.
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


class LayaDecisionModel:
    """Lazy, in-process Laya-MLX adapter."""

    def __init__(
        self,
        model_id: str = MODEL_ID,
        loader=None,
        threshold: float = DEFAULT_THRESHOLD,
    ):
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
                    raise RuntimeError(
                        "Install laya-mlx separately after its dependency is approved"
                    ) from exc
                self._model = laya_mlx.load(self.model_id)
        return self._model

    @staticmethod
    def _true_probability(result: Any) -> float:
        """Read the documented Laya-MLX answers[qid].noul result field."""
        try:
            answer = result["answers"][QUESTION_ID]
            if answer["type"] != "noul":
                raise ValueError("Laya returned an answer with an unexpected type")
            probability = float(answer["noul"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Laya returned an invalid noul answer") from exc
        if not 0.0 <= probability <= 1.0:
            raise ValueError("Laya returned a probability outside [0, 1]")
        return probability

    def predict(self, line: str, before: str = "") -> Decision:
        state = f"Previous line: {before}\nLast line: {line}" if before else line
        result = self._load().predict(
            state,
            {QUESTION_ID: {"type": "noul", "instructions": QUESTION_INSTRUCTIONS}},
        )
        probability = self._true_probability(result)
        return Decision(probability >= 0.5, probability)

    def should_skip(self, line: str, before: str = "") -> bool:
        """Skip only when the model confidently predicts that the line is not a question."""
        decision = self.predict(line, before)
        return decision.probability <= (1.0 - self.threshold)
