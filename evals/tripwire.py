"""Two-stage question gate, step 1 of #203: a fast tripwire before the model, measured on the labelled lines.

Today every line heard goes to the model, which decides whether it needs an answer. Here the small classifier of
evals/detect.py looks at the line first, with a threshold set to fire too often on purpose. A line it stops never
reaches the model. A real question it stops gets nothing, so that count comes first in every table.

The threshold comes from the training lines only (evals/fixtures/skip-lines.json). Each of them is scored by a
classifier that was not trained on it (5 folds), and the threshold is the lowest score a real question got. The
held-out lines, the hard lines and any --lines file are only counted.

The classifier learned English lines. In a language without training lines the tripwire steps aside and sends every
line on. The first table also shows what it would do without that rule.

    uv run python -m evals.tripwire
    uv run python -m evals.tripwire --model gemma3:4b
    uv run python -m evals.tripwire --model gemma3:4b --lines my-lines.json --json tripwire-results.json

With --model each line goes through the model once per run, on the code the app uses (evals/skip.py), and both ways
are counted from that same run: the model alone, and the tripwire with the model behind it. A line that is sent on
costs the tripwire's time plus the model's time; a line that is stopped costs only the tripwire's. Every line stands
alone, so the model's reply does not depend on the lines the tripwire stopped.

Not covered: the language is read from the label of each line. The app would have to detect it.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import openai

from copilot import providers
from evals.detect import HELDOUT, features, train
from evals.detect_cv import folds
from evals.faithfulness import build_copilot
from evals.skip import ANSWER, HARD_LINES, LINES, SKIP, Line, Result, evaluate, load, markdown_table, table

SETS = (("training", LINES), ("held-out", HELDOUT), ("hard", HARD_LINES))


def score(weights: np.ndarray, line: Line) -> float:
    """How much the line looks like one that needs an answer; the plain classifier answers above 0."""
    return float(features(line.text) @ weights[:-1] + weights[-1])


def unseen_scores(lines: list[Line], k: int = 5) -> list[float]:
    """The score of each line from a classifier trained on the other folds, in the order of `lines`."""
    parts = folds(lines, k)
    scores = [0.0] * len(lines)
    for held_out, part in enumerate(parts):
        weights = train([line for fold, other in enumerate(parts) if fold != held_out for line in other])
        for place, line in enumerate(part):
            scores[held_out + place * k] = score(weights, line)  # folds() puts line i in fold i % k
    return scores


@dataclass(frozen=True)
class Tripwire:
    weights: np.ndarray
    threshold: float
    languages: frozenset[str]  # the languages it has training lines for

    def fires(self, line: Line) -> bool:
        """True when the line looks enough like a question to be sent on, in any language."""
        return score(self.weights, line) >= self.threshold

    def sends_on(self, line: Line) -> bool:
        """The rule that is measured: every line of a language it was not trained on goes to the model."""
        return line.lang not in self.languages or self.fires(line)


def build(lines: list[Line]) -> Tripwire:
    """A tripwire from training lines: no real question among them may be dropped when it is unseen."""
    questions = [value for value, line in zip(unseen_scores(lines), lines) if line.expect == ANSWER]
    if not questions:
        raise ValueError("the training lines have no line that needs an answer")
    return Tripwire(train(lines), min(questions), frozenset(line.lang for line in lines))


def training_decisions(lines: list[Line], threshold: float) -> dict[Line, bool]:
    """For the training lines: what the tripwire does with each one when it has not seen it."""
    return {line: value >= threshold for line, value in zip(lines, unseen_scores(lines))}


def decision_seconds(tripwire: Tripwire, line: Line, repeats: int = 20) -> float:
    """What the tripwire costs on one line: the median of `repeats` decisions."""
    seconds = []
    for _ in range(repeats):
        started = time.perf_counter()
        tripwire.fires(line)  # also where it steps aside: the most it can cost
        seconds.append(time.perf_counter() - started)
    return statistics.median(seconds)


# -- the tripwire alone -------------------------------------------------------------------------

GATE_COLUMNS = ("Lines", "Language", "Real questions dropped", "Sent on to the model",
                "Dropped if it never stepped aside", "Sent on if it never stepped aside")


def by_language(lines: list[Line]) -> dict[str, list[Line]]:
    groups: dict[str, list[Line]] = {}
    for line in lines:
        groups.setdefault(line.lang, []).append(line)
    return groups


def gate_counts(lines: list[Line], sent: list[bool]) -> tuple[str, str]:
    """Real questions dropped, and lines sent on, each out of how many."""
    dropped = sum(line.expect == ANSWER and not on for line, on in zip(lines, sent))
    return f"{dropped}/{sum(line.expect == ANSWER for line in lines)}", f"{sum(sent)}/{len(lines)}"


def gate_rows(name: str, lines: list[Line], sends_on, fires) -> list[list[str]]:
    return [[name, language, *gate_counts(group, [sends_on(line) for line in group]),
             *gate_counts(group, [fires(line) for line in group])]
            for language, group in by_language(lines).items()]


# -- with the model behind it -------------------------------------------------------------------


def two_stage(results: list[Result], sends_on, cost) -> list[Result]:
    """The same run with the tripwire in front. `cost` gives the tripwire's seconds for a line."""
    return [Result(r.line, r.answered, cost(r.line) + r.seconds, r.shown) if sends_on(r.line)
            else Result(r.line, False, cost(r.line), "") for r in results]


MISTAKE_COLUMNS = ("Lines", "Language", "Gate", "Skipped when it should answer", "Answered when it should skip",
                   "Accuracy")
TIME_COLUMNS = ("Lines", "Language", "Gate", "Lines the model reads", "All lines together", "Per line, average",
                "Wait on a real question, median", "Wait on a real question, slowest")


def mistake_row(name: str, language: str, gate: str, results: list[Result]) -> list[str]:
    lost, noise = sum(r.false_skip for r in results), sum(r.false_answer for r in results)
    return [name, language, gate, f"{lost}/{sum(r.line.expect == ANSWER for r in results)}",
            f"{noise}/{sum(r.line.expect == SKIP for r in results)}",
            f"{100 * (len(results) - lost - noise) / len(results):.1f}%"]


def time_row(name: str, language: str, gate: str, results: list[Result], read: int) -> list[str]:
    """`read`: how many of the lines reached the model. The wait counts only real questions that got an answer."""
    total = sum(r.seconds for r in results)
    waits = [r.seconds for r in results if r.answered and r.line.expect == ANSWER]
    return [name, language, gate, f"{read}/{len(results)}", f"{total:.1f} s", f"{total / len(results):.2f} s",
            f"{statistics.median(waits):.3f} s" if waits else "none", f"{max(waits):.3f} s" if waits else "none"]


# -- command line -------------------------------------------------------------------------------


def show(title: str, rows: list[list[str]], columns: tuple[str, ...]) -> None:
    print(f"{title}\n\n{table(rows, columns)}\n\n{markdown_table(rows, columns)}\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Is a fast tripwire before the model worth it?")
    parser.add_argument("--provider", choices=[p.id for p in providers.PROVIDERS if p.id != "anthropic"],
                        default="ollama", help="the AI service, as in evals/skip.py (default: ollama)")
    parser.add_argument("--model", help="also run the model behind the tripwire, for example gemma3:4b")
    parser.add_argument("--runs", type=int, default=1, help="times each line goes through the model")
    parser.add_argument("--lines", type=Path, nargs="+", default=[], metavar="FILE",
                        help="more labelled lines to count, in the format of evals/fixtures/skip-lines.json")
    parser.add_argument("--json", type=Path, metavar="PATH", help="also write every line to this file")
    args = parser.parse_args(argv)

    training = load(LINES)[1]
    tripwire = build(training)
    unseen = training_decisions(training, tripwire.threshold)
    sets = [(name, path, load(path)[1]) for name, path in (*SETS, *((path.stem, path) for path in args.lines))]

    def fires(line: Line) -> bool:  # a training line is judged by the classifier that has not seen it
        return unseen[line] if line in unseen else tripwire.fires(line)

    def sends_on(line: Line) -> bool:
        return line.lang not in tripwire.languages or fires(line)

    every_line = {line for _, _, lines in sets for line in lines}
    seconds = {line: decision_seconds(tripwire, line) for line in every_line}
    print(f"Threshold {tripwire.threshold:.3f}, from the {len(training)} training lines "
          f"({', '.join(sorted(tripwire.languages))}).")
    print(f"The tripwire takes {statistics.median(seconds.values()) * 1e6:.0f} us per line, "
          f"slowest line {max(seconds.values()) * 1e6:.0f} us.\n")
    show("The tripwire", [row for name, _, lines in sets for row in gate_rows(name, lines, sends_on, fires)],
         GATE_COLUMNS)

    entries = [{"lines": name, "language": line.lang, "text": line.text, "expect": line.expect, "kind": line.kind,
                "fires": fires(line), "sent_on": sends_on(line), "tripwire_seconds": seconds[line]}
               for name, _, lines in sets for line in lines]
    runs: list[dict] = []
    if args.model:
        service = providers.provider(args.provider)
        key = providers.api_key(service.id)[0]
        if service.key_required and not key:
            parser.error(f"no {service.name} key: set {' or '.join(service.env)}, or save one on the setup screen")
        mistakes, times = [], []
        for name, path, _ in sets:
            try:
                results = evaluate(lambda prompt: build_copilot(service, key, args.model, prompt),
                                   max(args.runs, 1), path=path)
            except openai.OpenAIError as error:
                print(f"Could not run {args.model} on {service.name}: {error}", file=sys.stderr)
                return 2
            both = two_stage(results, sends_on, seconds.__getitem__)
            for language in by_language([r.line for r in results]):
                alone = [r for r in results if r.line.lang == language]
                gated = [r for r in both if r.line.lang == language]
                read = sum(sends_on(r.line) for r in gated)
                mistakes += [mistake_row(name, language, "model alone", alone),
                             mistake_row(name, language, "tripwire + model", gated)]
                times += [time_row(name, language, "model alone", alone, len(alone)),
                          time_row(name, language, "tripwire + model", gated, read)]
            runs += [{"lines": name, "language": r.line.lang, "text": r.line.text, "expect": r.line.expect,
                      "sent_on": sends_on(r.line), "model_answered": r.answered, "model_seconds": r.seconds}
                     for r in results]
        show(f"Mistakes, {args.model} on {service.name}", mistakes, MISTAKE_COLUMNS)
        show(f"Time, {args.model} on {service.name}", times, TIME_COLUMNS)

    if args.json:
        data = {"threshold": tripwire.threshold, "model": args.model, "tripwire": entries, "model_lines": runs}
        args.json.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
