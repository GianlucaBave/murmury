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
