"""From a finished line to what the window shows, with the question check and the live answer in parallel.

The live answer starts at once, while a fast model decides whether the line is a question and whether a
prepared answer covers it. Not a question: the live answer is dropped. Prepared: it is shown at once,
and the live answer replaces it when complete. New question: the live answer streams as it arrives.
"""

from __future__ import annotations

import queue
import re
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass

from .answer import Answer, Prepared, PreparedCopilot


@dataclass(frozen=True)
class Show:
    kind: str  # "prepared", "live-chunk", "live-done", "dropped"
    text: str
    at: float  # time.perf_counter()


# A quoted question can look like a request even to a model that has the
# documents. Only suppress a single, clearly framed utterance. Leave mixed
# requests and unpunctuated speech to the normal question check.
_READING = re.compile(
    r"faq[, :]\s*(?:question|domanda|frage)\s+\d+\s*:"
)
_QUOTED = re.compile(
    r"(?:i (?:am reading|will read)|i'm reading|it says|the (?:next |written )?question"
    r"|sto leggendo|la domanda|ich lese|die (?:geschriebene )?frage)\b"
    r"""[^?]*[\s:,][“"'«„]"""
)
_AUDIO = re.compile(
    r"(?:sorry,? )?(?:can (?:you|everyone) hear me(?: clearly)?|is (?:my microphone working|the audio coming through)"
    r"|mi sentite(?: bene)?|könnt ihr mich hören|hört ihr mich)"
)
_NARRATION = re.compile(
    r"(?:i (?:was|am) (?:saying|explaining|talking)|dicevo|stavo spiegando|ich (?:sagte|erklärte))\b"
)
_RHETORICAL = re.compile(
    r"(?:who (?:wouldn't|would not) (?:want|prefer)|isn't it obvious that"
    r"|chi non vorrebbe|a chi non piacerebbe|wer (?:möchte keine?|hätte nicht gerne))\b"
)


# Only isolate a request after a leading audio check or an explicit expression
# of interest. Keep all qualifiers in the request, including negation and dates.
_MIXED_AUDIO = re.compile(
    _AUDIO.pattern + r"(?:[,?]\s*|\s+)(?:and|e|und)\s+(.+\?)", re.IGNORECASE
)
_INDIRECT = re.compile(
    r"(?:i (?:keep )?wonder|i(?: would|'d) like to (?:know|find out)"
    r"|i(?: am|'m| would be) (?:interested in|curious about)"
    r"|mi chiedo|vorrei sapere|ich frage mich|mich würde interessieren)"
    r"(?:,\s*|\s+)(.+)", re.IGNORECASE
)


def request_focus(line: str) -> str | None:
    """Suggest a topic for the evidence check without forcing a direct answer."""
    text = line.strip().replace("’", "'")
    mixed = _MIXED_AUDIO.fullmatch(text)
    if mixed:
        return line.strip()[mixed.start(1):]
    indirect = _INDIRECT.fullmatch(text)
    if not indirect:
        return None
    topic = line.strip()[indirect.start(1):]
    # A statement of interest can just be small talk. Require an embedded
    # question or a specific noun phrase, rather than a bare personal remark.
    if re.match(r"(?:whether|if|who|what|where|when|why|which|how|the"
                r"|se|chi|che|cosa|dove|quando|come|quanto|quale|perché"
                r"|ob|wer|was|wann|wo|wie|warum|welche)\b", topic, re.IGNORECASE):
        return topic
    return None


def _quiet_non_request(line: str) -> bool:
    text = " ".join(line.casefold().replace("’", "'").split())
    if text.count("?") != 1:
        return False
    question, rest = text.split("?")
    rest = rest.strip()
    if _AUDIO.fullmatch(question.strip()):
        return not rest or bool(_NARRATION.match(rest))
    if re.fullmatch(r"""["'”»“][.!]?""", rest):
        return bool(_QUOTED.match(question))
    if not rest:
        return bool(_READING.match(question) or _RHETORICAL.match(question))
    # An explicit answer immediately after the question, in the same turn.
    return bool(re.match(r"(?:yes|no|sì|ja|nein)[,.!]\s+"
                         r"(?:it|we|they|there|è|si|può|sono|er|sie|es|wir|das)\b", rest))


def respond(copilot: PreparedCopilot, line: str, before: str = "", asked: bool = False) -> Iterator[Show]:
    """`asked`: the person typed the line, or another app asked it (mcp_server ask). It is a question by
    definition, so the check never drops it, even when the call already covered the same topic."""
    quiet = getattr(getattr(copilot, "style", None), "quiet_when_unsure", False)
    if quiet and not asked and _quiet_non_request(line):
        yield Show("dropped", "", time.perf_counter())
        return
    if getattr(copilot, "gatekeeps", False):
        yield from respond_gated(copilot, line, before, asked)
        return
    events: queue.Queue = queue.Queue()
    stop = threading.Event()

    def check() -> None:
        verdict = copilot.classify(line, before)
        events.put(("verdict", "NEW" if verdict is None and asked else verdict))

    def write() -> None:
        question = f"Question asked directly: {line}" if quiet and asked else line
        # Anthropic classifies separately. Hold just a possible SKIP prefix so even
        # a split token cannot open a card before the completed answer arrives.
        pending = ""
        quiet_stream = quiet
        for part in copilot.answer(question):
            if stop.is_set():
                return  # leaving the stream closes the request: no more tokens billed
            if quiet_stream and isinstance(part, str):
                pending += part
                prefix = pending.strip().upper()
                if "SKIP".startswith(prefix) or prefix.startswith("SKIP"):
                    continue
                part, quiet_stream = pending, False
            events.put(("done", part) if isinstance(part, Answer) else ("chunk", part))

    threading.Thread(target=check, daemon=True).start()
    threading.Thread(target=write, daemon=True).start()

    verdict, decided, held = None, False, []
    while True:
        kind, value = events.get()
        if kind == "verdict":
            verdict, decided = value, True
            if verdict is None:
                stop.set()
                yield Show("dropped", "", time.perf_counter())
                return
            if isinstance(verdict, Prepared):
                yield Show("prepared", verdict.answer, time.perf_counter())
            elif held:
                yield Show("live-chunk", "".join(held), time.perf_counter())
                held = []
        elif kind == "chunk":
            if not decided:
                held.append(value)
            elif verdict == "NEW":
                yield Show("live-chunk", value, time.perf_counter())
        elif kind == "done":
            if not decided:  # the answer finished before the check: wait for the verdict
                while (item := events.get())[0] != "verdict":
                    pass
                verdict, decided = item[1], True
                if verdict is None:
                    yield Show("dropped", "", time.perf_counter())
                    return
                if isinstance(verdict, Prepared):
                    yield Show("prepared", verdict.answer, time.perf_counter())
                elif held:
                    yield Show("live-chunk", "".join(held), time.perf_counter())
                    held = []
            if quiet and value.text.strip().upper().startswith("SKIP"):
                if isinstance(verdict, Prepared):
                    yield Show("live-done", verdict.answer, time.perf_counter())
                else:
                    yield Show("dropped", "", time.perf_counter())
                return
            yield Show("live-done", value.text, time.perf_counter())
            return


def respond_gated(copilot, line: str, before: str = "", asked: bool = False) -> Iterator[Show]:
    """For a copilot whose answer itself says SKIP when the line is not a question (Claude Code, OpenAI-compatible
    services, local models). A question asked directly tells the model to answer it, not to judge it."""
    from .claude_code import SKIP

    stream = copilot.answer(line, before, asked=True) if asked else copilot.answer(line, before)
    held = ""
    for part in stream:
        if isinstance(part, Answer):
            if part.text.strip().upper().startswith(SKIP):
                yield Show("dropped", "", time.perf_counter())
            else:
                if held:
                    yield Show("live-chunk", held, time.perf_counter())
                yield Show("live-done", part.text, time.perf_counter())
            return
        if held is not None:
            held += part
            if len(held.strip()) < len(SKIP):
                continue
            if held.strip().upper().startswith(SKIP):
                stream.close()  # closes the process: no more tokens
                yield Show("dropped", "", time.perf_counter())
                return
            yield Show("live-chunk", held, time.perf_counter())
            held = None
        else:
            yield Show("live-chunk", part, time.perf_counter())
