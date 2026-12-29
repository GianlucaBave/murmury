"""Skip eval: does a model stay quiet when a line is not a question, and answer when it is?

With Ollama, LM Studio and every other OpenAI-format service there is no separate question check: the answer
model itself replies SKIP when the last line heard is not a question (copilot/openai_copilot.py, gatekeeps).
Two mistakes are possible, and they cost different things in a call:

  answered when it should skip    small talk fills the window with noise
  skipped when it should answer   a real question gets nothing

evals/fixtures/skip-lines.json holds 40 call lines about the made-up product sheet that evals/faithfulness.py
also uses: 20 that need an answer (questions, requests, follow-ups like "and the height?", questions the sheet
cannot answer) and 20 that do not (greetings, "can you hear me", "let me share my screen", thinking aloud,
thanks, small talk). Each line goes through the same copilot the app builds (copilot/app.py, start()) and the
same code that decides what the window shows (pipeline.respond). Every line stands alone: the copilot's memory
of earlier answers is cleared, and only the line before it, where the fixture gives one, is passed.

Besides the two counts, it prints the time to the SKIP and the time to the first word, as the window would
show them. An empty reply counts as a skip, because the window would show nothing.

    uv run python -m evals.skip --provider ollama --model gemma3:12b
    uv run python -m evals.skip --provider lm-studio --model qwen3-8b --runs 3
    uv run python -m evals.skip --provider ollama --model gemma3:4b qwen3:4b llama3.2:3b
    uv run python -m evals.skip --provider ollama --model gemma3:4b qwen3:4b --json skip-results.json

--model takes one or more names. With one, the output is the report below and nothing else. With two or more,
each model gets that report, and one table at the end puts them side by side (a model that cannot be loaded
gets a row that says so, and the others still run). --provider and --model work as in the app (copilot/providers.py). Anthropic is not measured: it has its own
question check (Claude Haiku) instead of a SKIP. The exit status is 0 when the run finished, whatever the
counts: they are a measurement, not a pass or fail (2 when no model could be run).

--json PATH also writes the run to a file, to compare one run with another or plot them: the provider, the
runs, and for each model, in the order given, the counts and times the report prints (unrounded; a time is
null when no line was skipped or answered) and every line with whether it was answered, the time and what the
window would have shown. A model that could not be run is in the file with its error and no lines. Without
--json, nothing is written.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import openai

from copilot import material, pipeline, providers
from evals.faithfulness import SITUATION, build_copilot

FIXTURES = Path(__file__).parent / "fixtures"
LINES = FIXTURES / "skip-lines.json"
HARD_LINES = FIXTURES / "skip-lines-hard.json"
ANSWER, SKIP = "answer", "skip"


@dataclass(frozen=True)
class Line:
    text: str
    expect: str  # ANSWER or SKIP
    kind: str    # greeting, follow-up, ...: for reading the misses
    before: str = ""  # the line heard just before, as the app passes it
    lang: str = "en"  # language of the line (en, it, de, ...)


@dataclass(frozen=True)
class Result:
    line: Line
    answered: bool
    seconds: float  # from the call to the SKIP, or to the first text
    shown: str      # what the window would have shown ("" when skipped)

    @property
    def false_answer(self) -> bool:
        return self.answered and self.line.expect == SKIP

    @property
    def false_skip(self) -> bool:
        return not self.answered and self.line.expect == ANSWER


def load(path: Path = LINES) -> tuple[Path, list[Line]]:
    """The document the lines are about, and the lines."""
    data = json.loads(path.read_text(encoding="utf-8"))
    lines = [Line(e["line"], e["expect"], e["kind"], e.get("before", ""), e.get("lang", "en"))
             for e in data["lines"]]
    wrong = [line.text for line in lines if line.expect not in (ANSWER, SKIP)]
    if wrong:
        raise ValueError(f"expect must be {ANSWER!r} or {SKIP!r}: {wrong}")
    return path.parent / data["document"], lines


# -- running the copilot ------------------------------------------------------------------------


def run_line(copilot, line: Line) -> Result:
    """One line through pipeline.respond, the code the app uses: was it answered, and how soon."""
    copilot.history = []  # every line stands alone
    started = time.perf_counter()
    first, shown = None, ""
    for show in pipeline.respond(copilot, line.text, line.before):
        if show.kind == "dropped":
            return Result(line, False, show.at - started, "")
        if first is None:
            first = show.at - started
        if show.kind == "live-done":
            shown = show.text
    return Result(line, bool(shown.strip()), first or 0.0, shown)


def evaluate(make_copilot, runs: int = 1, path: Path = LINES) -> list[Result]:
    """Every line, `runs` times, in one copilot that has only the document loaded."""
    document, lines = load(path)
    copilot = make_copilot(material.as_prompt(material.load([document])))
    if not getattr(copilot, "gatekeeps", False):
        raise ValueError("this copilot has a separate question check; the eval measures copilots that reply SKIP")
    warm = getattr(copilot, "warm", None)
    if warm:
        warm()  # the first call loads a local model: that is not what a line costs during a call
    return [run_line(copilot, line) for _ in range(runs) for line in lines]


# -- report -------------------------------------------------------------------------------------


def _times(label: str, results: list[Result]) -> str:
    if not results:
        return f"{label:<19} none"
    seconds = [r.seconds for r in results]
    return f"{label:<19} median {statistics.median(seconds):.2f} s, slowest {max(seconds):.2f} s ({len(seconds)} lines)"


def _clip(text: str, width: int = 60) -> str:
    text = " ".join(text.split())
    return text if len(text) <= width else text[:width - 3] + "..."


def report(results: list[Result], label: str = "") -> None:
    """The two counts, the two times, and every line that went wrong."""
    should_skip = [r for r in results if r.line.expect == SKIP]
    should_answer = [r for r in results if r.line.expect == ANSWER]
    false_answers = [r for r in results if r.false_answer]
    false_skips = [r for r in results if r.false_skip]
    if label:
        print(f"{label}, {len(results)} lines\n")
    print(f"Answered when it should skip   {len(false_answers)}/{len(should_skip)}   (noise in the window)")
    print(f"Skipped when it should answer  {len(false_skips)}/{len(should_answer)}   (a real question gets nothing)")
    print()
    print(_times("Time to SKIP", [r for r in results if not r.answered]))
    print(_times("Time to first word", [r for r in results if r.answered]))
    wrong = false_answers + false_skips
    if wrong:
        print("\nWrong:")
        for r in wrong:
            what = "answered, should skip" if r.false_answer else "skipped, should answer"
            reply = f" -> {_clip(r.shown)!r}" if r.answered else ""
            print(f"  {what} [{r.line.kind}] {r.line.text!r}{reply}")


# -- comparing models ---------------------------------------------------------------------------

COLUMNS = ("Model", "Answered when it should skip", "Skipped when it should answer", "Accuracy",
           "Median time to SKIP", "Median time to first word")
LANGUAGE_COLUMNS = ("Model", "Language", "Answered when it should skip",
                    "Skipped when it should answer", "Accuracy",
                    "Median time to SKIP", "Median time to first word")


def _median(results: list[Result]) -> str:
    return f"{statistics.median(r.seconds for r in results):.2f} s" if results else "none"


def summarise(model: str, results: list[Result]) -> list[str]:
    """One table row: the numbers report() prints, in one line."""
    should_skip = sum(r.line.expect == SKIP for r in results)
    should_answer = sum(r.line.expect == ANSWER for r in results)
    wrong = sum(r.false_answer or r.false_skip for r in results)
    accuracy = f"{100 * (len(results) - wrong) / len(results):.1f}%" if results else "none"
    return [model,
            f"{sum(r.false_answer for r in results)}/{should_skip}",
            f"{sum(r.false_skip for r in results)}/{should_answer}",
            accuracy,
            _median([r for r in results if not r.answered]),
            _median([r for r in results if r.answered])]


def summarise_language(model: str, language: str, results: list[Result]) -> list[str]:
    """One summary row for a model on one language."""
    return [model, language, *summarise(model, results)[1:]]


def _seconds(seconds: list[float]) -> dict | None:
    """The numbers _times() prints, unrounded; None when there is no such line."""
    if not seconds:
        return None
    return {"median": statistics.median(seconds), "slowest": max(seconds), "lines": len(seconds)}


def as_json(model: str, results: list[Result]) -> dict:
    """One model for --json: the numbers report() prints, unrounded, and every line."""
    wrong = sum(r.false_answer or r.false_skip for r in results)
    return {"model": model,
            "error": None,
            "answered_when_it_should_skip": sum(r.false_answer for r in results),
            "should_skip": sum(r.line.expect == SKIP for r in results),
            "skipped_when_it_should_answer": sum(r.false_skip for r in results),
            "should_answer": sum(r.line.expect == ANSWER for r in results),
            "accuracy": 100 * (len(results) - wrong) / len(results) if results else None,
            "time_to_skip": _seconds([r.seconds for r in results if not r.answered]),
            "time_to_first_word": _seconds([r.seconds for r in results if r.answered]),
            "lines": [asdict(r) for r in results]}


def failed_row(model: str, error: object) -> list[str]:
    """A model that could not be loaded or reached: it says so and the other cells stay empty."""
    reason = " ".join(str(error).split()).replace("|", "/")
    return [model, f"failed: {reason}" if reason else "failed", "-", "-", "-", "-"]


def failed_json(model: str, error: object) -> dict:
    """A model that could not be loaded or reached, for --json: its error and no lines."""
    return {"model": model,
            "error": str(error),
            "lines": []}


def table(rows: list[list[str]], columns: tuple[str, ...] = COLUMNS) -> str:
    """The rows as aligned text."""
    grid = [list(columns)] + rows
    widths = [max(len(row[i]) for row in grid) for i in range(len(columns))]
    lines = ["  ".join(cell.ljust(w) for cell, w in zip(row, widths)).rstrip() for row in grid]
    lines.insert(1, "  ".join("-" * w for w in widths))
    return "\n".join(lines)


def markdown_table(rows: list[list[str]], columns: tuple[str, ...] = COLUMNS) -> str:
    """The same rows as a Markdown table, to paste into a pull request."""
    lines = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Does the model stay quiet when a line is not a question?")
    parser.add_argument("--provider", choices=[p.id for p in providers.PROVIDERS], default="ollama",
                        help="the AI service, as in the app (default: ollama; not anthropic)")
    parser.add_argument("--model", required=True, nargs="+", metavar="MODEL",
                        help="the answer model, for example gemma3:12b on ollama; several names are compared in one table")
    parser.add_argument("--runs", type=int, default=1, help="times each line is run; counts are out of lines x runs")
    datasets = parser.add_mutually_exclusive_group()
    datasets.add_argument("--hard", action="store_true", help="report the hard dataset by language")
    datasets.add_argument("--calls", action="store_true", help="report conversational calls by language")
    parser.add_argument("--json", type=Path, metavar="PATH",
                        help="also write the results to this file as JSON")
    args = parser.parse_args(argv)
    multilingual = args.hard or args.calls
    status_index = 2 if multilingual else 1

    service = providers.provider(args.provider)
    if service.id == "anthropic":
        parser.error("Anthropic has a separate question check (Claude Haiku) and no SKIP to measure; "
                     "pick ollama, lm-studio or another OpenAI-format service")
    key = providers.api_key(service.id)[0]
    if service.key_required and not key:
        parser.error(f"no {service.name} key: set {' or '.join(service.env)}, or save one on the app's setup screen")

    paths = sorted(FIXTURES.glob("call-*.json")) if args.calls else [HARD_LINES if args.hard else LINES]
    if not paths:
        parser.error("No call fixtures found")
    rows: list[list[str]] = []
    entries: list[dict] = []

    for model in args.model:
        try:
            results = []
            for path in paths:
                results.extend(evaluate(
                    lambda prompt: build_copilot(service, key, model, prompt),
                    max(args.runs, 1),
                    path=path,
                ))
        except openai.OpenAIError as error:
            where = "" if service.key_required else f" (is it running at {service.base_url}?)"
            print(f"Could not run {model} on {service.name}{where}: {error}", file=sys.stderr)
            if multilingual:
                reason = " ".join(str(error).split()).replace("|", "/")
                for language in ("en", "it", "de"):
                    status = f"failed: {reason}" if reason else "failed"
                    rows.append([model, language, status, "-", "-", "-", "-"])
            else:
                rows.append(failed_row(model, error))
            entries.append(failed_json(model, error))
            continue

        if rows:
            if any(not row[status_index].startswith("failed") for row in rows):
                print()

        if multilingual:
            language_names = {
                "en": "English",
                "it": "Italian",
                "de": "German",
            }
            for language, language_name in language_names.items():
                language_results = [r for r in results if r.line.lang == language]
                report(language_results, f"{model} on {service.name} - {language_name}")
                rows.append(summarise_language(model, language, language_results))
        else:
            report(results, f"{model} on {service.name}")
            rows.append(summarise(model, results))

        entries.append(as_json(model, results))

    if multilingual:
        print(f"\n{table(rows, LANGUAGE_COLUMNS)}\n\n"
              f"{markdown_table(rows, LANGUAGE_COLUMNS)}")
    elif len(args.model) > 1:
        print(f"\n{table(rows)}\n\n{markdown_table(rows)}")

    if args.json:
        data = {
            "provider": service.id,
            "dataset": "calls" if args.calls else paths[0].name,
            "runs": max(args.runs, 1),
            "models": entries,
        }
        args.json.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    return 2 if all(row[status_index].startswith("failed") for row in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
