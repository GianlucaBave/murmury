import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from copilot import app, material
from copilot.app import answer_html, source_index
from copilot.sources import check_tag
from copilot.viewer import page_from_tag

APP = QApplication.instance() or QApplication([])

PALETTE = {"text": "#111", "tag_fg": "#333", "tag_bg": "#eee", "link": "#06c"}


def _pdf_source(name: str = "plan.pdf") -> material.Source:
    return material.Source(
        name,
        "pdf",
        "[page 1]\nExecutive summary.\n\n[page 3]\nRevenue grew 20%.\n\n[page 5]\nRisks and mitigations.",
    )


def _it_md_source() -> material.Source:
    return material.Source(
        "piano_italiano.md",
        "text",
        "# Piano Aziendale\n\n## Attività e disponibilità\n\nServizio attivo in tutta Italia.\n\n## Prezzi\n\nTre fasce di prezzo.\n",
    )


def _de_md_source() -> material.Source:
    return material.Source(
        "bericht_deutsch.md",
        "text",
        "# Geschäftsbericht\n\n## Größe und Wachstum\n\nDer Umsatz wuchs um 15%.\n\n## Rückblick\n\nSolides Jahr.\n",
    )


def _xlsx_source() -> material.Source:
    return material.Source(
        "forecast.xlsx",
        "xlsx",
        "[sheet Summary]\nA1=Metric | B1=Value\nA4=Revenue | B4=1,200\n\n[sheet P&L]\nA2=EBITDA | B2=300",
    )


def _csv_source() -> material.Source:
    return material.Source(
        "numbers.csv",
        "csv",
        "A1=Quarter | B1=Revenue\nA2=Q1 | B2=500\nA3=Q2 | B3=650",
    )


def _pptx_source() -> material.Source:
    return material.Source(
        "deck.pptx",
        "pptx",
        "[slide 1]\nTitle\n\n[slide 2]\nGo-to-market\n[notes]\nFounders sell first.",
    )


def _transcript_source() -> material.Source:
    return material.Source(
        "call.vtt",
        "transcript",
        "[00:05] Alice: Welcome to the call.\n[01:23] Bob: Revenue reached €500k.",
    )


# ── Single-document fix: source_index() and answer_html() ────────────────────


def test_single_pdf_valid_page_links_and_invalid_tags_stay_plain(tmp_path, monkeypatch):
    monkeypatch.setattr(app.theme, "palette", lambda: PALETTE)
    path = tmp_path / "plan.pdf"
    loaded = [_pdf_source("plan.pdf")]

    assert source_index("page 3", [path], loaded) == 0
    assert source_index("plan.pdf, page 3", [path], loaded) == 0
    assert source_index("page 2", [path], loaded) is None  # blank/missing page
    assert source_index("page 99", [path], loaded) is None
    assert source_index("Table 8", [path], loaded) is None
    assert source_index("Figure 6", [path], loaded) is None
    assert source_index("§4.2", [path], loaded) is None

    valid_html = answer_html("- Revenue grew [page 3]", [path], loaded)
    assert 'href="murmury-source:0?tag=page%203&amp;line=Revenue%20grew"' in valid_html

    for bad_tag in ["page 99", "page 2", "Table 8", "Figure 6", "§4.2"]:
        bad_html = answer_html(f"- Revenue grew [{bad_tag}]", [path], loaded)
        assert "href=" not in bad_html, bad_tag
        assert bad_tag in bad_html


def test_single_markdown_valid_heading_links_and_fabricated_stays_plain(tmp_path, monkeypatch):
    monkeypatch.setattr(app.theme, "palette", lambda: PALETTE)
    path = tmp_path / "notes.md"
    loaded = [material.Source("notes.md", "text", "## Pricing\n\nThree tiers.\n\n## 4.2 Go-to-market\n\nFounders sell.")]

    assert source_index("Pricing", [path], loaded) == 0
    assert source_index("notes.md#Pricing", [path], loaded) == 0
    assert source_index("§4.2", [path], loaded) == 0
    assert source_index("Roadmap", [path], loaded) is None
    assert source_index("§9.7", [path], loaded) is None

    assert 'href="murmury-source:0?' in answer_html("- Three tiers [Pricing]", [path], loaded)
    assert "href=" not in answer_html("- Launch in May [Roadmap]", [path], loaded)


def test_single_document_with_empty_loaded_list_never_links(tmp_path, monkeypatch):
    monkeypatch.setattr(app.theme, "palette", lambda: PALETTE)
    path = tmp_path / "plan.pdf"

    assert source_index("page 1", [path], []) is None
    assert "href=" not in answer_html("- Revenue grew [page 1]", [path], [])


# ── Italian and German documents (casefold() + localized page tags) ──────────


def test_italian_document_heading_matching_uses_casefold():
    src = _it_md_source()

    assert check_tag("Attività e disponibilità", src) is True
    assert check_tag("attività e disponibilità", src) is True
    assert check_tag("ATTIVITÀ", src) is True
    assert check_tag("piano_italiano.md#Prezzi", src) is True
    assert check_tag("Inesistente", src) is False


def test_german_document_heading_matching_uses_casefold():
    src = _de_md_source()

    assert check_tag("Größe und Wachstum", src) is True
    assert check_tag("GRÖSSE", src) is True
    assert check_tag("Grosse und Wachstum", src) is False  # ö != o
    assert check_tag("Grösse", src) is True  # ß.casefold() == ss
    assert check_tag("rückblick", src) is True
    assert check_tag("Nicht vorhanden", src) is False


def test_italian_and_german_page_tags_are_accepted():
    src = _pdf_source("plan.pdf")

    for tag, expected in [("pag. 3", 3), ("pag.3", 3), ("Pagina 3", 3), ("S. 3", 3), ("S.3", 3), ("Seite 3", 3)]:
        assert page_from_tag(tag) == expected, tag
        assert check_tag(tag, src) is True, tag

    for bad in ["pag. 9", "S. 9", "s. 3", "pag. 0", "S. 0"]:
        assert check_tag(bad, src) is False, bad


def test_italian_and_german_page_tags_link_in_answer_html(tmp_path, monkeypatch):
    monkeypatch.setattr(app.theme, "palette", lambda: PALETTE)
    path = tmp_path / "plan.pdf"
    loaded = [_pdf_source("plan.pdf")]

    it_html = answer_html("- Ricavi cresciuti del 20% [pag. 3]", [path], loaded)
    assert 'href="murmury-source:0?' in it_html

    de_html = answer_html("- Umsatz wuchs um 20% [S. 3]", [path], loaded)
    assert 'href="murmury-source:0?' in de_html

    bad_html = answer_html("- Umsatz wuchs um 20% [S. 99]", [path], loaded)
    assert "href=" not in bad_html


# ── Multi-document validation ────────────────────────────────────────────────


def test_multi_document_checks_the_named_file_only(tmp_path, monkeypatch):
    monkeypatch.setattr(app.theme, "palette", lambda: PALETTE)
    paths = [tmp_path / "plan.pdf", tmp_path / "forecast.xlsx"]
    loaded = [_pdf_source("plan.pdf"), _xlsx_source()]

    assert source_index("plan.pdf, page 3", paths, loaded) == 0
    assert source_index("plan.pdf, page 99", paths, loaded) is None
    assert source_index("forecast.xlsx sheet Summary!B4", paths, loaded) == 1
    assert source_index("forecast.xlsx sheet Summary!Z99", paths, loaded) is None
    assert source_index("forecast.xlsx sheet Missing!B4", paths, loaded) is None
    assert source_index("page 3", paths, loaded) is None  # ambiguous across multiple files


def test_duplicate_filenames_stay_plain_when_ambiguous_and_link_when_unique(tmp_path, monkeypatch):
    monkeypatch.setattr(app.theme, "palette", lambda: PALETTE)
    paths = [tmp_path / "dir_a" / "notes.md", tmp_path / "dir_b" / "notes.md"]
    loaded = [
        material.Source("notes.md", "text", "## Pricing\n\nStarter tier.\n"),
        material.Source("notes.md", "text", "## Pricing\n\nPro tier.\n\n## Enterprise\n\nCustom.\n"),
    ]

    # Present in both files -> ambiguous -> plain text
    assert source_index("notes.md#Pricing", paths, loaded) is None
    assert source_index("notes.md#Pricing", paths) is None
    assert "href=" not in answer_html("- Starter [notes.md#Pricing]", paths, loaded)

    # Present only in second file -> unambiguous -> links to index 1
    assert source_index("notes.md#Enterprise", paths, loaded) == 1
    assert 'href="murmury-source:1?' in answer_html("- Custom [notes.md#Enterprise]", paths, loaded)

    # Present in neither -> plain text
    assert source_index("notes.md#Roadmap", paths, loaded) is None


# ── Spreadsheet, CSV, PPTX, and Transcript checks ────────────────────────────


def test_xlsx_sheet_and_cell_validation():
    src = _xlsx_source()

    assert check_tag("sheet Summary", src) is True
    assert check_tag("sheet summary", src) is True
    assert check_tag("sheet Summary!B4", src) is True
    assert check_tag("Summary!B4", src) is True
    assert check_tag("sheet P&L!B2", src) is True
    assert check_tag("forecast.xlsx sheet Summary!B4", src) is True
    assert check_tag("sheet Summary!AB4", src) is False  # must not match B4
    assert check_tag("sheet Summary!B99", src) is False
    assert check_tag("sheet Unknown", src) is False
    assert check_tag("forecast.xlsx", src) is True


def test_csv_cell_validation():
    src = _csv_source()

    assert check_tag("B2", src) is True
    assert check_tag("b3", src) is True
    assert check_tag("AB2", src) is False
    assert check_tag("Z99", src) is False


def test_pptx_slide_validation():
    src = _pptx_source()

    assert check_tag("slide 1", src) is True
    assert check_tag("Slide 2", src) is True
    assert check_tag("deck.pptx, slide 2", src) is True
    assert check_tag("slide 3", src) is False
    assert check_tag("slide 0", src) is False


def test_transcript_timestamp_validation():
    src = _transcript_source()

    assert check_tag("00:05", src) is True
    assert check_tag("01:23", src) is True
    assert check_tag("call.vtt 01:23", src) is True
    assert check_tag("02:00", src) is False
    assert check_tag("page 1", src) is False


def test_empty_source_rejects_bare_filename():
    empty = material.Source("empty.pdf", "pdf", "")
    assert check_tag("empty.pdf", empty) is False
    assert check_tag("page 1", empty) is False
    assert check_tag("", empty) is False


def test_single_document_rejects_citation_naming_a_different_file(tmp_path, monkeypatch):
    monkeypatch.setattr(app.theme, "palette", lambda: PALETTE)
    path = tmp_path / "plan.pdf"
    loaded = [_pdf_source("plan.pdf")]

    mismatched_tags = [
        "other.pdf, page 3",
        "other.pdf page 3",
        "My Other Plan.pdf, page 3",
        "Q4 Draft Report.pdf page 3",
        "plan.v2.final.pdf, page 3",
        "backup.2026.12.pdf page 3",
        "Geschäftsbericht 2026.pdf, page 3",
        "Attività finale.pdf page 3",
        "Straße.md#Pricing",
        "notes.md#Pricing",
        # Long extensions (>5 chars)
        "other.markdown, page 3",
        "report.numbers page 3",
        "config.properties, page 3",
        # Commas inside filenames
        "Q1, Q2 Plan.pdf, page 3",
        "Smith, Jones.pdf page 3",
        # HTML-escaped characters in filenames
        "Offer &quot;other&quot;.pdf, page 3",
        "R&amp;D.pdf, page 3",
        "&lt;draft&gt;.pdf, page 3",
        "Offer &#x27;other&#x27;.pdf, page 3",
        # 16-character extensions, '#', and ':' (raw and HTML-escaped)
        "other.abcdefghijklmnop, page 3",
        "R&amp;D.abcdefghijklmnop, page 3",
        "Plan #2.pdf, page 3",
        "Plan #2 &amp; final.pdf, page 3",
        "Part 1: Draft.pdf, page 3",
        "Part 1: &quot;Draft&quot;.pdf, page 3",
        # Single-character and numeric-leading extensions
        "other.c, page 3",
        "notes.R page 3",
        "archive.7z, page 3",
    ]
    for tag in mismatched_tags:
        assert check_tag(tag, loaded[0]) is False, tag
        assert source_index(tag, [path], loaded) is None, tag
        rendered = answer_html(f"- Revenue grew [{tag}]", [path], loaded)
        assert "href=" not in rendered, tag
        assert html_visible_check(tag, rendered)

    # Same file and filename-free valid citations still link normally and open the cited page
    from copilot.viewer import pdf_index
    for valid_tag in ["page 3", "pag. 3", "S. 3", "plan.pdf, page 3"]:
        assert source_index(valid_tag, [path], loaded) == 0, valid_tag
        assert 'href="murmury-source:0?' in answer_html(f"- Revenue grew [{valid_tag}]", [path], loaded), valid_tag
    assert pdf_index("plan.pdf, page 3", "plan.pdf", 5) == (2, None)


def html_visible_check(tag: str, rendered: str) -> bool:
    import html
    return html.escape(tag, quote=False) in rendered


def test_valid_citations_open_correct_heading_with_unicode_filename():
    from copilot.viewer import find_section

    text = "# Übersicht\n\n## Pricing\n\nThree tiers.\n"
    src = material.Source("Straße.md", "text", text)
    assert check_tag("STRASSE.md#Pricing", src) is True
    start, end, msg = find_section("STRASSE.md#Pricing", "Straße.md", text)
    assert msg is None
    assert text[start:end].startswith("## Pricing\n")


def test_after_name_handles_casefold_length_changes():
    from copilot.viewer import after_name

    assert after_name("STRASSE.md#Pricing", "Straße.md") == "Pricing"
    assert after_name("Straße.md#Pricing", "STRASSE.md") == "Pricing"
    assert after_name("strasse.md, page 2", "Straße.md") == "page 2"
    assert after_name("Straße.md, page 2", "Straße.md") == "page 2"
    assert after_name("STRASSE.md.evil#Pricing", "Straße.md") is None
    assert after_name("Straße.md.evil#Pricing", "STRASSE.md") is None


def test_headings_with_periods_stay_clickable_when_present(tmp_path, monkeypatch):
    monkeypatch.setattr(app.theme, "palette", lambda: PALETTE)
    path = tmp_path / "docs.md"
    text = "# Spec\n\n## API.v2\n\nNew endpoints.\n\n## Version.alpha\n\nPreview.\n\n## Model.release\n\nStable.\n"
    loaded = [material.Source("docs.md", "text", text)]

    for heading in ["API.v2", "Version.alpha", "Model.release"]:
        assert check_tag(heading, loaded[0]) is True, heading
        assert source_index(heading, [path], loaded) == 0, heading
        rendered = answer_html(f"- Updated in [{heading}]", [path], loaded)
        assert 'href="murmury-source:0?' in rendered, heading

    # Mismatched filename tags still stay plain text even on heading documents
    for bad_tag in ["other.md#API.v2", "API.v3", "other.pdf, page 3"]:
        assert check_tag(bad_tag, loaded[0]) is False, bad_tag
        assert "href=" not in answer_html(f"- Updated in [{bad_tag}]", [path], loaded), bad_tag
