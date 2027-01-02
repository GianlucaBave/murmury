"""From a finished line to what the window shows, with the question check and the live answer in parallel.

The live answer starts at once, while a fast model decides whether the line is a question and whether a
prepared answer covers it. Not a question: the live answer is dropped. Prepared: it is shown at once,
and the live answer replaces it when complete. New question: the live answer streams as it arrives.
"""

from __future__ import annotations

import queue
import threading
import time
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass

from .answer import Answer, Prepared, PreparedCopilot


@dataclass(frozen=True)
class Show:
    kind: str  # "prepared", "live-chunk", "live-done", "dropped"
    text: str
    at: float  # time.perf_counter()


def respond(copilot: PreparedCopilot, line: str, before: str = "", asked: bool = False) -> Iterator[Show]:
    """`asked`: the person typed the line, or another app asked it (mcp_server ask). It is a question by
    definition, so the check never drops it, even when the call already covered the same topic."""
    if getattr(copilot, "gatekeeps", False):
        yield from respond_gated(copilot, line, before, asked)
        return
    events: queue.Queue = queue.Queue()
    stop = threading.Event()

    def check() -> None:
        verdict = copilot.classify(line, before)
        events.put(("verdict", "NEW" if verdict is None and asked else verdict))

    def write() -> None:
        for part in copilot.answer(line):
            if stop.is_set():
                return  # leaving the stream closes the request: no more tokens billed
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
            yield Show("live-done", value.text, time.perf_counter())
            return


def _is_skip_boundary(char: str) -> bool:
    """True for whitespace or any Unicode punctuation character following SKIP."""
    return char.isspace() or unicodedata.category(char).startswith("P")


def _is_skip_verdict(text: str, skip: str, asked: bool = False) -> bool:
    """True when a completed gated reply is a SKIP verdict.

    When asked=False, drop when the first word is SKIP in capitals followed by
    end-of-text, whitespace, or punctuation (catching explanations such as
    "SKIP (small talk)" and "SKIP: not a question"), and also drop a bare
    case-insensitive "skip" / "Skip" with nothing after it.
    When asked=True, drop only an exact literal SKIP.
    """
    stripped = text.strip()
    if asked:
        return stripped == skip
    if not stripped:
        return False
    if len(stripped) < len(skip):
        return False
    head, tail = stripped[:len(skip)], stripped[len(skip):]
    if head == skip:
        return not tail or _is_skip_boundary(tail[0])
    return head.upper() == skip and not tail


def _skip_prefix_state(text: str, skip: str, asked: bool = False) -> str:
    """Classify buffered text from a gated stream as 'hold', 'skip', or 'answer'."""
    stripped = text.lstrip()
    if not stripped:
        return "hold"
    if asked:
        if len(stripped) < len(skip):
            return "hold" if skip.startswith(stripped) else "answer"
        if not stripped.startswith(skip):
            return "answer"
        tail = stripped[len(skip):]
        return "hold" if not tail.strip() else "answer"

    if len(stripped) < len(skip):
        return "hold" if skip.startswith(stripped.upper()) else "answer"
    head, tail = stripped[:len(skip)], stripped[len(skip):]
    if head == skip:
        if not tail:
            return "hold"
        return "skip" if _is_skip_boundary(tail[0]) else "answer"
    if head.upper() == skip:
        return "hold" if not tail.strip() else "answer"
    return "answer"


def respond_gated(copilot, line: str, before: str = "", asked: bool = False) -> Iterator[Show]:
    """For a copilot whose answer itself says SKIP when the line is not a question (Claude Code, OpenAI-compatible
    services, local models). A question asked directly tells the model to answer it, not to judge it."""
    from .claude_code import SKIP

    stream = copilot.answer(line, before, asked=True) if asked else copilot.answer(line, before)
    held: str | None = ""
    for part in stream:
        if isinstance(part, Answer):
            if _is_skip_verdict(part.text, SKIP, asked=asked):
                yield Show("dropped", "", time.perf_counter())
            else:
                if held:
                    yield Show("live-chunk", held, time.perf_counter())
                yield Show("live-done", part.text, time.perf_counter())
            return
        if held is not None:
            held += part
            state = _skip_prefix_state(held, SKIP, asked=asked)
            if state == "hold":
                continue
            if state == "skip":
                stream.close()  # closes the process: no more tokens
                yield Show("dropped", "", time.perf_counter())
                return
            yield Show("live-chunk", held, time.perf_counter())
            held = None
        else:
            yield Show("live-chunk", part, time.perf_counter())

    if held:
        if _is_skip_verdict(held, SKIP, asked=asked):
            yield Show("dropped", "", time.perf_counter())
        else:
            yield Show("live-chunk", held, time.perf_counter())
