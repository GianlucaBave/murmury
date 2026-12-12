"""Tests for the RTF text reader."""

import pytest

from copilot.material import _rtf, as_prompt, load


def test_rtf_textedit_style_document_keeps_text_and_skips_destinations(tmp_path):
    path = tmp_path / "notes.rtf"
    path.write_bytes(
        rb"{\rtf1\ansi\ansicpg1252\deff0\uc1"
        rb"{\fonttbl{\f0\fnil Helvetica;}}"
        rb"{\colortbl;\red0\green0\blue0;}"
        rb"{\stylesheet{\s0 Normal;}}"
        rb"{\info{\title Hidden metadata}}"
        rb"{\pict\pngblip hidden image data}"
        rb"{\*\generator TextEdit;}"
        rb"\pard\f0\fs24 First\tab second\par "
        rb"caf\'e9 / caf\u233?\par "
        rb"A {\b formatted} \{literal\} and \\ backslash}"
    )

    assert _rtf(path) == (
        "First\tsecond\n"
        "café / café\n"
        "A formatted {literal} and \\ backslash"
    )


def test_rtf_decodes_escaped_bytes_in_the_scoped_code_page(tmp_path):
    path = tmp_path / "codepage.rtf"
    path.write_bytes(rb"{\rtf1\ansi\ansicpg1252 caf\'e9 {\ansicpg1251\'e6} end}")

    assert _rtf(path) == "café ж end"


def test_rtf_skips_binary_payload_in_pict_destination(tmp_path):
    path = tmp_path / "picture.rtf"
    path.write_bytes(
        rb"{\rtf1{\pict\bin8 " + b"{\\}\\{x}}" + rb"}Visible text}"
    )

    assert _rtf(path) == "Visible text"


def test_rtf_rejects_truncated_binary_payload(tmp_path):
    path = tmp_path / "truncated.rtf"
    path.write_bytes(rb"{\rtf1{\pict\bin8 abc}")

    with pytest.raises(ValueError, match="invalid RTF binary data length"):
        _rtf(path)


def test_load_routes_rtf_to_parser_and_prompt(tmp_path):
    path = tmp_path / "notes.RTF"
    path.write_bytes(rb"{\rtf1\ansi Plain text\par next}")

    [source] = load([path])

    assert source.kind == "rtf"
    assert source.text == "Plain text\nnext"
    assert source.warning is None
    assert as_prompt([source]) == (
        '<source name="notes.RTF" kind="rtf">\n'
        "Plain text\nnext\n"
        "</source>"
    )


def test_malformed_rtf_does_not_stop_loading_other_files(tmp_path):
    broken = tmp_path / "broken.rtf"
    valid = tmp_path / "notes.txt"
    broken.write_bytes(rb"{\rtf1 unfinished")
    valid.write_text("Valid text", encoding="utf-8")

    sources = load([broken, valid])

    assert sources[0].kind == "rtf"
    assert sources[0].text == ""
    assert sources[0].warning == "could not read RTF"
    assert sources[1].kind == "text"
    assert sources[1].text == "Valid text"
    assert sources[1].warning is None


def test_empty_rtf_has_no_text(tmp_path):
    path = tmp_path / "empty.rtf"
    path.write_bytes(b"")

    assert _rtf(path) == ""


@pytest.mark.parametrize(
    "contents",
    [
        rb"{\rtf1\ansi unfinished",
        rb"{\rtf1 invalid \'xz}",
        rb"{\rtf1 unmatched}}",
    ],
)
def test_malformed_rtf_raises_value_error(tmp_path, contents):
    path = tmp_path / "broken.rtf"
    path.write_bytes(contents)

    with pytest.raises(ValueError):
        _rtf(path)
