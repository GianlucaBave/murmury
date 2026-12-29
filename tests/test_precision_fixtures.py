"""The precision set (issue #224): documents that load and rebuild, and questions that hold up against them.

No model and no network: the files are read through copilot.material, the same way a call reads them, and
the labelled questions are checked against the cells, pages and lines they cite.
"""

import functools
import json
import re
from collections import Counter
from pathlib import Path

import openpyxl
import pypdf
import pytest

from copilot import material
from evals.fixtures.precision import build, review

PRECISION = Path(__file__).resolve().parent.parent / "evals" / "fixtures" / "precision" / "documents"
QUESTIONS = json.loads((PRECISION.parent / "questions.json").read_text(encoding="utf-8"))
KINDS = ("lookup", "calculation", "not_in_docs", "conflict", "follow_up", "near_miss")
DOCUMENTS = [
    "price-list-2026.xlsx",
    "price-list-2025.xlsx",
    "master-services-agreement.pdf",
    "product-sheet.docx",
    "terms.txt",
]
BINARIES = [name for name in DOCUMENTS if name != "terms.txt"]


def _text(path: Path) -> str:
    (source,) = material.load([path])
    assert source.warning is None, f"{path.name}: {source.warning}"
    return source.text


@pytest.mark.parametrize("name", DOCUMENTS)
def test_every_document_loads_as_call_material(name):
    assert _text(PRECISION / name).strip()


@pytest.mark.parametrize("name", BINARIES)
def test_rebuilding_gives_the_committed_content(name, tmp_path):
    build.build(tmp_path)
    assert _text(tmp_path / name) == _text(PRECISION / name)


def test_every_pdf_page_has_clean_text():
    pages = pypdf.PdfReader(PRECISION / "master-services-agreement.pdf").pages
    assert len(pages) == 3
    for number, page in enumerate(pages, start=1):
        text = page.extract_text() or ""
        assert len(text.split()) > 40, f"page {number} has too little text"
    assert "[page 3]" in _text(PRECISION / "master-services-agreement.pdf")


def test_spreadsheets_hold_values_not_formulas():
    # material reads the value Excel last computed; a formula written by openpyxl has none.
    text = _text(PRECISION / "price-list-2026.xlsx")
    assert "B7=45" in text  # Team, per seat per month
    assert "=None" not in text


def test_the_price_lists_disagree_on_purpose():
    new = _text(PRECISION / "price-list-2026.xlsx")
    old = _text(PRECISION / "price-list-2025.xlsx")
    assert "B2=1 March 2026" in new and "B2=1 February 2025" in old
    assert "B7=45" in new and "B7=39" in old


def test_figures_that_read_differently_by_locale():
    # 1,200 (English thousands) and 1.140 (Italian thousands) are both meant as whole numbers.
    assert "1,200 minutes per seat per month" in _text(PRECISION / "price-list-2026.xlsx")
    assert "EUR 1.140" in _text(PRECISION / "product-sheet.docx")


# -- the labelled questions ----------------------------------------------------------------------


def _id(item):
    return item["question"][:60]


@functools.cache
def _cell(name: str, sheet: str, ref: str):
    return openpyxl.load_workbook(PRECISION / name, data_only=True)[sheet][ref].value


def test_questions_follow_the_part_3_schema():
    schema = pytest.importorskip("evals.precision_schema")
    schema.validate_questions(QUESTIONS)


def test_questions_cover_every_kind_and_stay_within_the_set_size():
    counts = Counter(item["kind"] for item in QUESTIONS)
    assert set(counts) == set(KINDS)
    assert len(QUESTIONS) <= 100
    assert len({item["question"] for item in QUESTIONS}) == len(QUESTIONS)


_ITALIAN_OR_GERMAN = re.compile(
    r"\b(quanto|quanti|qual|costano|esiste|offre|persone|spazio|sconto|ordinano"
    r"|wie|welche|welches|gibt|und|viele|kosten|zinsen|geräte)\b"
    r"|^E per ",
    re.IGNORECASE,
)


def test_italian_and_german_questions_span_the_kinds():
    foreign = [item for item in QUESTIONS if _ITALIAN_OR_GERMAN.search(item["question"])]
    assert len(foreign) >= len(QUESTIONS) // 4
    assert {item["kind"] for item in foreign} == set(KINDS)


def test_follow_ups_point_to_an_earlier_question():
    seen = set()
    for item in QUESTIONS:
        if item["kind"] == "follow_up":
            assert item["follows"] in seen, _id(item)
        else:
            assert item["follows"] is None, _id(item)
        seen.add(item["question"])


@pytest.mark.parametrize("item", QUESTIONS, ids=_id)
def test_every_source_exists_in_the_documents(item):
    for source in item["source"]:
        path = PRECISION / source["file"]
        assert path.is_file(), source["file"]
        if "page" in source:
            assert 1 <= source["page"] <= len(pypdf.PdfReader(path).pages)
        if "sheet" in source:
            book = openpyxl.load_workbook(path, data_only=True)
            assert source["sheet"] in book.sheetnames
            if "cell" in source:
                assert _cell(source["file"], source["sheet"], source["cell"]) not in (None, "")


def test_not_in_docs_questions_cite_nothing():
    for item in QUESTIONS:
        if item["kind"] == "not_in_docs":
            assert item["source"] == [] and item["numbers"] == [], _id(item)


def test_conflict_questions_cite_both_price_lists():
    for item in QUESTIONS:
        if item["kind"] == "conflict":
            files = {source["file"] for source in item["source"]}
            assert {"price-list-2025.xlsx", "price-list-2026.xlsx"} <= files, _id(item)


def _first_number(text: str) -> float:
    return float(re.search(r"\d[\d,]*(?:\.\d+)?", text).group().replace(",", ""))


def _device_price(model: str) -> float:
    (sheet,) = material.load([PRECISION / "product-sheet.docx"])
    row = next(line for line in sheet.text.splitlines() if line.startswith("Price per device"))
    room, plus = (_first_number(cell) for cell in row.split(" | ")[1:])
    return plus if model == "plus" else room


@functools.cache
def _recompute() -> dict[str, list[float]]:
    """Every calculation result, worked out again from the cells the question cites."""

    def plan(ref):
        return _cell("price-list-2026.xlsx", "Plans", ref)

    def band(ref):
        return 1 - _cell("price-list-2026.xlsx", "Volume discounts", ref) / 100

    def addon(ref):
        return _first_number(_cell("price-list-2026.xlsx", "Add-ons", ref))

    def old(sheet, ref):
        return _cell("price-list-2025.xlsx", sheet, ref)

    yearly_months = 10  # Plans!B10: "a year costs 10 months"
    late_interest, credit_below_99, credit_below_95 = 0.015, 0.25, 0.5  # agreement 3.2 and 5.2
    plus, room, setup = _device_price("plus"), _device_price("room"), addon("B4")
    return {
        "What does the Team plan cost for 50 seats, paid yearly?": [50 * plan("B7") * yearly_months],
        "What is the monthly bill for 120 Business seats?": [
            120 * plan("B8") * band("B3"),
            plan("B8") * band("B3"),
        ],
        "What do 300 Starter seats cost for a year, paid yearly?": [
            300 * plan("B6") * band("B4") * yearly_months,
            plan("B6") * band("B4"),
        ],
        "What do five Relay Room Plus devices cost with a setup visit for each room?": [5 * (plus + setup)],
        "A customer has 100 Team seats on monthly billing and uptime last month was 98.7%. "
        "How much service credit do they get?": [
            100 * plan("B7") * band("B3") * credit_below_99,
            100 * plan("B7") * band("B3"),
        ],
        "How much interest is due on a EUR 10,000 invoice paid one month after its due date?": [
            10_000 * late_interest
        ],
        "Was kosten 2.000 zusätzliche Transkriptionsminuten?": [2_000 * addon("B6")],
        "And for 80 seats?": [80 * plan("B7") * yearly_months],
        "And if they pay monthly instead, what is the monthly bill?": [80 * plan("B7")],
        "What if they order 10 of them instead?": [10 * (plus * 0.92 + setup), plus * 0.92],
        "What do 250 Business seats cost per month?": [
            250 * plan("B8") * band("B4"),
            plan("B8") * band("B4"),
        ],
        "What do 99 Team seats cost per month?": [99 * plan("B7") * band("B2")],
        "Quanto costano 500 GB di spazio extra al mese?": [5 * addon("B2")],
        "Wie viel Zinsen fallen auf eine Rechnung über 2.400 EUR an, "
        "die zwei Monate nach Fälligkeit bezahlt wird?": [2_400 * late_interest * 2],
        "What do 20 Starter seats cost over a year if paid monthly?": [20 * plan("B6") * 12],
        "And if they pay yearly?": [250 * plan("B8") * band("B4") * yearly_months],
        "And with one seat fewer?": [249 * plan("B8") * band("B3") * yearly_months, plan("B8") * band("B3")],
        "E per 1.500 GB?": [15 * addon("B2")],
        "A Team customer has 40 seats and uses 60,000 transcription minutes in a month. "
        "What do the extra minutes cost?": [(60_000 - 40 * addon("B5")) * addon("B6"), 40 * addon("B5")],
        "A customer has paid EUR 3,600 every month for the past year. "
        "What is the most they could claim under the liability cap?": [12 * 3_600],
        "Quanto costano 12 Relay Room ordinate insieme?": [12 * room * 0.92, room * 0.92],
        "Was kosten 150 Team-Plätze für ein Jahr bei jährlicher Zahlung?": [
            150 * plan("B7") * band("B3") * yearly_months,
            plan("B7") * band("B3"),
        ],
        "A Business customer with 50 seats on monthly billing had 94% uptime last month. "
        "How much service credit do they get?": [50 * plan("B8") * credit_below_95, 50 * plan("B8")],
        "And if they had 50 seats instead?": [
            max(0, 60_000 - 50 * addon("B5")) * addon("B6"),
            50 * addon("B5"),
        ],
        "E se ne ordinano solo 9?": [9 * room],
        "Und bei monatlicher Zahlung, wie viel pro Monat?": [150 * plan("B7") * band("B3")],
        "And if uptime had been 96%?": [50 * plan("B8") * credit_below_99],
        # conflicts that need arithmetic: the 2026 result, then the 2025 one
        "What do 10 Team seats cost per month?": [10 * plan("B7"), 10 * old("Plans", "B7")],
        "Quanto costa un anno di piano Team per 10 posti con pagamento annuale?": [
            10 * plan("B7") * yearly_months,
            10 * old("Plans", "B7") * 11,  # 2025 Plans!B10: "a year costs 11 months"
        ],
        "What do 100 Starter seats cost per month?": [
            100 * plan("B6") * band("B3"),
            100 * old("Plans", "B6") * (1 - old("Volume discounts", "B3") / 100),
        ],
    }


def test_every_calculation_recomputes_from_its_cited_cells():
    recomputed = _recompute()
    assert set(recomputed) <= {q["question"] for q in QUESTIONS}, "a recomputation names no question"
    calculated = [q for q in QUESTIONS if q["kind"] == "calculation" or q["question"] in recomputed]
    for item in calculated:
        assert item["question"] in recomputed, f"no recomputation for: {_id(item)}"
        assert item["numbers"] == pytest.approx(recomputed[item["question"]]), _id(item)


@pytest.mark.parametrize(
    "item",
    [
        q
        for q in QUESTIONS
        if q["kind"] in ("lookup", "conflict", "near_miss") and q["question"] not in _recompute()
    ],
    ids=_id,
)
def test_looked_up_numbers_appear_in_the_cited_text(item):
    texts = review._texts()
    cited = "\n".join(review.cited_text(s, texts, item["numbers"]) for s in item["source"])
    for number in item["numbers"]:
        assert any(form in cited for form in review._number_forms(number)), (number, _id(item))


def _cited(source: dict) -> str:
    """Write one expected source the way an answer cites it: [file, page N, sheet S, cell C]."""
    parts = [source["file"]]
    for key in ("page", "sheet", "cell"):
        if key in source:
            parts.append(f"{key} {source[key]}")
    return "[" + ", ".join(parts) + "]"


def test_every_expected_answer_scores_as_right_with_the_precision_scorer():
    """A perfect answer must pass, so a failing question means the label or the scorer needs work."""
    from copilot.answer import Answer
    from evals import precision

    fixture = precision.load_fixture()
    answers = [
        Answer(
            question["question"],
            " ".join([question["expected"], *(_cited(source) for source in question["source"])]),
            0.1,
            0.2,
        )
        for question in fixture.questions
    ]
    failures = []
    for number, score in enumerate(precision.score_answers(fixture, answers), start=1):
        if not score.right_answer:
            failures.append((number, "answer"))
        if score.right_source is False:
            failures.append((number, "source"))
        if score.invented_numbers:
            failures.append((number, f"invented {score.invented_numbers}"))
        if score.kind == "conflict" and not score.conflict_flagged:
            failures.append((number, "conflict not flagged"))
    assert failures == []
