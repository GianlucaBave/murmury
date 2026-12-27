"""Which heard lines belong to the same question.

Whisper gives one line per stretch of speech. A pause inside a long question splits it, so a line that starts
soon after the previous one continues the same question: same card, answer redone on the whole. The window
(copilot/app.py) and the real meetings benchmark (evals/real_calls.py) share this code.
"""

from __future__ import annotations

from dataclasses import dataclass

JOIN_SECONDS = 6.0  # a line this soon after the last one continues the same question


@dataclass(frozen=True)
class Turn:
    text: str  # the whole question so far
    before: str  # what was heard before it, for context
    continued: bool  # the same question as the previous turn, now longer


class Turns:
    def __init__(self) -> None:
        self.text = self.before = ""
        self.last = 0.0  # when the last line's text was ready

    def _continues(self, text: str, started: float) -> bool:
        # from the START of the new line: measuring end to end split long second halves
        return bool(self.text) and started - self.last < JOIN_SECONDS

    def peek(self, text: str, started: float) -> str:
        """The question as it would read with this line, which may still be growing."""
        return f"{self.text} {text}".strip() if self._continues(text, started) else text

    def add(self, text: str, started: float, ended: float) -> Turn:
        """A finished line: speech began at `started`, its text was ready at `ended`."""
        continued = self._continues(text, started)
        if continued:
            self.text = f"{self.text} {text}".strip()
        else:
            self.text, self.before = text, self.text or self.before
        self.last = ended
        return Turn(self.text, self.before, continued)
