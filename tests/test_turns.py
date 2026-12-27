"""Which lines are one question (copilot/turns.py), and how a line that never ends is cut (listen.LineCutter)."""

import numpy as np
import pytest

from copilot.audio import FRAME, SAMPLE_RATE
from copilot.listen import LineCutter
from copilot.turns import CONTEXT_CHARACTERS, QUESTION_SECONDS, Turns, unfinished
from tests.test_streaming import Rig, loud, quiet


def say(turns: Turns, *lines: str, start: float = 0.0, seconds: float = 2.0, pause: float = 1.0) -> list:
    out = []
    for line in lines:
        out.append(turns.add(line, start, start + seconds))
        start += seconds + pause
    return out


@pytest.mark.parametrize("first, second", [
    ("And what would it cost for", "50 people in two offices?"),
    ("Quanto costerebbe per", "50 persone in due sedi?"),
    ("Was würde es kosten, wenn wir", "50 Leute haben?"),
    ("So the price is...", "What was it again?"),
    ("What does it cost?", "for 50 people, I mean."),
    ("What would the Pro plan cost us?", "50 people in two offices?"),
    ("How long does it take?", "To move all our data to your system?"),
    ("Possiamo disdire il contratto?", "Prima della fine dell'anno?"),
    ("Können wir den Vertrag kündigen.", "Vor dem Ende des ersten Jahres?"),
])
def test_a_question_split_by_a_pause_is_one_question(first, second):
    turns = say(Turns(), first, second, pause=4)
    assert [t.continued for t in turns] == [False, True]
    assert turns[-1].text == f"{first} {second}"


def test_a_new_question_right_after_gets_its_own_card_and_the_context():
    turns = say(Turns(), "What does the Pro plan cost?", "How long is the warranty?", "And for the Basic plan?", pause=0.5)
    assert [t.continued for t in turns] == [False, False, False]
    assert turns[-1].text == "And for the Basic plan?"
    assert turns[-1].before == "How long is the warranty?"


def test_a_long_pause_ends_even_an_unfinished_line():
    assert not say(Turns(), "And what about the", "Thanks everyone", pause=6)[-1].continued


def test_talk_without_full_stops_never_becomes_one_endless_question():
    turns = say(Turns(), *["and then we talked about the plan"] * 100, seconds=3, pause=0.3)
    assert max(len(t.text) for t in turns) < 10 * len("and then we talked about the plan ")
    assert sum(not t.continued for t in turns) >= 100 * 3.3 / QUESTION_SECONDS
    assert max(len(t.before) for t in turns) <= CONTEXT_CHARACTERS
    assert all(t.before.split(" ")[0] in "and then we talked about the plan".split() for t in turns if t.before)


@pytest.mark.parametrize("first, second", [
    ("We have two offices.", "In general we are happy with it."),  # a statement after a statement
    ("What does it cost?", "In our last call you said there would be a discount for the first year."),  # too long
    ("What does it cost?", "And the warranty?"),
    ("Quanto costa?", "Qual è la garanzia?"),
])
def test_a_new_sentence_is_not_taken_for_the_rest_of_a_question(first, second):
    assert not say(Turns(), first, second)[-1].continued


def test_the_window_shows_what_the_finished_line_will_be():
    turns = Turns()
    say(turns, "What would it cost for")
    assert turns.peek("50 people", 3, 4) == "What would it cost for 50 people"
    assert turns.add("50 people?", 3, 4.5).text == "What would it cost for 50 people?"
    assert turns.peek("Next", 5, 6) == "Next"


@pytest.mark.parametrize("text, expected", [("Is it?", False), ("It is.", False), ("“It is.”", False), ("好的。", False),
                                            ("well, the", True), ("so...", True), ("so…", True), ("one,", True)])
def test_unfinished(text, expected):
    assert unfinished(text) is expected


def test_a_line_that_never_ends_is_cut_at_its_quietest_point_and_nothing_is_lost():
    audio = np.full(1500 * FRAME, 0.1, dtype=np.float32)  # 45 s, never silent
    audio += np.arange(len(audio), dtype=np.float32) / len(audio) * 0.01  # so every sample is recognisable
    audio[400 * FRAME:406 * FRAME] *= 0.2  # a breath after 12 s, still above the threshold
    cutter, lines = LineCutter(), []
    for at in range(0, len(audio), FRAME):
        if (line := cutter.feed(audio[at:at + FRAME])) is not None:
            lines.append(line)
    assert 400 * FRAME <= len(lines[0]) <= 406 * FRAME
    assert max(map(len, lines)) <= 15 * SAMPLE_RATE
    assert np.array_equal(np.concatenate([*lines, *cutter.frames]), audio)


def test_after_a_cut_the_next_line_goes_on_from_there(monkeypatch):
    rig = Rig(monkeypatch, np.concatenate([loud(700), quiet(30)]))
    finals = [e for e in rig.events() if e.kind == "final"]
    lengths = [int(e.text.removeprefix("len=")) for e in finals]
    assert len(finals) == 2 and sum(lengths) == 700 * FRAME  # said once: no word lost, none twice
    assert finals[1].started < finals[1].at


def test_words_right_after_a_cut_are_long_enough_to_be_kept():
    cutter, first = LineCutter(), None
    while first is None:
        first = cutter.feed(np.full(FRAME, 0.1, dtype=np.float32))
    assert len(cutter.frames) * FRAME >= 0.6 * SAMPLE_RATE
