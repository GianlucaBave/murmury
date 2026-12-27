"""Real meetings eval: does Murmury hold when people talk the way they really do? (#245)

Two meetings of the AMI Meeting Corpus (https://groups.inf.ed.ac.uk/ami/corpus/, CC BY 4.0) go through the code
the app uses: the same cut into lines (listen.LineCutter), the same transcription (stt.transcribe), the same rule
for which lines are one question (turns.Turns) and, with --model, the same answers (pipeline.respond).

  IS1009a   14 minutes, background noise
  ES2002a   21 minutes, recorded very quiet (speech around -40 dBFS)

    uv run python -m evals.real_calls --download
    uv run python -m evals.real_calls
    uv run python -m evals.real_calls --level normal --provider ollama --model gemma4:12b --doc brief.md

--download fetches the recordings that are missing into evals/local/ami, which git ignores. It is the only step
that uses the network. --level normal first brings the speech to the level of a normal call (-26 dBFS). --reuse
reads the lines heard by an earlier run with --json, so the answers can be measured again without listening again.

It reports how many lines were heard, how many questions they became, and the longest question. With --model also
the cards shown, the answers thrown away because the question went on, and the wait for the first text.

Time is virtual: the audio is a file, so nothing waits for it, and each step takes as long as it really took. One
answer runs at a time, as on a computer with one local model. Not covered: live audio, the transcripts made while
someone is still speaking, and how many of the words said were heard.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import urllib.request
import wave
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from copilot import listen, material, pipeline, providers
from copilot.audio import FRAME, SAMPLE_RATE
from copilot.turns import Turn, Turns

MEETINGS = ("IS1009a", "ES2002a")
FOLDER = Path(__file__).parent / "local" / "ami"
URL = "https://groups.inf.ed.ac.uk/ami/AMICorpusMirror/amicorpus/{0}/audio/{0}.Mix-Headset.wav"
NORMAL_LEVEL = 0.05  # RMS of the speech, about -26 dBFS


@dataclass(frozen=True)
class Heard:
    text: str
    started: float  # seconds into the recording
    ended: float  # when the line was cut, after the silence that ends it
    ready: float  # when its text was ready
    seconds: float  # length of the speech


@dataclass(frozen=True)
class Reply:
    card: int
    question: str
    wait: float | None  # from the end of the line to the first text; None: nothing shown
    finished: bool  # False: thrown away, the question went on
    shown: str


# -- the recordings -----------------------------------------------------------------------------


def download(meeting: str, folder: Path = FOLDER, url: str = URL) -> Path:
    path = folder / f"{meeting}.wav"
    if path.exists():
        return path
    folder.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")  # so a broken download is never taken for a recording
    urllib.request.urlretrieve(url.format(meeting), part)
    part.rename(path)
    return path


def read(path: Path) -> np.ndarray:
    with wave.open(str(path)) as recording:
        if (recording.getframerate(), recording.getnchannels(), recording.getsampwidth()) != (SAMPLE_RATE, 1, 2):
            raise ValueError(f"{path.name}: needs {SAMPLE_RATE} Hz, one channel, 16 bit")
        samples = np.frombuffer(recording.readframes(recording.getnframes()), dtype=np.int16)
    return samples.astype(np.float32) / 32768


def at_normal_level(audio: np.ndarray) -> np.ndarray:
    """The recording as loud as a normal call: speech is what stands well above the quietest tenth."""
    frames = audio[:len(audio) // FRAME * FRAME].reshape(-1, FRAME)
    levels = np.sqrt((frames ** 2).mean(axis=1))
    speech = levels[levels > max(4 * float(np.percentile(levels, 10)), 1e-4)]
    if not len(speech):
        return audio
    return np.clip(audio * (NORMAL_LEVEL / float(np.sqrt((speech ** 2).mean()))), -1, 1)


# -- the app's steps, in virtual time -----------------------------------------------------------


def hear(audio: np.ndarray, transcribe=None) -> list[Heard]:
    transcribe = transcribe or listen.transcribe
    settings = listen.StreamingTranscriber()  # the app's own settings
    cutter = settings.cutter()
    transcribe(np.zeros(SAMPLE_RATE, dtype=np.float32), "")  # load the model: not what a line costs
    lines = []
    for at in range(0, len(audio) - FRAME + 1, FRAME):
        line = cutter.feed(audio[at:at + FRAME])
        if line is None or len(line) < settings.min_samples:
            continue
        ended = (at + FRAME) / SAMPLE_RATE
        started = ended - (len(line) + cutter.after * FRAME) / SAMPLE_RATE
        clock = time.perf_counter()
        text = transcribe(line, "")
        if text:
            lines.append(Heard(text, started, ended, ended + time.perf_counter() - clock, len(line) / SAMPLE_RATE))
    return lines


def join(lines: list[Heard]) -> list[Turn]:
    turns = Turns()
    return [turns.add(line.text, line.started, line.ready) for line in lines]


def questions(lines: list[Heard], turns: list[Turn]) -> list[list[Heard]]:
    """The lines of each question."""
    groups: list[list[Heard]] = []
    for line, turn in zip(lines, turns):
        if turn.continued:
            groups[-1].append(line)
        else:
            groups.append([line])
    return groups


def answer(copilot, lines: list[Heard], turns: list[Turn]) -> list[Reply]:
    replies, card, free = [], 0, 0.0
    for number, (line, turn) in enumerate(zip(lines, turns)):
        card += not turn.continued
        clock = time.perf_counter()
        begins, first, shown = max(line.ready, free), None, ""
        for show in pipeline.respond(copilot, turn.text, turn.before):
            if show.kind == "dropped":
                break
            if first is None:
                first = begins + show.at - clock
            if show.kind == "live-done":
                shown = show.text
        ends = begins + time.perf_counter() - clock
        after = number + 1
        redone = after < len(turns) and turns[after].continued and lines[after].ready < ends
        if redone:  # the app stops this answer when the question goes on
            ends = max(begins, lines[after].ready)
            if first is not None and first > ends:
                first = None
        elif shown:
            copilot.remember(turn.text, shown)
        free = ends
        replies.append(Reply(card, turn.text, None if first is None else first - line.ended, not redone, shown))
    return replies


# -- report -------------------------------------------------------------------------------------


def report(meeting: str, minutes: float, lines: list[Heard], turns: list[Turn], replies: list[Reply]) -> dict:
    groups = questions(lines, turns)
    summary = {"meeting": meeting, "minutes": round(minutes, 1), "lines": len(lines), "questions": len(groups),
               "longest_line_seconds": round(max((line.seconds for line in lines), default=0), 1),
               "longest_question_seconds": round(max((sum(x.seconds for x in g) for g in groups), default=0), 1),
               "longest_question_characters": max((len(turn.text) for turn in turns), default=0)}
    print(f"{meeting}, {minutes:.0f} min: {len(lines)} lines became {len(groups)} questions")
    print(f"  longest line        {summary['longest_line_seconds']:.0f} s")
    print(f"  longest question    {summary['longest_question_seconds']:.0f} s of talk, "
          f"{summary['longest_question_characters']:,} characters")
    if replies:
        waits = [r.wait for r in replies if r.wait is not None]
        summary |= {"cards_shown": len({r.card for r in replies if r.wait is not None}),
                    "answers_finished": sum(bool(r.shown) and r.finished for r in replies),
                    "answers_thrown_away": sum(bool(r.shown) and not r.finished for r in replies),
                    "wait_median": statistics.median(waits) if waits else None,
                    "wait_slowest": max(waits, default=None)}
        print(f"  cards shown         {summary['cards_shown']}")
        print(f"  answers             {summary['answers_finished']} finished, "
              f"{summary['answers_thrown_away']} thrown away because the question went on")
        if waits:
            print(f"  wait for first text median {summary['wait_median']:.1f} s, slowest {summary['wait_slowest']:.1f} s")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="How Murmury holds in real meetings")
    parser.add_argument("meetings", nargs="*", metavar="meeting", help=f"default: {' '.join(MEETINGS)}")
    parser.add_argument("--folder", type=Path, default=FOLDER, help="where the recordings are, as <meeting>.wav")
    parser.add_argument("--download", action="store_true", help="fetch the missing recordings (about 27 and 41 MB)")
    parser.add_argument("--level", choices=("recorded", "normal"), default="recorded")
    parser.add_argument("--reuse", type=Path, help="a file written by --json: use its lines, do not listen again")
    parser.add_argument("--provider", default="ollama")
    parser.add_argument("--model", help="also answer, with this model")
    parser.add_argument("--doc", type=Path, action="append", help="with --model: the call's documents")
    parser.add_argument("--json", type=Path, help="also write everything to this file")
    args = parser.parse_args(argv)
    if args.model and not args.doc:
        parser.error("--model needs at least one --doc")
    earlier = json.loads(args.reuse.read_text(encoding="utf-8")) if args.reuse else {}
    results = {}
    for meeting in args.meetings or MEETINGS:
        if args.reuse:
            if meeting not in earlier:
                print(f"{meeting}: not in {args.reuse.name}", file=sys.stderr)
                return 2
            minutes = earlier[meeting]["summary"]["minutes"]
            lines = [Heard(**line) for line in earlier[meeting]["lines"]]
        else:
            path = download(meeting, args.folder) if args.download else args.folder / f"{meeting}.wav"
            if not path.exists():
                print(f"{path} is missing: run again with --download", file=sys.stderr)
                return 2
            audio = read(path)
            minutes = len(audio) / SAMPLE_RATE / 60
            lines = hear(at_normal_level(audio) if args.level == "normal" else audio)
        turns, replies = join(lines), []
        if args.model:
            from evals.faithfulness import build_copilot
            service = providers.provider(args.provider)
            copilot = build_copilot(service, providers.api_key(service.id)[0], args.model,
                                    material.as_prompt(material.load(args.doc)))
            copilot.warm()
            replies = answer(copilot, lines, turns)
        results[meeting] = {"summary": report(meeting, minutes, lines, turns, replies),
                            "lines": [asdict(line) for line in lines],
                            "turns": [asdict(turn) for turn in turns], "replies": [asdict(r) for r in replies]}
    if args.json:
        args.json.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
