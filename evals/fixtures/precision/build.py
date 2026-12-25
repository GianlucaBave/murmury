"""Build the precision document set for Halden Systems, a made-up company.

    uv run python -m evals.fixtures.precision.build

Writes the binary files into documents/ next to this script, where evals/precision.py loads them: two price
lists (.xlsx), a services agreement (.pdf) and a product sheet (.docx). documents/terms.txt is plain text and
is kept in the repository as written. Everything here
is invented. The figures agree across files, except the 2025 and 2026 price lists, which disagree on
purpose (the `conflict` questions).

Only the standard library and openpyxl (already a dependency) are used: Word is written as raw XML in a
zip and the PDF by hand. Spreadsheets hold plain values, not formulas, because copilot.material reads the
values Excel last computed and a file written by a script has never been computed.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

HERE = Path(__file__).parent
DOCUMENTS = HERE / "documents"
FIXED_TIME = (2026, 1, 1, 0, 0, 0)  # zip entry timestamps, so a rebuild gives the same bytes for Word

# -- price lists ---------------------------------------------------------------------------------

# (plan, monthly price per seat in EUR, storage per seat in GB, support)
PRICE_LIST_2026 = {
    "effective": "1 March 2026",
    "plans": [
        ("Starter", 19, 20, "Email"),
        ("Team", 45, 100, "Email and chat"),
        ("Business", 79, 500, "Priority, 4-hour response"),
    ],
    # (from seats, to seats or None, discount on the per-seat price in percent)
    "volume": [(1, 99, 0), (100, 249, 10), (250, None, 15)],
    "annual": "Two months free when paid yearly: a year costs 10 months.",
    "addons": [
        ("Extra storage", "EUR 5 per 100 GB per month"),
        ("Onboarding workshop", "EUR 1,500 one-off"),
        ("Relay Room setup visit", "EUR 250 per room"),
        ("Included transcription", "1,200 minutes per seat per month"),
        ("Extra transcription", "EUR 0.012 per minute"),
    ],
}

PRICE_LIST_2025 = {
    "effective": "1 February 2025",
    "plans": [
        ("Starter", 17, 20, "Email"),
        ("Team", 39, 50, "Email and chat"),
        ("Business", 72, 250, "Priority, 8-hour response"),
    ],
    "volume": [(1, 99, 0), (100, None, 10)],
    "annual": "One month free when paid yearly: a year costs 11 months.",
    "addons": [
        ("Extra storage", "EUR 6 per 100 GB per month"),
        ("Onboarding workshop", "EUR 1,200 one-off"),
    ],
}


def _range(start: int, end: int | None) -> str:
    return f"{start}+" if end is None else f"{start}-{end}"


def _write_price_list(path: Path, data: dict, year: int) -> None:
    from openpyxl import Workbook

    book = Workbook()
    plans = book.active
    plans.title = "Plans"
    plans["A1"] = f"Halden Systems price list {year}"
    plans["A2"] = "Effective from"
    plans["B2"] = data["effective"]
    plans["A3"] = "All prices in EUR, per seat per month, VAT not included."
    plans.append([])
    plans.append(["Plan", "Price per seat per month (EUR)", "Storage per seat (GB)", "Support"])
    for row in data["plans"]:
        plans.append(list(row))  # rows 6-8
    plans["A10"] = "Annual billing"
    plans["B10"] = data["annual"]

    volume = book.create_sheet("Volume discounts")
    volume.append(["Seats on one contract", "Discount on the per-seat price (%)"])
    for start, end, discount in data["volume"]:
        volume.append([_range(start, end), discount])
    volume["A6"] = "The discount applies to every seat once the contract reaches the band."

    addons = book.create_sheet("Add-ons")
    addons.append(["Add-on", "Price"])
    for row in data["addons"]:
        addons.append(list(row))

    # Fixed document dates, so the file does not change with the day it was built.
    book.properties.created = book.properties.modified = datetime(2026, 1, 1)
    book.save(path)


# -- services agreement (PDF) --------------------------------------------------------------------

AGREEMENT_PAGES = [
    [
        "MASTER SERVICES AGREEMENT",
        "Halden Systems Ltd and the Customer named in the Order Form",
        "",
        "1. Term",
        "1.1 The initial term is 12 months from the start date in the Order Form.",
        "1.2 The agreement renews for further 12-month terms unless either party",
        "gives written notice at least 60 days before the end of the current term.",
        "",
        "2. Seats",
        "2.1 The Customer may add seats at any time at the price of the current",
        "price list. Seats can be removed only at renewal.",
        "2.2 Prices are fixed for the initial term.",
    ],
    [
        "3. Payment",
        "3.1 Invoices are payable within 30 days of the invoice date.",
        "3.2 Late payments carry simple interest of 1.5% per month on the overdue",
        "amount, counted from the due date. Interest is not compounded.",
        "3.3 If an invoice is more than 45 days overdue, Halden Systems may suspend",
        "the service after 10 days written notice.",
        "3.4 Annual plans are invoiced in advance; monthly plans on the first day",
        "of each month.",
        "",
        "4. Data",
        "4.1 Customer data is stored in the European Union.",
        "4.2 After the agreement ends, the Customer can export its data for 30 days.",
    ],
    [
        "5. Service levels",
        "5.1 Halden Systems targets 99.9% monthly uptime for the Relay service.",
        "5.2 If monthly uptime falls below the target, the Customer receives one",
        "service credit on that month's fee, from the band the uptime falls in:",
        "99.0% up to but not including 99.9%: 10% credit",
        "95.0% up to but not including 99.0%: 25% credit",
        "below 95.0%: 50% credit",
        "Credits from different bands are not added together.",
        "5.3 Service credits are the Customer's only remedy for missed uptime.",
        "",
        "6. Liability",
        "6.1 Each party's total liability is capped at the fees paid in the",
        "12 months before the claim.",
        "6.2 This agreement is governed by the laws of Ireland.",
    ],
]


def _pdf_string(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _write_pdf(path: Path, pages: list[list[str]]) -> None:
    count = len(pages)
    kids = " ".join(f"{4 + i * 2} 0 R" for i in range(count))
    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {count} >>\nendobj\n".encode(),
        b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]
    for i, lines in enumerate(pages):
        page_id, stream_id = 4 + i * 2, 5 + i * 2
        body = "".join(f"({_pdf_string(line)}) Tj T*\n" for line in lines)
        stream = f"BT /F1 11 Tf 14 TL 72 740 Td\n{body}ET".encode("latin-1")
        objects.append(
            f"{page_id} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {stream_id} 0 R >>\nendobj\n".encode()
        )
        objects.append(
            f"{stream_id} 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode()
            + stream
            + b"\nendstream\nendobj\n"
        )
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)
    xref = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.extend(f"{offset:010d} 00000 n \n".encode())
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    path.write_bytes(bytes(out))


# -- product sheet (Word) ------------------------------------------------------------------------

PRODUCT_SHEET_INTRO = [
    "Relay Room and Relay Room Plus",
    "Conference devices for Relay, made by Halden Systems. Prices in EUR, VAT not included.",
    "Both devices work with every Relay plan. A Relay Room needs no seat of its own.",
]

# (spec, Relay Room, Relay Room Plus)
PRODUCT_SPECS = [
    ("Price per device", "EUR 690", "EUR 890"),
    ("Microphones", "4", "6"),
    ("Voice pickup range", "5 m", "8 m"),
    ("Recommended room size", "up to 8 people", "up to 16 people"),
    ("Camera", "1080p, 90 degree field of view", "4K, 120 degree field of view"),
    ("Weight", "1.2 kg", "1.6 kg"),
    ("Warranty", "2 years", "3 years"),
    ("Power", "USB-C, 15 W", "USB-C, 30 W"),
]

PRODUCT_SHEET_NOTES = [
    "Volume pricing: 10 or more devices of the same model on one order get 8% off the device price.",
    "Devices ordered by 12:00 CET on a working day ship the same day.",
    # Written the Italian way on purpose: 1.140 here is one thousand one hundred and forty
    # (EUR 890 for the device + EUR 250 for the setup visit in the 2026 price list).
    "Listino Italia: Relay Room Plus con visita di installazione, EUR 1.140 (IVA esclusa).",
]

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _w_paragraph(text: str) -> str:
    return f'<w:p><w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>'


def _w_table(rows: list[tuple[str, ...]]) -> str:
    cells = "".join(
        "<w:tr>" + "".join(f"<w:tc>{_w_paragraph(cell)}</w:tc>" for cell in row) + "</w:tr>"
        for row in rows
    )
    return f"<w:tbl>{cells}</w:tbl>"


def _write_docx(path: Path) -> None:
    body = (
        "".join(_w_paragraph(line) for line in PRODUCT_SHEET_INTRO)
        + _w_table([("", "Relay Room", "Relay Room Plus"), *PRODUCT_SPECS])
        + "".join(_w_paragraph(line) for line in PRODUCT_SHEET_NOTES)
    )
    parts = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>"
        ),
        "_rels/.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/>'
            "</Relationships>"
        ),
        "word/document.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:document xmlns:w="{_W_NS}"><w:body>{body}</w:body></w:document>'
        ),
    }
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        for name, content in parts.items():
            info = ZipInfo(name, date_time=FIXED_TIME)
            info.compress_type = ZIP_DEFLATED
            archive.writestr(info, content)


def build(target: Path = DOCUMENTS) -> list[Path]:
    """Write the binary documents into `target` and return their paths."""
    target.mkdir(parents=True, exist_ok=True)
    paths = {
        "xlsx26": target / "price-list-2026.xlsx",
        "xlsx25": target / "price-list-2025.xlsx",
        "pdf": target / "master-services-agreement.pdf",
        "docx": target / "product-sheet.docx",
    }
    _write_price_list(paths["xlsx26"], PRICE_LIST_2026, 2026)
    _write_price_list(paths["xlsx25"], PRICE_LIST_2025, 2025)
    _write_pdf(paths["pdf"], AGREEMENT_PAGES)
    _write_docx(paths["docx"])
    return list(paths.values())


if __name__ == "__main__":
    for written in build():
        print(f"wrote {written.relative_to(HERE.parents[2])}")
