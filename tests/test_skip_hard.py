from collections import Counter

from evals import skip as s


HARD_LINES = s.FIXTURES / "skip-lines-hard.json"
EXPECTED_LANGUAGES = {"en": 8, "it": 3, "de": 3}
EXPECTED_KINDS = {
    "reading aloud",
    "indirect questions",
    "rhetorical questions",
    "audio checks inside a longer line",
}


def test_hard_fixture_loads_with_expected_document_and_total():
    document, lines = s.load(HARD_LINES)

    assert document.name == "product-a.md"
    assert len(lines) == 56


def test_hard_fixture_has_expected_language_counts():
    _, lines = s.load(HARD_LINES)

    assert Counter(line.lang for line in lines) == {
        "en": 32,
        "it": 12,
        "de": 12,
    }


def test_hard_fixture_has_exactly_four_required_kinds():
    _, lines = s.load(HARD_LINES)

    assert {line.kind for line in lines} == EXPECTED_KINDS


def test_every_kind_has_expected_count_per_language():
    _, lines = s.load(HARD_LINES)

    for kind in EXPECTED_KINDS:
        counts = Counter(line.lang for line in lines if line.kind == kind)
        assert counts == EXPECTED_LANGUAGES, f"Incorrect counts for {kind}"


def test_each_kind_has_expected_answer():
    _, lines = s.load(HARD_LINES)

    expected_results = {
        "reading aloud": {s.SKIP},
        "indirect questions": {s.ANSWER},
        "rhetorical questions": {s.SKIP},
    }

    for kind, expected in expected_results.items():
        actual = {
            line.expect for line in lines if line.kind == kind
        }
        assert actual == expected, f"Unexpected expectations for {kind}"


def test_audio_checks_include_both_skip_and_answer_examples():
    _, lines = s.load(HARD_LINES)

    audio_checks = [
        line for line in lines
        if line.kind == "audio checks inside a longer line"
    ]

    assert any(line.expect == s.SKIP for line in audio_checks)
    assert any(line.expect == s.ANSWER for line in audio_checks)


def test_hard_fixture_lines_have_valid_languages_and_expectations():
    _, lines = s.load(HARD_LINES)

    assert all(line.lang in EXPECTED_LANGUAGES for line in lines)
    assert all(line.expect in {s.ANSWER, s.SKIP} for line in lines)
    assert all(line.text.strip() for line in lines)
    assert len({line.text for line in lines}) == len(lines)


def test_language_summary_reports_correct_counts_and_accuracy():
    results = [
        s.Result(
            s.Line("A greeting", s.SKIP, "greeting", lang="it"),
            answered=True,
            seconds=0.2,
            shown="Hello!",
        ),
        s.Result(
            s.Line("A question", s.ANSWER, "question", lang="it"),
            answered=False,
            seconds=0.4,
            shown="",
        ),
    ]

    row = s.summarise_language("test-model", "it", results)

    assert row == [
        "test-model",
        "it",
        "1/1",
        "1/1",
        "0.0%",
        "0.40 s",
        "0.20 s",
    ]


def test_language_tables_use_seven_columns():
    row = ["test-model", "de", "1/2", "0/3", "80.0%", "0.40 s", "0.20 s"]

    text_output = s.table([row], s.LANGUAGE_COLUMNS)
    markdown_output = s.markdown_table([row], s.LANGUAGE_COLUMNS)

    assert "Language" in text_output
    assert "German" not in text_output
    assert "| Language |" in markdown_output
    assert "| test-model | de |" in markdown_output
    assert len(s.LANGUAGE_COLUMNS) == 7


def test_original_summary_keeps_six_columns():
    assert len(s.COLUMNS) == 6
