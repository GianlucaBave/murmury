import html
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from copilot import app, material
from copilot.app import answer_html, source_index
from copilot.sources import check_tag
from copilot.viewer import after_name, find_section, page_from_tag, pdf_index
from evals.source_tags import TagSample, extract_tags, score_tags, summarize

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


def _ods_source() -> material.Source:
    return material.Source(
        "budget.ods",
        "ods",
        "[sheet Forecast]\nA1=Year | B1=Total\nA2=2026 | B2=400",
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


def _q3_review_source() -> material.Source:
    path = Path(__file__).parent.parent / "docs" / "demo" / "q3-review.md"
    return material.Source(path.name, "text", path.read_text(encoding="utf-8"))


# ── Single-document fix: source_index() and answer_html() ────────────────────


def test_single_pdf_valid_page_links_and_invalid_tags_stay_plain(tmp_path, monkeypatch):
    monkeypatch.setattr(app.theme, "palette", lambda: PALETTE)
    path = tmp_path / "plan.pdf"
    loaded = [_pdf_source("plan.pdf")]

    assert source_index("page 3", [path], loaded) == 0
    assert source_index("plan.pdf, page 3", [path], loaded) == 0
    assert source_index("page 2", [path], loaded) is None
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


def test_q3_review_rejects_invented_sections_and_links_real_headings(tmp_path, monkeypatch):
    monkeypatch.setattr(app.theme, "palette", lambda: PALETTE)
    loaded = [_q3_review_source()]
    path = tmp_path / "q3-review.md"

    for fake in ["§2.1", "§3.1", "Table 1", "Figure 6", "page 1", "source"]:
        assert source_index(fake, [path], loaded) is None, fake
        rendered = answer_html(f"- Total was EUR 16.4M [{fake}]", [path], loaded)
        assert "href=" not in rendered, fake
        assert fake in rendered

    for real in ["Hiring", "hiring", "q3-review.md, Cash", "Revenue by segment (EUR million)"]:
        assert source_index(real, [path], loaded) == 0, real
        assert 'href="murmury-source:0?' in answer_html(f"- Fact [{real}]", [path], loaded), real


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
    assert check_tag("Grosse und Wachstum", src) is False
    assert check_tag("Grösse", src) is True
    assert check_tag("rückblick", src) is True
    assert check_tag("Nicht vorhanden", src) is False


def test_italian_and_german_page_tags_are_accepted():
    src = _pdf_source("plan.pdf")

    for tag, expected in [("pag. 3", 3), ("pag.3", 3), ("Pagina 3", 3), ("S. 3", 3), ("S.3", 3), ("Seite 3", 3)]:
        assert page_from_tag(tag) == expected, tag
        assert check_tag(tag, src) is True, tag

    for bad in ["pag. 9", "S. 9", "s. 3", "pag. 0", "S. 0", "U.S. 3"]:
        assert check_tag(bad, src) is False, bad


def test_italian_and_german_page_tags_link_in_answer_html(tmp_path, monkeypatch):
    monkeypatch.setattr(app.theme, "palette", lambda: PALETTE)
    path = tmp_path / "plan.pdf"
    loaded = [_pdf_source("plan.pdf")]

    assert 'href="murmury-source:0?' in answer_html("- Ricavi cresciuti del 20% [pag. 3]", [path], loaded)
    assert 'href="murmury-source:0?' in answer_html("- Umsatz wuchs um 20% [S. 3]", [path], loaded)
    assert "href=" not in answer_html("- Umsatz wuchs um 20% [S. 99]", [path], loaded)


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
    assert source_index("page 3", paths, loaded) is None


def test_duplicate_filenames_stay_plain_when_ambiguous_and_link_when_unique(tmp_path, monkeypatch):
    monkeypatch.setattr(app.theme, "palette", lambda: PALETTE)
    paths = [tmp_path / "dir_a" / "notes.md", tmp_path / "dir_b" / "notes.md"]
    loaded = [
        material.Source("notes.md", "text", "## Pricing\n\nStarter tier.\n"),
        material.Source("notes.md", "text", "## Pricing\n\nPro tier.\n\n## Enterprise\n\nCustom.\n"),
    ]

    assert source_index("notes.md#Pricing", paths, loaded) is None
    assert source_index("notes.md#Pricing", paths) is None
    assert "href=" not in answer_html("- Starter [notes.md#Pricing]", paths, loaded)

    assert source_index("notes.md#Enterprise", paths, loaded) == 1
    assert 'href="murmury-source:1?' in answer_html("- Custom [notes.md#Enterprise]", paths, loaded)
    assert source_index("notes.md#Roadmap", paths, loaded) is None


# ── Spreadsheet, ODS, CSV, PPTX, and Transcript checks ───────────────────────


def test_xlsx_and_ods_sheet_and_cell_validation():
    src = _xlsx_source()
    ods = _ods_source()

    assert check_tag("sheet Summary", src) is True
    assert check_tag("sheet summary", src) is True
    assert check_tag("sheet Summary!B4", src) is True
    assert check_tag("Summary!B4", src) is True
    assert check_tag("B4", src) is True
    assert check_tag("sheet P&L!B2", src) is True
    assert check_tag("forecast.xlsx sheet Summary!B4", src) is True
    assert check_tag("sheet Summary!AB4", src) is False
    assert check_tag("sheet Summary!B99", src) is False
    assert check_tag("sheet P&L!B4", src) is False
    assert check_tag("B99", src) is False
    assert check_tag("sheet Unknown", src) is False
    assert check_tag("forecast.xlsx", src) is True

    assert check_tag("sheet Forecast!B2", ods) is True
    assert check_tag("B2", ods) is True
    assert check_tag("sheet Forecast!B9", ods) is False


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
        "other.markdown, page 3",
        "report.numbers page 3",
        "config.properties, page 3",
        "Q1, Q2 Plan.pdf, page 3",
        "Smith, Jones.pdf page 3",
        "Offer &quot;other&quot;.pdf, page 3",
        "R&amp;D.pdf, page 3",
        "&lt;draft&gt;.pdf, page 3",
        "Offer &#x27;other&#x27;.pdf, page 3",
        "other.abcdefghijklmnop, page 3",
        "R&amp;D.abcdefghijklmnop, page 3",
        "Plan #2.pdf, page 3",
        "Plan #2 &amp; final.pdf, page 3",
        "Part 1: Draft.pdf, page 3",
        "Part 1: &quot;Draft&quot;.pdf, page 3",
        "other.c, page 3",
        "notes.R page 3",
        "archive.7z, page 3",
    ]
    for tag in mismatched_tags:
        assert check_tag(tag, loaded[0]) is False, tag
        assert source_index(tag, [path], loaded) is None, tag
        rendered = answer_html(f"- Revenue grew [{tag}]", [path], loaded)
        assert "href=" not in rendered, tag
        assert html.escape(tag, quote=False) in rendered

    for valid_tag in ["page 3", "pag. 3", "S. 3", "plan.pdf, page 3"]:
        assert source_index(valid_tag, [path], loaded) == 0, valid_tag
        assert 'href="murmury-source:0?' in answer_html(f"- Revenue grew [{valid_tag}]", [path], loaded), valid_tag
    assert pdf_index("plan.pdf, page 3", "plan.pdf", 5) == (2, None)


def test_valid_citations_open_correct_heading_with_unicode_filename():
    text = "# Übersicht\n\n## Pricing\n\nThree tiers.\n"
    src = material.Source("Straße.md", "text", text)
    assert check_tag("STRASSE.md#Pricing", src) is True
    start, end, msg = find_section("STRASSE.md#Pricing", "Straße.md", text)
    assert msg is None
    assert text[start:end].startswith("## Pricing\n")


def test_after_name_handles_casefold_length_changes():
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

    for bad_tag in ["other.md#API.v2", "API.v3", "other.pdf, page 3"]:
        assert check_tag(bad_tag, loaded[0]) is False, bad_tag
        assert "href=" not in answer_html(f"- Updated in [{bad_tag}]", [path], loaded), bad_tag


# ── Eval helper sanity checks ────────────────────────────────────────────────


def test_source_tags_eval_counts_stripped_tags_as_made_up():
    src = _q3_review_source()
    answer = "SAY: Total was 16.4M [source].\n- We hired 7 people [Hiring]\n- SMB slipped [§2.1].\n- Cash is 9.2M [Table 1]"
    tags = extract_tags(answer)
    valid, made_up = score_tags(tags, src)
    assert tags == ["source", "Hiring", "§2.1", "Table 1"]
    assert valid == ["Hiring"]
    assert made_up == ["source", "§2.1", "Table 1"]

    summary = summarize(
        [TagSample("q3-review.md", "q", answer, tags, valid, made_up)],
        model="gemma3:4b",
        provider="ollama",
    )
    assert summary["totals"] == {
        "answers": 1,
        "answers_without_tag": 0,
        "tags_written": 4,
        "valid_tags": 1,
        "made_up_tags": 3,
    }


def test_unknown_formats_like_email_and_icalendar_fall_back_to_filename(tmp_path, monkeypatch):
    monkeypatch.setattr(app.theme, "palette", lambda: PALETTE)
    email = material.Source("offer.eml", "email", "Subject: Offer\n\n# Prices\nSeats cost 45 EUR.")
    ical = material.Source("kickoff.ics", "icalendar", "Kickoff meeting\n2027-01-12 10:00")
    empty_email = material.Source("empty.eml", "email", "   ")

    assert check_tag("offer.eml, Prices", email) is True
    assert check_tag("offer.eml", email) is True
    assert check_tag("other.eml, Prices", email) is False
    assert check_tag("Prices", email) is True
    assert check_tag("empty.eml, Prices", empty_email) is False

    assert check_tag("kickoff.ics, Kickoff meeting", ical) is True
    assert check_tag("kickoff.ics", ical) is True
    assert check_tag("other.ics, Kickoff meeting", ical) is False

    paths = [tmp_path / "offer.eml", tmp_path / "kickoff.ics"]
    loaded = [email, ical]
    assert source_index("Prices", [tmp_path / "offer.eml"], [email]) == 0
    assert source_index("offer.eml, Prices", paths, loaded) == 0
    assert source_index("kickoff.ics, Kickoff meeting", paths, loaded) == 1
    assert 'href="murmury-source:0?' in answer_html("- Seats cost 45 EUR [offer.eml, Prices]", paths, loaded)
    assert 'href="murmury-source:1?' in answer_html("- Starts Jan 12 [kickoff.ics, Kickoff meeting]", paths, loaded)
    assert "href=" not in answer_html("- Made up [unknown.eml, Prices]", paths, loaded)
