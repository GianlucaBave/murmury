"""Live listening: audio from the audiotap helper, cut into utterances, transcribed on this Mac.

An utterance ends after a short silence; each finished utterance is transcribed with the local
Whisper model and yielded with who spoke ("them" for the Mac's audio output, "me" for the mic).
Nothing is written to disk.
"""

from __future__ import annotations

import math
import time
from collections.abc import Iterator
from dataclasses import dataclass

import numpy as np

from .stt import transcribe

from .audio import AUDIOTAP, FRAME, SAMPLE_RATE, AudioHelperError, open_source  # noqa: F401 (re-exported)


@dataclass(frozen=True)
class Utterance:
    speaker: str  # "them" or "me"
    text: str
    seconds: float  # length of the speech
    latency: float  # from end of speech to text ready


class Segmenter:
    """Energy-based cut: speech starts above `threshold`, ends after `silence_ms` below it."""

    def __init__(self, threshold: float = 0.008, silence_ms: int = 700, max_seconds: float = 20.0,
                 min_seconds: float = 0.6):
        self.threshold = threshold
        self.silence_frames = silence_ms // 30
        self.max_frames = int(max_seconds * 1000 / 30)
        self.min_frames = int(min_seconds * 1000 / 30)
        self.frames: list[np.ndarray] = []
        self.quiet = 0
        self.pending = np.zeros(0, dtype=np.float32)

    def feed(self, samples: np.ndarray) -> Iterator[np.ndarray]:
        self.pending = np.concatenate([self.pending, samples])
        while len(self.pending) >= FRAME:
            frame, self.pending = self.pending[:FRAME], self.pending[FRAME:]
            loud = float(np.sqrt(np.mean(frame * frame))) > self.threshold
            if self.frames or loud:
                self.frames.append(frame)
                self.quiet = 0 if loud else self.quiet + 1
            if self.frames and (self.quiet >= self.silence_frames or len(self.frames) >= self.max_frames):
                speech = self.frames[: len(self.frames) - self.quiet] if self.quiet else self.frames
                self.frames, self.quiet = [], 0
                if len(speech) >= self.min_frames:
                    yield np.concatenate(speech)


def warm_up() -> None:
    """Load the model before the call, so the first question does not wait for it."""
    transcribe(np.zeros(SAMPLE_RATE, dtype=np.float32))


def listen(source: str = "system", segmenter: Segmenter | None = None, vocabulary: str = "") -> Iterator[Utterance]:
    """Yield finished utterances from one audio source until the helper stops."""
    speaker = "them" if source == "system" else "me"
    segmenter = segmenter or Segmenter()
    warm_up()
    with open_source(source, chunk_frames=10) as stream:  # ~300 ms per read
        for chunk in stream:
            for speech in segmenter.feed(chunk):
                ended = time.perf_counter()
                text = transcribe(speech, vocabulary)
                if text:
                    yield Utterance(speaker, text, len(speech) / SAMPLE_RATE, time.perf_counter() - ended)


if __name__ == "__main__":
    import sys

    for u in listen(sys.argv[1] if len(sys.argv) > 1 else "system"):
        print(f"[{u.speaker}] ({u.seconds:.1f}s audio, text in {u.latency:.2f}s) {u.text}", flush=True)


# ── streaming: transcribe while the person is still speaking ─────────────────────────────────

@dataclass(frozen=True)
class Event:
    kind: str  # "partial" while speaking, "final" when the utterance ends
    speaker: str
    text: str
    at: float  # time.perf_counter() when the text was ready
    fast: bool = False  # final taken from the last partial, with no extra transcription
    started: float = 0.0  # time.perf_counter() when this utterance's speech began


class LineCutter:
    """Cuts 30 ms frames into lines: a line starts above `threshold` and ends after `silence_ms` below it.

    With noise in the room, or someone who never pauses, that silence may not come for minutes. A line of
    `max_seconds` is cut anyway, at the quietest point of its last third, and what follows starts the next line."""

    def __init__(self, threshold: float = 0.008, silence_ms: int = 400, max_seconds: float = 15.0,
                 min_seconds: float = 0.6):
        self.threshold = threshold
        self.max_frames = round(max_seconds * SAMPLE_RATE / FRAME)
        self.rest_frames = math.ceil(min_seconds * SAMPLE_RATE / FRAME)  # a shorter rest would be thrown away
        self.silence_frames = max(1, silence_ms // 30)
        self.frames: list[np.ndarray] = []
        self.quiet = 0  # frames below the threshold at the end of the line
        self.after = 0  # frames fed since the end of the line that just ended: they are not in its audio

    @property
    def samples(self) -> int:
        """Length of the speech so far, without the silence after it."""
        return max(0, len(self.frames) - self.quiet) * FRAME

    def audio(self) -> np.ndarray:
        return np.concatenate(self.frames)[:self.samples] if self.frames else np.zeros(0, dtype=np.float32)

    def feed(self, frame: np.ndarray) -> np.ndarray | None:
        """The finished line's audio when this frame ends one."""
        loud = float(np.sqrt(np.mean(frame * frame))) > self.threshold
        if self.frames or loud:
            self.frames.append(frame)
            self.quiet = 0 if loud else self.quiet + 1
        if self.frames and self.quiet >= self.silence_frames:
            line = self.audio()
            self.frames, self.quiet, self.after = [], 0, self.quiet
            return line
        if len(self.frames) >= self.max_frames:
            cut = self._quietest()
            line, self.frames = np.concatenate(self.frames[:cut]), self.frames[cut:]
            self.after = len(self.frames)
            self.quiet = min(self.quiet, self.after)
            return line
        return None

    def _quietest(self) -> int:
        """Where to cut a line that does not end: the middle of the quietest 150 ms of its last third."""
        first, last = len(self.frames) * 2 // 3, len(self.frames) - self.rest_frames
        power = np.array([float(np.mean(f * f)) for f in self.frames[first:last]])
        return first + int(np.argmin(np.convolve(power, np.ones(5), "valid"))) + 2


class StreamingTranscriber:
    """Partial transcripts while someone speaks; the final one as soon as they stop.

    While an utterance grows, the audio so far is transcribed in the background every
    `partial_every` seconds. When the speaker stops, if the last partial already covers all but
    `fast_margin` seconds of the speech, it becomes the final text at once; otherwise the whole
    utterance is transcribed one more time.
    """

    def __init__(self, source: str = "system", vocabulary: str = "", threshold: float = 0.008,
                 silence_ms: int = 400, partial_every: float = 0.6, fast_margin: float = 0.2,
                 min_seconds: float = 0.6, max_seconds: float = 15.0):
        from concurrent.futures import ThreadPoolExecutor

        self.source, self.vocabulary = source, vocabulary
        self.threshold, self.silence_ms = threshold, silence_ms
        self.min_seconds, self.max_seconds = min_seconds, max_seconds
        self.speaker = "them" if source == "system" else "me"
        self.partial_every = int(partial_every * SAMPLE_RATE)
        self.fast_margin = int(fast_margin * SAMPLE_RATE)
        self.min_samples = int(min_seconds * SAMPLE_RATE)
        self.pool = ThreadPoolExecutor(max_workers=1)  # one model, one worker

    def cutter(self) -> LineCutter:
        return LineCutter(self.threshold, self.silence_ms, self.max_seconds, self.min_seconds)

    def events(self, on_ready=None, on_restart=None) -> Iterator[Event]:
        """`on_ready()` once the model is loaded and audio flows; `on_restart(reason)` if the helper stops
        and is started again. The helper is restarted until the caller stops iterating."""
        from . import audio
        self.pool.submit(warm_up).result()
        while True:
            yield from self._run(on_ready)
            if audio.QUITTING.is_set():  # the app is quitting: the helper was stopped on purpose
                return
            if on_restart:
                on_restart("audio capture stopped; restarting")
            time.sleep(1.0)

    def _run(self, on_ready=None) -> Iterator[Event]:
        cutter = self.cutter()
        pending = np.zeros(0, dtype=np.float32)
        job = None
        job_covers = 0
        last_partial = ("", 0)  # text, samples covered
        next_partial = self.partial_every
        started = following = 0.0  # when this line's speech began, and the next one's after a cut in the middle
        with open_source(self.source, chunk_frames=3) as stream:  # ~90 ms per read
            if on_ready:
                on_ready()
            for chunk in stream:
                pending = np.concatenate([pending, chunk])
                line = None  # the audio of a line that just ended
                while len(pending) >= FRAME and line is None:
                    frame, pending = pending[:FRAME], pending[FRAME:]
                    idle = not cutter.frames
                    line = cutter.feed(frame)
                    if idle and cutter.frames:
                        started = time.perf_counter()
                    if line is not None and cutter.frames:
                        following = time.perf_counter() - len(cutter.frames) * FRAME / SAMPLE_RATE
                ended = line is not None
                # a finished background partial
                if job is not None and job.done():
                    last_partial = (job.result(), job_covers)
                    job = None
                    if last_partial[0] and not ended:
                        yield Event("partial", self.speaker, last_partial[0], time.perf_counter(), started=started)
                total = len(line) if ended else cutter.samples
                if not ended and job is None and total >= next_partial:
                    job, job_covers = self.pool.submit(transcribe, cutter.audio(), self.vocabulary), total
                    next_partial = total + self.partial_every
                if ended:
                    next_partial = self.partial_every
                    if total < self.min_samples:
                        job, last_partial = None, ("", 0)
                        continue
                    if job is not None:  # a partial is running: take it if it is enough
                        job_text = job.result()
                        last_partial, job = (job_text, job_covers), None
                    text, covers = last_partial
                    if text and 0 <= total - covers <= self.fast_margin:  # a partial may reach past a cut
                        yield Event("final", self.speaker, text, time.perf_counter(), fast=True, started=started)
                    else:
                        text = self.pool.submit(transcribe, line, self.vocabulary).result()
                        if text:
                            yield Event("final", self.speaker, text, time.perf_counter(), started=started)
                    last_partial = ("", 0)
                    if cutter.frames:
                        started = following
