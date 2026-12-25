"""Print each labelled question next to the text of its cited sources, for a person to check.

    uv run python -m evals.fixtures.precision.review              # every question
    uv run python -m evals.fixtures.precision.review 1 37         # questions 1 to 37
    uv run python -m evals.fixtures.precision.review --documents  # and every document in full, at the end

For each question it shows the kind, the question, the expected answer and numbers, and then, for each
source, the exact text that copilot.material gives for it: the cited cell's row for a spreadsheet, the
cited page for a PDF, and the lines holding the expected numbers for a Word or text file. A not_in_docs
question has no source, so its key words are searched in every document and each hit is shown, and the
reviewer can confirm that none of them answers it. A reviewer checks that the cited text really gives the
expected answer (and does the arithmetic for calculations), so no label rests on memory.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from copilot import material

HERE = Path(__file__).parent
DOCUMENTS = HERE / "documents"
QUESTIONS = HERE / "questions.json"


def _texts() -> dict[str, str]:
    paths = sorted(path for path in DOCUMENTS.iterdir() if path.is_file())
    return {source.name: source.text for source in material.load(paths)}


def _section(text: str, header: str) -> str:
    """The block of `text` that starts with `header` ([sheet X] or [page N]) and ends at the next one."""
    pattern = rf"^{re.escape(header)}\n(.*?)(?=^\[(?:sheet|page) |\Z)"
    match = re.search(pattern, text, re.MULTILINE | re.DOTALL)
    return match.group(1).strip() if match else ""


def _number_forms(number: float) -> set[str]:
    whole = int(number) if float(number).is_integer() else None
    forms = {str(number)}
    if whole is not None:
        forms |= {str(whole), f"{whole:,}", f"{whole:,}".replace(",", ".")}
    return forms


def cited_text(source: dict, texts: dict[str, str], numbers: list[float], words: str = "") -> str:
    text = texts.get(source["file"], "")
    if not text:
        return f"!! {source['file']} is not in documents/"
    if "page" in source:
        page = _section(text, f"[page {source['page']}]")
        return page or f"!! no page {source['page']} in {source['file']}"
    if "sheet" in source:
        sheet = _section(text, f"[sheet {source['sheet']}]")
        if not sheet:
            return f"!! no sheet {source['sheet']!r} in {source['file']}"
        if "cell" not in source:
            return sheet
        rows = [row for row in sheet.splitlines() if re.search(rf"(^| ){source['cell']}=", row)]
        return rows[0] if rows else f"!! cell {source['cell']} is empty or missing"
    forms = set().union(*(_number_forms(n) for n in numbers)) if numbers else set()
    pattern = re.compile(r"(?<![\d.,])(?:" + "|".join(map(re.escape, sorted(forms))) + r")(?![\d]|[.,]\d)")
    lines = text.splitlines()
    if forms:
        hits = [line for line in lines if pattern.search(line)]
    else:
        keys = _key_words(words)
        hits = [line for line in lines if any(re.search(rf"\b{re.escape(k)}", line.lower()) for k in keys)]
    return "\n".join(hits) if hits else text


_STOPWORDS = {
    "about", "there", "which", "what", "where", "does", "your", "with", "have", "from", "they", "their",
    "offer", "offre", "version",
}


def _key_words(text: str) -> set[str]:
    return {w.lower() for w in re.findall(r"[A-Za-zÀ-ÿ]{5,}", text)} - _STOPWORDS


def search_all(question: str, texts: dict[str, str]) -> list[str]:
    """Lines in any document that share a key word (5 letters or more) with the question."""
    words = _key_words(question)
    found = []
    for name, text in texts.items():
        for line in text.splitlines():
            matched = sorted(w for w in words if re.search(rf"\b{re.escape(w)}", line.lower()))
            if matched:
                found.append(f"{name}: {line.strip()}   <- {', '.join(matched)}")
    return [f"searched for: {', '.join(sorted(words))}", *(found or ["no line in any document matches"])]


def main(argv: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    appendix = "--documents" in argv
    argv = [arg for arg in argv if arg != "--documents"]
    first = int(argv[0]) if argv else 1
    last = int(argv[1]) if len(argv) > 1 else len(questions)
    texts = _texts()
    for number in range(first, last + 1):
        item = questions[number - 1]
        print("=" * 78)
        print(f"#{number}  [{item['kind']}]  {item['question']}")
        if item["follows"]:
            print(f"     follows: {item['follows']}")
        print(f"     expected: {item['expected']}")
        print(f"     numbers:  {item['numbers']}")
        if not item["source"]:
            print("     source:   none (the answer should say it is not in the documents)")
            print("  -- every document, searched for the question's key words")
            for line in search_all(item["question"], texts):
                print(f"     | {line}")
        for source in item["source"]:
            where = ", ".join(f"{key} {value}" for key, value in source.items() if key != "file")
            print(f"  -- {source['file']}{' (' + where + ')' if where else ''}")
            words = f"{item['question']} {item['expected']}"
            for line in cited_text(source, texts, item["numbers"], words).splitlines():
                print(f"     | {line}")
        print("     [ ] correct")
    if appendix:
        # A search only finds the words it is given, and a question in Italian or German shares few
        # words with English documents. The full text lets a reviewer confirm an absence by reading.
        for name, text in texts.items():
            print("=" * 78)
            print(f"FULL TEXT: {name}")
            print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
