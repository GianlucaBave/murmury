import openai
import pytest

from copilot import providers
from copilot.answer import Answer
from copilot.openai_copilot import OpenAICopilot, _reasoning
from copilot.pipeline import respond


@pytest.mark.parametrize("provider_id, model, expected", [
    ("ollama", "qwen3:8b", {"reasoning_effort": "none"}),
    ("custom", "gemma4:12b", {"reasoning_effort": "none"}),
    ("openai", "gpt-5.1-mini", {"reasoning_effort": "none"}),
    ("openai", "gpt-5", {"reasoning_effort": "minimal"}),
    ("openrouter", "openai/gpt-5.2", {"reasoning_effort": "none"}),
    ("gemini", "gemini-2.5-flash", {"reasoning_effort": "none"}),
    ("gemini", "gemini-2.5-pro", {"reasoning_effort": "low"}),
    ("groq", "openai/gpt-oss-120b", {"reasoning_effort": "low"}),
    ("lm-studio", "qwen3-8b", {}),
    ("mistral", "mistral-small-latest", {}),
])
def test_reasoning_asks_for_as_little_thinking_as_the_model_allows(provider_id, model, expected):
    assert _reasoning(provider_id, model) == expected


def test_local_servers_get_time_to_read_long_documents():
    local = OpenAICopilot("", "", providers.provider("ollama"), "local", "gemma3:12b")
    cloud = OpenAICopilot("", "", providers.provider("openai"), "sk-test", "gpt-5.1-mini")
    assert local.client.timeout == 600
    assert cloud.client.timeout == 60


def test_a_refused_field_is_dropped_and_the_call_repeated():
    copilot = OpenAICopilot("", "", providers.provider("ollama"), "local", "gemma3:12b")
    sent = []

    def create(**fields):
        sent.append(fields)
        if "reasoning_effort" in fields:
            error = openai.BadRequestError.__new__(openai.BadRequestError)  # no HTTP response needed here
            Exception.__init__(error, "unknown field: reasoning_effort")
            raise error
        return iter(())

    copilot.client.chat.completions.create = create
    copilot._call("Last line heard: hello", 16)
    assert "reasoning_effort" in sent[0] and "reasoning_effort" not in sent[1]
    assert "reasoning_effort" not in copilot.optional  # not sent again on the next line


class Gated:
    """A copilot whose answer says SKIP when the line is not a question, like OpenAICopilot."""
    gatekeeps = True

    def __init__(self, *parts):
        self.parts = parts

    def answer(self, line, before=""):
        yield from self.parts
        yield Answer(line, "".join(self.parts), 0.1, 0.2)


def test_a_skip_answer_is_dropped():
    shown = list(respond(Gated("SK", "IP"), "Thanks everyone, let's get started."))
    assert [s.kind for s in shown] == ["dropped"]


def test_a_real_answer_streams_then_completes():
    shown = list(respond(Gated("SAY: ", "Runway is ", "15 months."), "How long is your runway?"))
    assert shown[-1].kind == "live-done" and shown[-1].text == "SAY: Runway is 15 months."
    assert "".join(s.text for s in shown if s.kind == "live-chunk") == "SAY: Runway is 15 months."


# --- a question asked directly: typed by the person, or asked by another app ----------------------------------

class CoveredTopic:
    """Like gemma4:12b on 15 Dec 2026: after "How long is your runway?" was answered, "What is the runway?" as a
    line heard gets SKIP (the call covered it). Asked directly, it gets an answer."""
    gatekeeps = True

    def __init__(self):
        self.calls = []

    def answer(self, line, before="", asked=False):
        self.calls.append(asked)
        text = "SAY: Our runway is 15 months." if asked else "SKIP"
        yield text
        yield Answer(line, text, 0.1, 0.2)


def test_a_question_asked_directly_is_answered_even_when_the_call_covered_it():
    copilot = CoveredTopic()
    assert [s.kind for s in respond(copilot, "What is the runway?")] == ["dropped"]
    shown = list(respond(copilot, "What is the runway?", asked=True))
    assert shown[-1].kind == "live-done" and shown[-1].text == "SAY: Our runway is 15 months."
    assert copilot.calls == [False, True]


def test_the_model_is_told_to_answer_a_question_asked_directly():
    copilot = OpenAICopilot("DOCS", "", providers.provider("ollama"), "local", "gemma4:12b")
    copilot.remember("How long is your runway?", "SAY: 15 months.")
    sent = []

    class Stream(list):
        def close(self):
            pass

    copilot.client.chat.completions.create = lambda **fields: sent.append(fields) or Stream()
    list(copilot.answer("What is the runway?", "Okay.", asked=True))
    list(copilot.answer("What is the runway?", "Okay."))
    asked, heard = (fields["messages"][-1]["content"] for fields in sent)
    assert asked.endswith("never reply SKIP): What is the runway?") and "Line before" not in asked
    assert asked.startswith("Earlier in this call:\nQ: How long is your runway?")
    assert heard.endswith("Line before: Okay.\nLast line heard: What is the runway?")
    assert sent[0]["messages"][0] == sent[1]["messages"][0]  # same system message: the cached documents stay
