"""Exercise the call path without a network, credentials or saved preferences."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from copilot import providers
from copilot.answer import Answer, Prepared, PreparedCopilot, Style, instructions
from copilot.claude_code import GATE, gate
from copilot.pipeline import respond
from evals.faithfulness import build_copilot


def test_default_keeps_the_existing_answer_and_gate():
    assert "That is not in our plan yet." in instructions("a meeting", Style())
    assert gate(Style()) == GATE


@pytest.mark.parametrize("language", ["English", "Italian", "German"])
def test_quiet_instructions_replace_the_fallback(language):
    style = Style(quiet_when_unsure=True, language=language)
    prompt = instructions("a meeting", style)
    assert "That is not in our plan yet." not in prompt
    assert "reply exactly SKIP" in prompt
    assert language in prompt
    assert "If unsure" in gate(style)


def test_eval_uses_the_same_local_model_prompt_as_the_app():
    service = providers.provider("ollama")
    copilot = build_copilot(service, None, "example", "sheet", quiet=True)
    assert "If unsure" in copilot.system
    assert "That is not in our plan yet." not in copilot.system


def reply(text):
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)])


@pytest.mark.parametrize("quiet, expected", [(True, None), (False, "NEW")])
def test_unclear_classification(quiet, expected):
    api = Mock()
    api.messages.create.return_value = reply("?")
    copilot = PreparedCopilot("sheet", api=api, style=Style(quiet_when_unsure=quiet))
    assert copilot.classify("Right...") == expected
    prompt = api.messages.create.call_args.kwargs["system"]
    assert ("choose NO." in prompt) == quiet
    assert ("choose NEW." in prompt) != quiet


def test_preparation_removes_skips_before_numbering():
    api = Mock()
    api.messages.create.side_effect = [reply("SKIP"), reply("SAY: Ten"), reply("1")]
    copilot = PreparedCopilot("sheet", api=api, style=Style(quiet_when_unsure=True))
    prepared = copilot.prepare(["Unknown?", "Price?"], workers=1)
    assert prepared == [Prepared("Price?", "SAY: Ten")]
    assert copilot.classify("And the price?") == prepared[0]
    assert "1. Price?" in api.messages.create.call_args.kwargs["system"]


@pytest.mark.parametrize("gated", [False, True])
def test_split_skip_never_opens_a_card(gated):
    def answer(line, before=""):
        yield from ["    ", "s", "Ki", "P"]
        yield Answer(line, "    sKiP", 0, 0)

    copilot = SimpleNamespace(style=Style(quiet_when_unsure=True), gatekeeps=gated,
                              classify=lambda *args: "NEW", answer=answer)
    assert [event.kind for event in respond(copilot, "Limit?")] == ["dropped"]


def test_direct_question_survives_the_classifier_and_streams():
    def answer(line):
        yield from ["S", "AY: Ten"]
        yield Answer(line, "SAY: Ten", 0, 0)

    copilot = SimpleNamespace(style=Style(quiet_when_unsure=True), classify=lambda *args: None,
                              answer=Mock(side_effect=answer))
    events = list(respond(copilot, "How many?", asked=True))
    copilot.answer.assert_called_once_with("Question asked directly: How many?")
    assert events[-1].kind == "live-done"
    assert "".join(e.text for e in events if e.kind == "live-chunk") == "SAY: Ten"


@pytest.mark.parametrize("gated", [False, True])
@pytest.mark.parametrize("line", [
    "I’m reading the slide: “When do we ship?”",
    "FAQ: Domanda 5: Dove si trova l'ufficio?",
    "Ist der Vertrag gültig? Ja, er gilt noch.",
    "Who wouldn't want a shorter meeting?",
    "Mi sentite? Dicevo che abbiamo finito.",
    "Hört ihr mich? Ich erklärte gerade den Ablauf.",
    "CAN YOU HEAR ME?   I was saying the vote is over.",
])
def test_quiet_non_requests_never_start_a_model_call(gated, line):
    copilot = SimpleNamespace(style=Style(quiet_when_unsure=True), gatekeeps=gated,
                              classify=Mock(), answer=Mock())
    assert [event.kind for event in respond(copilot, line)] == ["dropped"]
    copilot.classify.assert_not_called()
    copilot.answer.assert_not_called()


@pytest.mark.parametrize("line", [
    "Can you hear me? What is the deadline?",
    "Can you hear me? Please explain the new policy.",
    "Mi sentite e quanto costa il biglietto?",
    "Hört ihr mich? Und der Preis?",
    "I wonder whether the offer still stands.",
    "And next quarter?",
    "It says we're late. What changed?",
    "FAQ updates are due. Who owns them?",
    "Tell me the total",
    "Question 2: What will we need?",
    'It says "pending" on the form. What happens next?',
    "Who would prefer the earlier flight?",
])
def test_quiet_preserves_requests(line):
    answer = Mock(return_value=iter([Answer(line, "SAY: Friday", 0, 0)]))
    copilot = SimpleNamespace(style=Style(quiet_when_unsure=True), gatekeeps=True, answer=answer)
    assert list(respond(copilot, line))[-1].kind == "live-done"


@pytest.mark.parametrize("quiet, asked", [(False, False), (True, True)])
def test_default_and_direct_input_bypass_quiet_filter(quiet, asked):
    line = "FAQ, Question 7: What is the rate?"
    answer = Mock(return_value=iter([Answer(line, "SAY: Five percent", 0, 0)]))
    copilot = SimpleNamespace(style=Style(quiet_when_unsure=quiet), gatekeeps=True, answer=answer)
    assert list(respond(copilot, line, asked=asked))[-1].kind == "live-done"


def test_quiet_eval_and_call_put_evidence_check_after_history():
    copilot = build_copilot(providers.provider("ollama"), None, "example", "Our terms", quiet=True)
    copilot.remember("When do we ship?", "SAY: In June.")
    sent = "Answer the information request"

    def iter_stream():
        yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="SKIP"))])

    copilot._call = Mock(side_effect=lambda *args: iter_stream())
    result = list(copilot.answer("And the warranty?"))[-1]
    assert result.text == "SKIP"
    prompt = copilot._call.call_args.args[0]
    assert prompt.index("In June") < prompt.index(sent) < prompt.index("And the warranty?")
    assert "Examples (invented figures" not in copilot.system
    assert "19%" not in copilot.system
    assert copilot._call.call_count == 1
    list(copilot.answer("And the warranty?", asked=True))
    direct = copilot._call.call_args.args[0]
    assert sent not in direct
    assert "never reply SKIP" in direct


def test_default_heard_line_is_unchanged():
    from copilot.claude_code import last_line

    assert last_line("And shipping?", "Okay.", False) == "Line before: Okay.\nLast line heard: And shipping?"


@pytest.mark.parametrize("line", [
    "I would be interested in the return period.",
    "Can you hear me, and when does the train leave?",
    "Vorrei sapere se è inclusa la consegna.",
    "Mi sentite bene e quando scade la garanzia?",
    "Mich würde interessieren, wer den Versand bezahlt.",
    "Hört ihr mich und wann öffnet das Büro?",
])
def test_indirect_and_mixed_requests_keep_the_evidence_check(line):
    copilot = build_copilot(providers.provider("ollama"), None, "example", "Terms", quiet=True)

    def stream(*args):
        yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="SKIP"))])

    copilot._call = Mock(side_effect=stream)
    assert [event.kind for event in respond(copilot, line)] == ["dropped"]
    assert copilot._call.call_count == 1
    message = copilot._call.call_args.args[0]
    assert message.startswith("Information requested: ")
    assert "no evidence" in message and "never reply SKIP" not in message
    assert message.endswith("output only SKIP.")


@pytest.mark.parametrize("line, expected", [
    ("I’d like to know whether refunds exclude tax.", "whether refunds exclude tax."),
    ("Mi chiedo se il rinnovo sia gratuito.", "se il rinnovo sia gratuito."),
    ("Ich frage mich, ob das im Mai noch gilt.", "ob das im Mai noch gilt."),
    ("Can everyone hear me, and which routes run on holidays?", "which routes run on holidays?"),
    ("Mi sentite e quanto costa il rinnovo?", "quanto costa il rinnovo?"),
    ("Hört ihr mich und gilt das auch für Kinder?", "gilt das auch für Kinder?"),
])
def test_focus_preserves_scope_and_respects_explicit_input(line, expected):
    from copilot.claude_code import ASKED, last_line

    prompt = last_line(line, "Prior turn", False, quiet=True)
    assert prompt.startswith("Line before: Prior turn\nInformation requested: " + expected + "\n")
    assert last_line(line, "", False) == "Last line heard: " + line
    assert last_line(line, "", True, quiet=True) == ASKED + line


@pytest.mark.parametrize("line", [
    "Can you hear me?", "I wonder.", "They asked if I wonder whether it works.",
    "Mi sentite? Dicevo che abbiamo finito.", "Ich frage mich selbst.",
    "Who can tell me the price?", "I am not interested in the renewal.",
    "I am interested in hiking.", "I wonder about that sometimes.",
])
def test_other_lines_keep_normal_question_check(line):
    from copilot.claude_code import last_line

    assert last_line(line, "", False, quiet=True).endswith("Last line heard: " + line)
