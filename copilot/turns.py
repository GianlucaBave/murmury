"""Which heard lines belong to the same question.

Whisper gives one line per stretch of speech. A pause inside a long question splits it, so a line that carries on
a question continues it: same card, answer redone on the whole. Anything else is a new line with its own card, and
the line before goes with it as context. Without that, a lively call ends up as
one endless question: 57 lines of 57 in a 14 minute meeting (#246). The window (copilot/app.py) and the real
meetings benchmark (evals/real_calls.py) share this code.
"""

from __future__ import annotations

from dataclasses import dataclass

JOIN_SECONDS = 6.0  # a line this soon after an unfinished one can continue it
QUESTION_SECONDS = 30.0  # one question is never longer than this, however the lines look
CONTEXT_CHARACTERS = 400  # of the line before, kept with a new one
TAIL_WORDS = 10
# Whisper often ends the first half with a question mark and starts the second with a capital: "What would it cost?
# For 50 people?" So a short line that opens like this also carries on a question. Words that usually open a new
# question ("and", "so", "but") are not here. English, Italian and German; other languages use the marks alone.
TAIL_OPENERS = frozenset("""
    for to before after within without with from by per than including excluding if when because until during
    in on at of
    per prima dopo entro senza con da dal dalla di del della a al alla in nel nella su se quando perché fino durante
    für bis vor nach mit ohne von vom zu zum zur bei beim im am an auf wenn weil während pro innerhalb
""".split())


@dataclass(frozen=True)
class Turn:
    text: str  # the whole question so far
    before: str  # what was heard before it, for context
    continued: bool  # the same question as the previous turn, now longer


def unfinished(text: str) -> bool:
    """No full stop, question mark or exclamation mark at the end: the speaker was cut in the middle."""
    end = text.rstrip(" \"'”’»)]")
    return end.endswith(("...", "…")) or not end.endswith((".", "?", "!", "。", "？", "！", "؟", "।"))


def is_tail(text: str) -> bool:
    """Reads like the second half of a question: "For 50 people?", "50 people in two offices?"."""
    words = text.split()
    return 0 < len(words) <= TAIL_WORDS and (words[0].lower() in TAIL_OPENERS or words[0][0].isdigit())


class Turns:
    def __init__(self) -> None:
        self.text = self.before = ""
        self.began = self.last = 0.0  # when the question began, and when its last line's text was ready

    def _continues(self, text: str, started: float, ended: float) -> bool:
        # from the START of the new line: measuring end to end split long second halves
        if not self.text or started - self.last >= JOIN_SECONDS or ended - self.began > QUESTION_SECONDS:
            return False
        return unfinished(self.text) or text[:1].islower() or (  # a new sentence starts with a capital
            (self.text.endswith("?") or text.endswith("?")) and is_tail(text))

    def _context(self) -> str:
        """The end of the line before a new one, from a whole word."""
        said = self.text or self.before
        return said if len(said) <= CONTEXT_CHARACTERS else said[-CONTEXT_CHARACTERS:].split(" ", 1)[-1]

    def peek(self, text: str, started: float, ended: float) -> str:
        """The question as it would read with this line, which may still be growing."""
        return f"{self.text} {text}" if self._continues(text, started, ended) else text

    def add(self, text: str, started: float, ended: float) -> Turn:
        """A finished line: speech began at `started`, its text was ready at `ended`."""
        continued = self._continues(text, started, ended)
        if continued:
            self.text = f"{self.text} {text}"
        else:
            self.text, self.before, self.began = text, self._context(), started
        self.last = ended
        return Turn(self.text, self.before, continued)
