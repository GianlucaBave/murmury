import threading

import pytest

from copilot.answer import Answer, Prepared
from copilot.pipeline import respond, respond_gated


class NotAQuestion:
    gatekeeps = False

    def __init__(self):
        self.release = threading.Event()
        self.finished = threading.Event()
        self.completed = threading.Event()
        self.generated = []

    def classify(self, line, before=""):
        return None

    def answer(self, line):
        try:
            yield "first"
            self.release.wait(2)
            for part in ("second", "third", "fourth"):
                self.generated.append(part)
                yield part
            yield Answer(line, "firstsecondthirdfourth", 0.0, 0.0)
            self.completed.set()
        finally:
            self.finished.set()


class NewQuestion:
    gatekeeps = False

    def __init__(self):
        self.ready = threading.Event()

    def classify(self, line, before=""):
        self.ready.set()
        return "NEW"

    def answer(self, line):
        self.ready.wait(2)
        yield "The answer "
        yield "is forty-two."
        yield Answer(line, "The answer is forty-two.", 0.0, 0.0)


class PreparedAnswer:
    gatekeeps = False

    def __init__(self, prepared):
        self.prepared = prepared
        self.ready = threading.Event()

    def classify(self, line, before=""):
        self.ready.set()
        return self.prepared

    def answer(self, line):
        self.ready.wait(2)
        yield "The live "
        yield "answer."
        yield Answer(line, "The live answer.", 0.0, 0.0)


class AnswerFinishesFirst:
    gatekeeps = False

    def __init__(self, verdict):
        self.verdict = verdict
        self.exhausted = threading.Event()

    def classify(self, line, before=""):
        self.exhausted.wait(2)
        return self.verdict

    def answer(self, line):
        yield "Finished "
        yield "early."
        yield Answer(line, "Finished early.", 0.0, 0.0)
        self.exhausted.set()


class GatedSkip:
    gatekeeps = True

    def answer(self, line, before=""):
        yield "SK"
        yield "IP"
        yield Answer(line, "SKIP", 0.0, 0.0)


def test_a_line_that_is_not_a_question_is_dropped_and_the_answer_stops():
    copilot = NotAQuestion()

    shown = list(respond(copilot, "Thanks everyone, let's get started."))

    assert [show.kind for show in shown] == ["dropped"]
    copilot.release.set()
    assert copilot.finished.wait(2)
    assert not copilot.completed.is_set()
    assert "third" not in copilot.generated and "fourth" not in copilot.generated


def test_a_new_question_streams_the_live_answer_then_completes():
    shown = list(respond(NewQuestion(), "How long is your runway?"))

    assert [show.kind for show in shown][-1] == "live-done"
    assert all(show.kind == "live-chunk" for show in shown[:-1])
    assert "".join(show.text for show in shown if show.kind == "live-chunk") == "The answer is forty-two."
    assert shown[-1].text == "The answer is forty-two."


def test_a_prepared_answer_is_shown_first_then_the_live_answer_completes():
    prepared = Prepared("How long is your runway?", "SAY: Fifteen months.")

    shown = list(respond(PreparedAnswer(prepared), "How long is your runway?"))

    assert [show.kind for show in shown] == ["prepared", "live-done"]
    assert shown[0].text == "SAY: Fifteen months."
    assert shown[1].text == "The live answer."


@pytest.mark.parametrize("verdict, expected_kinds", [
    ("NEW", ["live-chunk", "live-done"]),
    (Prepared("How long is your runway?", "SAY: Fifteen months."), ["prepared", "live-done"]),
])
def test_an_answer_that_finishes_before_the_check_waits_for_the_verdict(verdict, expected_kinds):
    shown = list(respond(AnswerFinishesFirst(verdict), "How long is your runway?"))

    assert [show.kind for show in shown] == expected_kinds
    if verdict == "NEW":
        assert "".join(show.text for show in shown if show.kind == "live-chunk") == "Finished early."
    else:
        assert shown[0].text == "SAY: Fifteen months."
    assert shown[-1].text == "Finished early."


def test_a_gated_answer_that_starts_with_skip_is_dropped():
    shown = list(respond_gated(GatedSkip(), "Thanks everyone, let's get started."))

    assert [show.kind for show in shown] == ["dropped"]


def test_a_typed_question_is_answered_even_when_the_check_says_it_is_not_one():
    copilot = NotAQuestion()
    copilot.release.set()
    shown = list(respond(copilot, "And the runway again?", asked=True))
    assert shown[-1].kind == "live-done" and shown[-1].text == "firstsecondthirdfourth"
