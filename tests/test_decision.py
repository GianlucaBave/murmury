import pytest

from copilot.decision import LayaDecisionModel


class FakeModel:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def predict(self, state, questions):
        self.calls.append((state, questions))
        return self.result


def laya_result(probability):
    """Recorded result shape documented by Laya-MLX."""
    return {
        "answers": {
            "is_question": {
                "type": "noul",
                "noul": probability,
                "confidence": max(probability, 1 - probability),
            }
        }
    }


def test_reads_documented_laya_noul_result():
    fake = FakeModel(laya_result(0.93))
    model = LayaDecisionModel()
    model._model = fake

    result = model.predict("Could you explain the forecast?")

    assert result.is_question
    assert result.probability == 0.93
    assert fake.calls[0][1]["is_question"]["type"] == "noul"


def test_reads_negative_noul_probability():
    model = LayaDecisionModel()
    model._model = FakeModel(laya_result(0.08))

    result = model.predict("Thanks everyone, let's get started")

    assert not result.is_question
    assert result.probability == 0.08


def test_threshold_controls_skip_decision():
    model = LayaDecisionModel(threshold=0.9)
    model._model = FakeModel(laya_result(0.09))

    assert model.should_skip("Thanks everyone")


def test_uncertain_negative_is_not_skipped():
    model = LayaDecisionModel(threshold=0.8)
    model._model = FakeModel(laya_result(0.25))

    assert not model.should_skip("I think we should begin")


@pytest.mark.parametrize(
    "result",
    [
        {"answers": {"is_question": {"type": "choice", "choice": "yes"}}},
        {"answers": {"is_question": {"type": "noul", "noul": 1.2}}},
        {"answers": {}},
        {},
    ],
)
def test_rejects_invalid_laya_result(result):
    model = LayaDecisionModel()
    model._model = FakeModel(result)

    with pytest.raises(ValueError):
        model.predict("Could you explain this?")


def test_threshold_validation():
    with pytest.raises(ValueError):
        LayaDecisionModel(threshold=1.0)
