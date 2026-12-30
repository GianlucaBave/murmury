"""Tests for evals/tripwire.py: where the threshold comes from, and how the two stages are counted. No model."""

import json

import pytest

from evals import tripwire
from evals.detect import HELDOUT
from evals.skip import ANSWER, HARD_LINES, LINES, SKIP, Line, Result, load


def line(text, expect=ANSWER, lang="en"):
    return Line(text, expect, "question", "", lang)


@pytest.fixture(scope="module")
def training():
    return load(LINES)[1]


@pytest.fixture(scope="module")
def built(training):
    return tripwire.build(training)


def test_the_threshold_drops_no_unseen_training_question(training, built):
    scores = tripwire.unseen_scores(training)
    questions = [value for value, entry in zip(scores, training) if entry.expect == ANSWER]
    assert min(questions) == built.threshold
    decisions = tripwire.training_decisions(training, built.threshold)
    assert all(decisions[entry] for entry in training if entry.expect == ANSWER)
    assert not all(decisions.values())  # it stops something, or it is not a filter


def test_unseen_scores_come_from_a_classifier_that_never_saw_the_line(training, monkeypatch):
    seen = []
    monkeypatch.setattr(tripwire, "train", lambda lines: seen.append(set(lines)) or len(seen) - 1)
    monkeypatch.setattr(tripwire, "score", lambda number, entry: float(entry in seen[number]))
    assert tripwire.unseen_scores(training) == [0.0] * len(training)
    assert len(seen) == 5


def test_unseen_scores_keep_the_order_of_the_lines(monkeypatch):
    lines = [line(str(number)) for number in range(13)]
    monkeypatch.setattr(tripwire, "train", lambda lines: None)
    monkeypatch.setattr(tripwire, "score", lambda weights, entry: float(entry.text))
    assert tripwire.unseen_scores(lines) == [float(number) for number in range(13)]


def test_only_the_training_file_is_read_to_build_the_tripwire(monkeypatch, capsys):
    built_from, build = [], tripwire.build
    monkeypatch.setattr(tripwire, "build", lambda lines: built_from.extend(lines) or build(lines))
    assert tripwire.main([]) == 0
    capsys.readouterr()
    assert built_from == load(LINES)[1]
    others = set(load(HELDOUT)[1]) | set(load(HARD_LINES)[1])
    assert not others & set(built_from)


def test_training_lines_without_a_question_are_refused():
    with pytest.raises(ValueError, match="needs an answer"):
        tripwire.build([line(f"hello {number}", SKIP) for number in range(10)])


def test_a_language_without_training_lines_is_always_sent_on(built):
    assert built.languages == {"en"}
    small_talk = "Thanks everyone, have a nice weekend."
    assert not built.fires(line(small_talk, SKIP))
    assert not built.sends_on(line(small_talk, SKIP))
    assert built.sends_on(line(small_talk, SKIP, "de"))


def test_a_dropped_question_is_counted_for_its_own_language():
    lines = [line("a"), line("b", SKIP), line("c", ANSWER, "it"), line("d", ANSWER, "it"), line("e", SKIP, "it")]
    rows = tripwire.gate_rows("set", lines, lambda entry: True, lambda entry: entry.text in "ad")
    assert rows == [["set", "en", "0/1", "2/2", "0/1", "1/2"],
                    ["set", "it", "0/2", "3/3", "1/2", "1/3"]]


def test_a_stopped_line_costs_only_the_tripwire_and_shows_nothing():
    stopped, sent = line("stopped"), line("sent")
    results = [Result(stopped, True, 2.0, "text"), Result(sent, True, 3.0, "text")]
    both = tripwire.two_stage(results, lambda entry: entry is sent, lambda entry: 0.5)
    assert both == [Result(stopped, False, 0.5, ""), Result(sent, True, 3.5, "text")]
    assert both[0].false_skip  # a real question the tripwire stops is lost


def test_the_rows_count_both_mistakes_and_the_wait_on_real_questions():
    results = [Result(line("a"), True, 1.0, "x"), Result(line("b"), False, 9.0, ""),
               Result(line("c", SKIP), True, 5.0, "x"), Result(line("d", SKIP), False, 1.0, "")]
    assert tripwire.mistake_row("set", "en", "gate", results) == ["set", "en", "gate", "1/2", "1/2", "50.0%"]
    assert tripwire.time_row("set", "en", "gate", results, 3) == [
        "set", "en", "gate", "3/4", "16.0 s", "4.00 s", "1.000 s", "1.000 s"]


def test_both_ways_are_counted_from_one_run_of_the_model(monkeypatch, capsys, tmp_path):
    calls = []

    def evaluate(make_copilot, runs, path):
        calls.append(path)
        return [Result(entry, entry.expect == ANSWER, 1.0, "x" if entry.expect == ANSWER else "")
                for entry in load(path)[1]]

    monkeypatch.setattr(tripwire, "evaluate", evaluate)
    out = tmp_path / "results.json"
    assert tripwire.main(["--model", "fake", "--json", str(out)]) == 0
    assert calls == [LINES, HELDOUT, HARD_LINES]
    data = json.loads(out.read_text(encoding="utf-8"))
    assert len(data["model_lines"]) == len(data["tripwire"]) == sum(len(load(path)[1]) for path in calls)
    assert all(entry["sent_on"] for entry in data["tripwire"] if entry["language"] != "en")
    assert "tripwire + model" in capsys.readouterr().out


def test_more_lines_can_be_counted_from_a_file(tmp_path, capsys):
    extra = tmp_path / "my-call.json"
    extra.write_text(json.dumps({"document": "none.md", "lines": [
        {"line": "How much does it cost?", "expect": "answer", "kind": "question"}]}), encoding="utf-8")
    assert tripwire.main(["--lines", str(extra)]) == 0
    assert "my-call" in capsys.readouterr().out
