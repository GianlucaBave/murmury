"""Tests for the saved-email (.eml) loader in copilot/material.py (issue #216).

Messages are built in tmp_path with email.message.EmailMessage; no binary fixtures.
"""

from email.message import EmailMessage
from io import BytesIO
from zipfile import ZipFile

import openpyxl

from copilot import material


def _write(tmp_path, message, name="mail.eml"):
    path = tmp_path / name
    path.write_bytes(message.as_bytes())
    return path


def _message(body="The price is 45 a month.\n", **headers):
    message = EmailMessage()
    message["From"] = headers.get("From", "Anna Rossi <anna@example.com>")
    message["To"] = headers.get("To", "me@example.com")
    if "Cc" in headers:
        message["Cc"] = headers["Cc"]
    message["Date"] = headers.get("Date", "Sat, 19 Dec 2026 10:00:00 +0530")
    message["Subject"] = headers.get("Subject", "Pricing")
    message.set_content(body)
    return message


def test_header_block_and_plain_body(tmp_path):
    [source] = material.load([_write(tmp_path, _message(Cc="team@example.com"))])

    assert source.kind == "email"
    assert source.warning is None
    assert source.text == (
        "From: Anna Rossi <anna@example.com>\n"
        "To: me@example.com\n"
        "Cc: team@example.com\n"
        "Date: Sat, 19 Dec 2026 10:00:00 +0530\n"
        "Subject: Pricing\n"
        "\n"
        "The price is 45 a month."
    )


def test_encoded_header_and_non_ascii_body(tmp_path):
    message = _message("Grüße aus München, der Preis ist 45 €.\n", Subject="Grüße €")
    raw = message.as_bytes()
    assert b"=?" in raw  # the subject really is encoded-word on the wire
    path = tmp_path / "mail.eml"
    path.write_bytes(raw)

    [source] = material.load([path])

    assert "Subject: Grüße €" in source.text
    assert "Grüße aus München, der Preis ist 45 €." in source.text


def test_quoted_printable_and_base64_bodies(tmp_path):
    for cte in ("quoted-printable", "base64"):
        message = _message("Café price: 45 € a month, yearly 450 €.\n")
        message.replace_header("Content-Transfer-Encoding", cte)
        # Re-encode the body the way a mail program would.
        payload = message.get_payload(decode=True)
        import base64
        import quopri

        encoded = quopri.encodestring(payload) if cte == "quoted-printable" else base64.encodebytes(payload)
        message.set_payload(encoded.decode("ascii"))
        [source] = material.load([_write(tmp_path, message, name=f"{cte}.eml")])
        assert "Café price: 45 € a month, yearly 450 €." in source.text


def test_html_only_body_becomes_readable_text(tmp_path):
    message = EmailMessage()
    message["From"] = "anna@example.com"
    message["Subject"] = "Offer"
    message.set_content(
        "<html><head><style>p { color: red; }</style></head><body>"
        "<p>Hello <b>team</b>,</p><p>The price is 45 &amp; taxes.</p>"
        "<script>alert(1)</script></body></html>",
        subtype="html",
    )

    [source] = material.load([_write(tmp_path, message)])

    assert "Hello team," in source.text
    assert "The price is 45 & taxes." in source.text
    assert "<" not in source.text.split("Subject: Offer\n\n", 1)[1]
    assert "alert" not in source.text
    assert "color" not in source.text


def test_plain_part_wins_over_html_part(tmp_path):
    message = _message("Plain price 45.\n")
    message.add_alternative("<p>HTML price 99.</p>", subtype="html")

    [source] = material.load([_write(tmp_path, message)])

    assert "Plain price 45." in source.text
    assert "99" not in source.text


def _xlsx_bytes():
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Prices"
    sheet["A1"] = "seats"
    sheet["B1"] = 50
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def _docx_bytes():
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr(
            "word/document.xml",
            '<?xml version="1.0"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>Contract total 22500 a year.</w:t></w:r></w:p></w:body>"
            "</w:document>",
        )
    return buffer.getvalue()


def test_attachments_listed_and_readable_ones_become_sources(tmp_path):
    message = _message()
    message.add_attachment(
        _xlsx_bytes(),
        maintype="application",
        subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename="prices.xlsx",
    )
    message.add_attachment(
        _docx_bytes(),
        maintype="application",
        subtype="vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename="contract.docx",
    )
    message.add_attachment(b"\x89PNG fake", maintype="image", subtype="png", filename="logo.png")

    sources = material.load([_write(tmp_path, message)])

    assert [s.name for s in sources] == [
        "mail.eml",
        "Pricing: prices.xlsx",
        "Pricing: contract.docx",
    ]
    assert "[attachments]" in sources[0].text
    assert "- prices.xlsx (" in sources[0].text
    assert "- contract.docx (" in sources[0].text
    assert "- logo.png (9 bytes)" in sources[0].text
    assert sources[1].kind == "xlsx"
    assert "B1=50" in sources[1].text
    assert sources[2].kind == "docx"
    assert "Contract total 22500 a year." in sources[2].text


def test_reply_chain_cuts_long_quoted_history(tmp_path):
    quoted = "\n".join(f"> old line {number}" for number in range(60))
    body = f"Newest answer first: yes, 45 a month.\n\nOn Fri, Anna wrote:\n{quoted}\n"

    [source] = material.load([_write(tmp_path, _message(body))])

    assert "Newest answer first: yes, 45 a month." in source.text
    assert "> old line 0" in source.text
    assert "> old line 59" not in source.text
    assert source.text.endswith("[quoted history cut]")


def test_short_quote_is_kept_whole(tmp_path):
    body = "Agreed.\n\n> Can we do 45 a month?\n> Yearly billing too.\n"

    [source] = material.load([_write(tmp_path, _message(body))])

    assert "> Can we do 45 a month?" in source.text
    assert "[quoted history cut]" not in source.text


def test_broken_file_gives_warning_not_crash(tmp_path):
    path = tmp_path / "broken.eml"
    path.write_bytes(b"\x00\x01\x02 not a message at all \xff\xfe")

    [source] = material.load([path])

    assert source.kind == "email"
    assert source.warning == "could not read EML"
    assert source.text == ""


def test_empty_file_gives_warning(tmp_path):
    path = tmp_path / "empty.eml"
    path.write_bytes(b"")

    [source] = material.load([path])

    assert source.warning == "could not read EML"


def test_italian_and_german_quote_markers_cut_long_history(tmp_path):
    quoted = "\n".join(f"vecchia riga {number}" for number in range(60))
    markers = (
        "Il giorno ven 19 dic 2026 alle ore 10:00 Anna Rossi <anna@example.com> ha scritto:",
        "Am Fr., 19. Dez. 2026 um 10:00 Uhr schrieb Anna Rossi <anna@example.com>:",
    )
    for number, marker in enumerate(markers):
        body = f"Risposta nuova: 45 al mese.\n\n{marker}\n{quoted}\n"
        [source] = material.load([_write(tmp_path, _message(body), name=f"chain{number}.eml")])
        assert "Risposta nuova: 45 al mese." in source.text
        assert marker in source.text
        assert "vecchia riga 0" in source.text
        assert "vecchia riga 59" not in source.text
        assert source.text.endswith("[quoted history cut]")


def test_unrecognised_quote_marker_keeps_text(tmp_path):
    quoted = "\n".join(f"ancienne ligne {number}" for number in range(60))
    body = f"Newest answer.\n\nLe ven. 19 dec. 2026, Anna a ecrit :\n{quoted}\n"

    [source] = material.load([_write(tmp_path, _message(body))])

    assert "ancienne ligne 59" in source.text
    assert "[quoted history cut]" not in source.text


def test_attachments_go_through_load_bytes(tmp_path, monkeypatch):
    calls = []
    real_load_bytes = material.load_bytes

    def spy(data, mime_type, name="resource"):
        calls.append((mime_type, name))
        return real_load_bytes(data, mime_type, name)

    monkeypatch.setattr(material, "load_bytes", spy)
    message = _message()
    message.add_attachment(
        _xlsx_bytes(),
        maintype="application",
        subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename="prices.xlsx",
    )

    sources = material.load([_write(tmp_path, message)])

    assert calls == [
        ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "prices.xlsx")
    ]
    assert sources[1].name == "Pricing: prices.xlsx"
    assert "B1=50" in sources[1].text


def test_html_only_body_uses_saved_page_loader(tmp_path):
    message = EmailMessage()
    message["From"] = "anna@example.com"
    message["Subject"] = "Offer"
    message.set_content(
        "<html><body><header>Site navigation</header>"
        '<p>The price is 45.</p><img src="https://example.com/tracker.png">'
        "<footer>Unsubscribe</footer></body></html>",
        subtype="html",
    )

    [source] = material.load([_write(tmp_path, message)])

    assert "The price is 45." in source.text
    assert "Site navigation" not in source.text
    assert "Unsubscribe" not in source.text
    assert "tracker.png" not in source.text


def _mail_with_sheet(folder):
    message = EmailMessage()
    message["From"], message["Subject"] = "ada@acme.test", "Offer"
    message.set_content("See the attached offer.")
    message.add_attachment("item,price\nSeat,49\n", subtype="csv", filename="offer.csv")
    path = folder / "a-mail.eml"
    path.write_bytes(message.as_bytes())
    return path


def test_documents_after_an_email_with_attachments_keep_their_own_text(tmp_path):
    from copilot.app import one_per_file

    plan = tmp_path / "b-plan.md"
    plan.write_text("# Plan\n\nFour engineers.", encoding="utf-8")
    paths = [_mail_with_sheet(tmp_path), plan]
    sources = material.load(paths)
    assert [s.name for s in sources] == ["a-mail.eml", "Offer: offer.csv", "b-plan.md"]
    from_a_server = material.Source("Company notes: pricing", "text", "49 euro")
    assert [s.name for s in one_per_file(paths, [*sources, from_a_server])] == ["a-mail.eml", "b-plan.md"]
    assert one_per_file(paths, sources)[1].text == "# Plan\n\nFour engineers."


def test_two_files_with_the_same_name_keep_their_own_text(tmp_path):
    from copilot.app import one_per_file

    paths = []
    for client in ("Acme", "Northwind"):
        (tmp_path / client).mkdir()
        paths.append(tmp_path / client / "offer.md")
        paths[-1].write_text(f"Offer for {client}", encoding="utf-8")
    assert [s.text for s in one_per_file(paths, material.load(paths))] == ["Offer for Acme", "Offer for Northwind"]


def test_another_app_can_add_an_email_with_attachments(tmp_path):
    from types import SimpleNamespace

    from copilot.app import AddedMaterial

    prompts = []
    holder = {"copilot": SimpleNamespace(set_added=prompts.append)}
    bridge = SimpleNamespace(added=SimpleNamespace(emit=lambda *a: None))
    AddedMaterial(holder, bridge).add("Test app", "", None, str(_mail_with_sheet(tmp_path)))
    assert "See the attached offer." in prompts[-1] and "Seat" in prompts[-1] and "49" in prompts[-1]
