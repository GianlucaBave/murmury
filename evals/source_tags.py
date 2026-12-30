"""Measure how often source tags written by a model point to real places in loaded documents.

Runs the exact same copilot path as the app (evals.faithfulness.build_copilot, material.load,
material.as_prompt) and scores every [tag] with the app's own source_index() + copilot.sources.check_tag().
A tag that is stripped to plain text because it points nowhere counts as MADE UP (not valid).

Example (local Ollama, no API key needed):
    uv run python -m evals.source_tags --provider ollama --model gemma3:4b
    uv run python -m evals.source_tags --provider ollama --model gemma3:12b --pdf path/to/doc.pdf
    uv run python -m evals.source_tags --provider ollama --model gemma3:4b --json-out evals/results/tags-4b.json
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from copilot import material, providers
from copilot.answer import ANSWER_MODEL, Copilot, client
from copilot.sources import check_tag
from evals.faithfulness import ask

ROOT = Path(__file__).parent.parent
TAG_RE = re.compile(r"\[([^\]]{1,60})\]")

DEFAULT_SUITES: list[tuple[Path, str, list[str]]] = [
    (
        ROOT / "docs" / "demo" / "q3-review.md",
        "Q3 business review call",
        [
            "What was total revenue in September?",
            "Why was SMB below plan in September?",
            "What is our net revenue retention and gross margin?",
            "How many people did we hire in Q3 and what is the Q4 plan?",
            "How much cash do we have and what is our runway?",
        ],
    ),
    (
        ROOT / "evals" / "fixtures" / "piano-italiano.md",
        "riunione trimestrale con investitori",
        [
            "Quanti clienti attivi abbiamo servito nel Q3 2026?",
            "Quali sono stati i ricavi totali nel Q3 2026 rispetto al piano?",
            "Quali sono le fasce di prezzo annuali?",
            "Quanta liquidità abbiamo e qual è l'autonomia?",
        ],
    ),
]

DEFAULT_PDF_QUESTIONS = [
    "Summarize the main figures stated in the document.",
    "What risks, limitations, or caveats are mentioned?",
    "What concrete next steps or plans are described?",
]


@dataclass(frozen=True)
class TagSample:
    document: str
    question: str
    answer: str
    tags_written: list[str]
    valid_tags: list[str]
    made_up_tags: list[str]


def extract_tags(answer: str) -> list[str]:
    """Collect every [tag] written in the answer (including SAY lines or tags before a trailing period).

    Counting broadly ensures a hallucinated tag cannot be missed by punctuation or line placement;
    every extracted tag is scored against check_tag(), and any tag failing check_tag counts as made up.
    """
    return [match.group(1).strip() for match in TAG_RE.finditer(answer) if match.group(1).strip()]


def score_tags(tags: list[str], source: material.Source) -> tuple[list[str], list[str]]:
    """Split written tags into (valid_tags, made_up_tags). Any tag failing check_tag counts as made up."""
    valid, made_up = [], []
    for tag in tags:
        if check_tag(tag, source):
            valid.append(tag)
        else:
            made_up.append(tag)
    return valid, made_up


def evaluate(
    make_copilot: Callable[[str, str], object],
    suites: list[tuple[Path, str, list[str]]],
    runs: int = 1,
) -> list[TagSample]:
    """Ask every question across each document suite, using a fresh copilot per document per run."""
    samples: list[TagSample] = []
    for doc_path, situation, questions in suites:
        sources = material.load([doc_path])
        if not sources:
            raise ValueError(f"Could not load document: {doc_path}")
        source = sources[0]
        prompt = material.as_prompt(sources)
        for _ in range(runs):
            cp = make_copilot(prompt, situation)
            for question in questions:
                answer = ask(cp, question)
                tags = extract_tags(answer)
                valid, made_up = score_tags(tags, source)
                samples.append(TagSample(
                    document=doc_path.name,
                    question=question,
                    answer=answer,
                    tags_written=tags,
                    valid_tags=valid,
                    made_up_tags=made_up,
                ))
    return samples


def summarize(samples: list[TagSample], model: str, provider: str) -> dict:
    """Aggregate per-document and overall tag counts, counting stripped tags as made up."""
    by_doc: dict[str, dict] = {}
    for sample in samples:
        bucket = by_doc.setdefault(sample.document, {
            "answers": 0,
            "answers_without_tag": 0,
            "tags_written": 0,
            "valid_tags": 0,
            "made_up_tags": 0,
        })
        bucket["answers"] += 1
        if not sample.tags_written:
            bucket["answers_without_tag"] += 1
        bucket["tags_written"] += len(sample.tags_written)
        bucket["valid_tags"] += len(sample.valid_tags)
        bucket["made_up_tags"] += len(sample.made_up_tags)

    totals = {
        "answers": len(samples),
        "answers_without_tag": sum(1 for s in samples if not s.tags_written),
        "tags_written": sum(len(s.tags_written) for s in samples),
        "valid_tags": sum(len(s.valid_tags) for s in samples),
        "made_up_tags": sum(len(s.made_up_tags) for s in samples),
    }
    return {
        "provider": provider,
        "model": model,
        "hardware": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
        },
        "totals": totals,
        "by_document": by_doc,
        "samples": [asdict(s) for s in samples],
    }


def print_report(summary: dict, show_answers: bool = False) -> None:
    hw = summary["hardware"]
    print(f"Model: {summary['provider']}/{summary['model']}")
    print(f"Hardware: {hw['platform']} ({hw['machine']}, {hw['cpu_count']} CPUs, Python {hw['python']})")
    print()
    for doc, stats in summary["by_document"].items():
        print(
            f"  {doc:<24} answers={stats['answers']:>2}  no_tag={stats['answers_without_tag']:>2}  "
            f"written={stats['tags_written']:>3}  valid={stats['valid_tags']:>3}  made_up={stats['made_up_tags']:>3}"
        )
    t = summary["totals"]
    print("-" * 92)
    print(
        f"  {'TOTAL':<24} answers={t['answers']:>2}  no_tag={t['answers_without_tag']:>2}  "
        f"written={t['tags_written']:>3}  valid={t['valid_tags']:>3}  made_up={t['made_up_tags']:>3}"
    )
    if show_answers:
        print()
        for sample in summary["samples"]:
            print(f"[{sample['document']}] Q: {sample['question']}")
            print(f"  valid={sample['valid_tags']} made_up={sample['made_up_tags']}")
            print(f"  {sample['answer'].strip()}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Measure source-tag validity against loaded documents.")
    parser.add_argument("--provider", choices=[p.id for p in providers.PROVIDERS], default="ollama")
    parser.add_argument("--model", default=None, help=f"model name (default for anthropic: {ANSWER_MODEL})")
    parser.add_argument("--runs", type=int, default=1, help="runs per document")
    parser.add_argument("--pdf", action="append", default=[], help="optional PDF path(s) to include")
    parser.add_argument("--json-out", default=None, help="optional path to save full JSON results")
    parser.add_argument("--show-answers", action="store_true", help="print answers and per-tag verdicts")
    args = parser.parse_args(argv)

    service = providers.provider(args.provider)
    model = args.model or (ANSWER_MODEL if service.id == "anthropic" else None)
    if not model:
        parser.error(f"--model is required for {service.id} (for example gemma3:4b on ollama)")
    key = providers.api_key(service.id)[0]
    if service.key_required and not key:
        parser.error(f"no {service.name} key: set {' or '.join(service.env)}, or save one on the app's setup screen")

    suites = list(DEFAULT_SUITES)
    for pdf in args.pdf:
        suites.append((Path(pdf), "document review call", DEFAULT_PDF_QUESTIONS))

    def make_copilot(prompt: str, situation: str):
        if service.id == "anthropic":
            return Copilot(prompt, situation, model, client(key))
        from copilot.openai_copilot import OpenAICopilot
        return OpenAICopilot(prompt, situation, service, key or "local", model)

    samples = evaluate(make_copilot, suites, max(args.runs, 1))
    summary = summarize(samples, model, service.id)
    print_report(summary, args.show_answers)
    if args.json_out:
        out = Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
