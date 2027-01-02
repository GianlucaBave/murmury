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


class GatedChunks:
    gatekeeps = True

    def __init__(self, chunks):
        self.chunks = chunks
        self.closed = False
        self.asked_seen = None

    def answer(self, line, before="", asked=False):
        self.asked_seen = asked
        try:
            for chunk in self.chunks:
                yield chunk
        finally:
            self.closed = True


@pytest.mark.parametrize("chunks", [
    ["  S", "K", "I", "P", Answer("hi", "  SKIP", 0.0, 0.0)],
    ["\n", "skip", Answer("hi", "\nskip", 0.0, 0.0)],
    ["  Skip", Answer("hi", "  Skip", 0.0, 0.0)],
    ["SKIP", " (small talk)", Answer("hi", "SKIP (small talk)", 0.0, 0.0)],
    ["SKIP: not a question", Answer("hi", "SKIP: not a question", 0.0, 0.0)],
    ["SKIP", ", thanks", Answer("hi", "SKIP, thanks", 0.0, 0.0)],
    ["SKIP", ".", " extra ignored", Answer("hi", "SKIP. extra ignored", 0.0, 0.0)],
    ["SKIP", "—", "greeting", Answer("hi", "SKIP—greeting", 0.0, 0.0)],
    ["  SKIP", "\n", "trailing", Answer("hi", "  SKIP\ntrailing", 0.0, 0.0)],
])
def test_gated_skip_with_leading_whitespace_or_punctuation_never_leaks_chunks(chunks):
    copilot = GatedChunks(chunks)
    shown = list(respond_gated(copilot, "Thanks everyone."))
    assert [show.kind for show in shown] == ["dropped"]
    assert copilot.closed


def test_gated_real_answer_with_leading_whitespace_streams_in_order():
    copilot = GatedChunks(["  Hi", ", the", " price is $10.", Answer("price?", "  Hi, the price is $10.", 0.0, 0.0)])
    shown = list(respond_gated(copilot, "What is the price?"))
    assert [show.kind for show in shown] == ["live-chunk", "live-chunk", "live-chunk", "live-done"]
    assert "".join(show.text for show in shown if show.kind == "live-chunk") == "  Hi, the price is $10."
    assert shown[-1].text == "  Hi, the price is $10."


@pytest.mark.parametrize("chunks, expected", [
    (["Skipping", " that step saves 2s.", Answer("how?", "Skipping that step saves 2s.", 0.0, 0.0)],
     "Skipping that step saves 2s."),
    (["SKIPPING", " that step saves 2s.", Answer("how?", "SKIPPING that step saves 2s.", 0.0, 0.0)],
     "SKIPPING that step saves 2s."),
    (["Skip", " ", "the intro", " slide.", Answer("what?", "Skip the intro slide.", 0.0, 0.0)],
     "Skip the intro slide."),
    (["Skip", ", wait until Q2.", Answer("when?", "Skip, wait until Q2.", 0.0, 0.0)],
     "Skip, wait until Q2."),
    (["skip", " the first item.", Answer("what?", "skip the first item.", 0.0, 0.0)],
     "skip the first item."),
    (["SKIP2", " is the code.", Answer("what?", "SKIP2 is the code.", 0.0, 0.0)],
     "SKIP2 is the code."),
])
def test_gated_answers_starting_with_skip_words_are_not_dropped(chunks, expected):
    copilot = GatedChunks(chunks)
    shown = list(respond_gated(copilot, "What should we do?"))
    assert [show.kind for show in shown][-1] == "live-done"
    assert "".join(show.text for show in shown if show.kind == "live-chunk") == expected
    assert shown[-1].text == expected


@pytest.mark.parametrize("chunks, expected", [
    (["Skip", " the intro slide.", Answer("what?", "Skip the intro slide.", 0.0, 0.0)],
     "Skip the intro slide."),
    (["SKIP", " the intro slide.", Answer("what?", "SKIP the intro slide.", 0.0, 0.0)],
     "SKIP the intro slide."),
])
def test_gated_direct_question_keeps_answers_starting_with_skip(chunks, expected):
    copilot = GatedChunks(chunks)
    shown = list(respond_gated(copilot, "Which slide should I drop?", asked=True))
    assert copilot.asked_seen is True
    assert [show.kind for show in shown][-1] == "live-done"
    assert "".join(show.text for show in shown if show.kind == "live-chunk") == expected
    assert shown[-1].text == expected


@pytest.mark.parametrize("chunks", [
    ["SKIP", Answer("what?", "SKIP", 0.0, 0.0)],
    ["  S", "K", "I", "P", Answer("what?", "  SKIP", 0.0, 0.0)],
    ["  SKIP", "\n", Answer("what?", "  SKIP\n", 0.0, 0.0)],
])
def test_gated_direct_question_still_drops_exact_skip(chunks):
    copilot = GatedChunks(chunks)
    shown = list(respond_gated(copilot, "Can you answer this?", asked=True))
    assert copilot.asked_seen is True
    assert [show.kind for show in shown] == ["dropped"]
    assert copilot.closed


def test_gated_stream_ending_without_answer_object_flushes_or_drops():
    assert [(s.kind, s.text) for s in respond_gated(GatedChunks(["  S", "K"]), "hi")] == [("live-chunk", "  SK")]
    assert [(s.kind, s.text) for s in respond_gated(GatedChunks(["  SK", "IP"]), "hi")] == [("dropped", "")]
    assert [(s.kind, s.text) for s in respond_gated(GatedChunks(["SKIP", " (small talk)"]), "hi")] == [("dropped", "")]
    assert [(s.kind, s.text) for s in respond_gated(GatedChunks(["  S", "K"]), "hi", asked=True)] == [("live-chunk", "  SK")]
    assert [(s.kind, s.text) for s in respond_gated(GatedChunks(["  SK", "IP"]), "hi", asked=True)] == [("dropped", "")]


@pytest.mark.parametrize("chunks", [
    ("SKIP", "\n", "should not generate"),
    ("SKIP", ": not a question", "should not generate"),
    ("SKIP", " (small talk)", "should not generate"),
])
def test_gated_skip_stops_stream_immediately_on_terminator(chunks):
    yielded = []

    class TrackingGated:
        gatekeeps = True

        def answer(self, line, before="", asked=False):
            for chunk in chunks:
                yielded.append(chunk)
                yield chunk

    shown = list(respond_gated(TrackingGated(), "Okay thanks."))
    assert [show.kind for show in shown] == ["dropped"]
    assert "should not generate" not in yielded
