from copilot.pipeline import respond
from copilot.answer import Answer


class FakeDecision:
    def __init__(self, skip=False, error=False):
        self.skip = skip
        self.error = error

    def should_skip(self, line, before=""):
        if self.error:
            raise RuntimeError("model unavailable")
        return self.skip


class FakeCopilot:
    gatekeeps = True

    def __init__(self, decision):
        self.local_decider = decision
        self.calls = []

    def answer(self, line, before=""):
        self.calls.append(line)
        yield Answer(line, "SAY: A useful answer.", 0.1, 0.2)


def test_confident_non_question_skips_large_model():
    copilot = FakeCopilot(FakeDecision(skip=True))
    events = list(respond(copilot, "Thanks everyone"))
    assert [event.kind for event in events] == ["dropped"]
    assert copilot.calls == []


def test_positive_decision_uses_existing_answer_path():
    copilot = FakeCopilot(FakeDecision(skip=False))
    events = list(respond(copilot, "What caused the shortfall?"))
    assert copilot.calls == ["What caused the shortfall?"]
    assert any(event.kind == "live-done" for event in events)


def test_decision_failure_fails_open():
    copilot = FakeCopilot(FakeDecision(error=True))
    events = list(respond(copilot, "Could you explain the plan?"))
    assert copilot.calls == ["Could you explain the plan?"]
    assert any(event.kind == "live-done" for event in events)
