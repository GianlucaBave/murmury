"""The call's AI model: picked in the call form from every connected service, kept by the call, and the Model page's
choice is the default for new calls.

Gianluca's manual test, 15 Dec 2026: in a call he pressed the link to the Model page, chose Ollama and a model,
went back to the call, and the call had not kept it; reopening a call put its old service back on the Model page.
No service is reached: the model lists are fakes, and the preferences are the test ones."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from copilot import context_size, managed, providers, theme
from copilot.setup import SetupDialog, settings_store

def wait(condition, ms: int = 3000) -> bool:
    """Run the event loop until `condition` holds: the model lists arrive from threads, by signal."""
    import time
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        QApplication.processEvents()
        if condition():
            return True
        time.sleep(0.01)  # lets the threads run
    return condition()


MODELS = {"anthropic": ["claude-sonnet-5-5"], "ollama": ["gemma4:12b", "qwen38-27b-agent:latest"]}


@pytest.fixture(scope="module")
def application():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def test_settings(monkeypatch):
    monkeypatch.setenv("MURMURY_TEST_SETTINGS", "1")
    store = settings_store()
    store.clear()
    store.setValue("tour_done", "true")
    yield store
    store.clear()
    store.sync()


@pytest.fixture
def dialog(application, monkeypatch, tmp_path):
    monkeypatch.setattr(theme, "watch", lambda callback: None)
    monkeypatch.setenv("MURMURY_MANAGED_CONFIG", str(tmp_path / "none.json"))  # never the real managed.json
    monkeypatch.setattr(managed, "_cached", None)
    asked = []

    def list_models(provider_id, key=None, address=None):  # like the real services: Anthropic with a key, Ollama running
        asked.append(provider_id)
        if provider_id not in MODELS:
            raise ConnectionError("not running")
        return MODELS[provider_id]

    monkeypatch.setattr(providers, "list_models", list_models)
    monkeypatch.setattr(providers, "api_key", lambda provider_id: ("test-key", providers.CREDENTIAL_STORE)
                        if provider_id == "anthropic" else (None, ""))
    monkeypatch.setattr(context_size, "context_in_use", lambda *args: None)
    made = SetupDialog()
    made.show()
    made.asked = asked
    yield made
    made.close()
    made.deleteLater()
    application.processEvents()


def models_in_call_form(d) -> list[str]:
    return [d.call_model.itemData(i) for i in range(d.call_model.count())]


def wait_for_models(d, *wanted: str) -> None:
    assert wait(lambda: all(w in models_in_call_form(d) for w in wanted), 3000), models_in_call_form(d)


def make_call(d, tmp_path, name: str) -> str:
    document = tmp_path / f"{name}.md"
    document.write_text("# Q3\nRunway: 15 months.")
    d.new_call()
    d.call_name.setText(name)
    d.add_paths([str(document)])
    assert wait(lambda: d.call_choice is not None)  # the default model, once the services answered
    d.back_to_calls()
    return next(c["id"] for c in d.saved_calls() if c["name"] == name)


def pick_on_model_page(d, provider_id: str, model: str) -> None:
    d.provider.setCurrentIndex(d.provider.findData(provider_id))
    assert wait(lambda: d.model.findData(model) >= 0, 3000)
    d.model.setCurrentIndex(d.model.findData(model))


def test_the_call_form_lists_the_models_of_every_connected_service(dialog, tmp_path):
    dialog.new_call()
    wait_for_models(dialog, "anthropic|claude-sonnet-5-5", "ollama|gemma4:12b", "ollama|qwen38-27b-agent:latest")
    assert not any(m.startswith(("openai|", "lm-studio|", "custom|")) for m in models_in_call_form(dialog))
    assert "lm-studio" in dialog.asked and "openai" not in dialog.asked  # no key: not even asked


def test_a_model_picked_in_the_call_form_is_kept_by_the_call(dialog, tmp_path):
    call = make_call(dialog, tmp_path, "Investors")
    dialog.open_call(call)
    wait_for_models(dialog, "ollama|gemma4:12b")
    dialog.call_model.setCurrentIndex(dialog.call_model.findData("ollama|gemma4:12b"))
    assert dialog.start.isEnabled()
    dialog.back_to_calls()
    dialog.open_call(call)
    assert dialog.call_choice == ("ollama", "gemma4:12b")
    config = dialog.config()
    assert (config.provider, config.model, config.address) == ("ollama", "gemma4:12b", "")


def test_connect_services_from_a_call_and_go_back_with_the_model_chosen_there(dialog, tmp_path):
    call = make_call(dialog, tmp_path, "Board")
    dialog.open_call(call)
    dialog.open_model_page()
    pick_on_model_page(dialog, "ollama", "qwen38-27b-agent:latest")
    assert dialog.use_in_call.isVisible() and "Board" in dialog.use_in_call.text()
    dialog.use_in_call.click()
    assert dialog.pages.currentIndex() == 1 and dialog.current_call == call
    assert dialog.call_choice == ("ollama", "qwen38-27b-agent:latest")
    dialog.back_to_calls()
    assert next(c for c in dialog.saved_calls() if c["id"] == call)["model"] == "qwen38-27b-agent:latest"


def test_opening_a_call_leaves_the_model_page_alone(dialog, tmp_path, test_settings):
    call = make_call(dialog, tmp_path, "Customer")  # saved with the default: Anthropic
    pick_on_model_page(dialog, "ollama", "gemma4:12b")
    dialog.open_call(call)
    assert dialog.call_choice == ("anthropic", "claude-sonnet-5-5")  # the call keeps its own
    assert dialog.provider_id() == "ollama" and dialog.model.currentData() == "gemma4:12b"
    assert test_settings.value("provider") == "ollama" and test_settings.value("model_ollama") == "gemma4:12b"


def test_a_new_call_starts_with_the_model_page_choice(dialog, tmp_path):
    pick_on_model_page(dialog, "ollama", "gemma4:12b")
    dialog.new_call()
    assert dialog.call_choice == ("ollama", "gemma4:12b")


def test_a_call_whose_service_is_not_connected_keeps_its_model_and_cannot_start(dialog, tmp_path, test_settings):
    call = make_call(dialog, tmp_path, "Old")
    calls = dialog.saved_calls()
    next(c for c in calls if c["id"] == call).update(provider="lm-studio", model="qwen3-8b")
    import json
    test_settings.setValue("calls", json.dumps(calls))
    dialog.open_call(call)
    assert wait(lambda: "not connected" in dialog.call_model.currentText(), 3000)
    assert dialog.call_choice == ("lm-studio", "qwen3-8b") and not dialog.start.isEnabled()
