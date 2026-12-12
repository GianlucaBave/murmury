"""OpenDocument text (.odt) as call material (#181)."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from copilot.material import load

OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"


def _odt(path: Path, body: str | None) -> None:
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        if body is not None:
            archive.writestr(
                "content.xml",
                f'<office:document-content xmlns:office="{OFFICE}" xmlns:text="{TEXT}" '
                f'xmlns:table="{TABLE}"><office:body><office:text>{body}'
                "</office:text></office:body></office:document-content>",
            )


def test_odt_keeps_headings_paragraphs_lists_and_tables_in_order(tmp_path):
    path = tmp_path / "notes.odt"
    _odt(
        path,
        '<text:h text:outline-level="1">Pricing</text:h>'
        '<text:p>Starts at<text:s text:c="3"/>40 EUR<text:tab/>per seat</text:p>'
        "<text:list><text:list-item><text:p>Annual plan</text:p>"
        "<text:list><text:list-item><text:p>Paid upfront</text:p></text:list-item></text:list>"
        "</text:list-item><text:list-item><text:p>Monthly plan</text:p></text:list-item></text:list>"
        "<table:table><table:table-row>"
        "<table:table-cell><text:p>Plan</text:p></table:table-cell>"
        "<table:table-cell><text:p>Price</text:p></table:table-cell>"
        "</table:table-row><table:table-row>"
        "<table:table-cell><text:p>Team</text:p><text:p>(5 seats)</text:p></table:table-cell>"
        "<table:table-cell><text:p>200</text:p></table:table-cell>"
        "</table:table-row></table:table>"
        "<text:p>Line one<text:line-break/>line two</text:p>"
        "<text:p/>",
    )

    [source] = load([path])

    assert source.kind == "odt"
    assert source.warning is None
    assert source.text == (
        "Pricing\n\n"
        "Starts at   40 EUR\tper seat\n\n"
        "Annual plan\nPaid upfront\nMonthly plan\n\n"
        "Plan | Price\nTeam (5 seats) | 200\n\n"
        "Line one\nline two"
    )


def test_odt_reads_spans_inside_paragraphs(tmp_path):
    path = tmp_path / "spans.odt"
    _odt(path, '<text:p>Mixed <text:span>bold</text:span> text</text:p>')

    assert load([path])[0].text == "Mixed bold text"


def test_odt_without_content_cannot_be_read(tmp_path):
    path = tmp_path / "broken.odt"
    _odt(path, None)

    [source] = load([path])

    assert source.kind == "odt"
    assert source.text == ""
    assert source.warning == "could not read ODT"


def test_empty_odt_has_no_text(tmp_path):
    path = tmp_path / "empty.odt"
    _odt(path, "<text:p/>")

    [source] = load([path])

    assert source.warning == "no text found"
