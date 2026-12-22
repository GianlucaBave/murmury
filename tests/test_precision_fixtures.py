"""The precision document set (issue #224) loads cleanly and can be rebuilt from the repository.

No model and no network: the files are read through copilot.material, the same way a call reads them.
"""

from pathlib import Path

import pypdf
import pytest

from copilot import material
from evals.fixtures.precision import build

PRECISION = Path(__file__).resolve().parent.parent / "evals" / "fixtures" / "precision"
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
