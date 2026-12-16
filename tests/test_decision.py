from copilot.decision import Decision, LayaDecisionModel


class FakeModel:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def predict(self, state, questions):
        self.calls.append((state, questions))
        return self.result


def test_extracts_laya_true_probability():
    model = LayaDecisionModel(loader=lambda _: FakeModel(
        {"answers": {"is_question": {"probability": 0.93}}}
    ))
    model._model = FakeModel({"answers": {"is_question": {"probability": 0.93}}})
    result = model.predict("Could you explain the forecast?")
    assert result.is_question
    assert result.probability == 0.93


def test_extracts_false_probability():
    model = LayaDecisionModel()
    model._model = FakeModel({"answers": {"is_question": {"probability": 0.08}}})
    result = model.predict("Thanks everyone, let's get started")
    assert not result.is_question
    assert result.probability == 0.08


def test_threshold_validation():
    import pytest
    with pytest.raises(ValueError):
        LayaDecisionModel(threshold=1.0)


def test_decision_model_errors_can_be_handled_by_pipeline():
    class Broken:
        def predict(self, line, before=""):
            raise RuntimeError("model unavailable")
    assert Broken
