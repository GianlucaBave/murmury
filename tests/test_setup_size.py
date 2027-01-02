"""The size check on the setup screen: the warning shows before Start, and the screen never waits for the server.

No service is reached: the model lists and the context are fakes, and the preferences are the test ones."""

import os
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication

from copilot import context_size, managed, material, providers, theme
from copilot.setup import SetupDialog, settings_store

MODELS = {"anthropic": ["claude-sonnet-5-5"], "ollama": ["gemma4:12b"], "lm-studio": ["qwen3-8b"]}


def wait(condition, seconds: float = 5) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QApplication.processEvents()
        if condition():
            return True
        time.sleep(0.01)
    return condition()


@pytest.fixture(scope="module")
def application():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def server(monkeypatch):
    """What the fake local server says, and who asked it."""
    class Server:
        context = 8192
        hold = None  # an Event: the server answers once it is set
        asked = []
        threads = []

    state = Server()
    state.asked, state.threads = [], []

    def context_in_use(service, model, key=None):
        state.asked.append((service.id, model, service.base_url))
        state.threads.append(threading.current_thread())
        answer = state.context
        if state.hold:
            state.hold.wait(5)
        return answer

    monkeypatch.setattr(context_size, "context_in_use", context_in_use)
    return state


@pytest.fixture
def dialog(application, server, monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURY_TEST_SETTINGS", "1")
    store = settings_store()
    store.clear()
    store.setValue("tour_done", "true")
    store.setValue("provider", "ollama")
    store.setValue("model_ollama", "gemma4:12b")
    monkeypatch.setattr(theme, "watch", lambda callback: None)
    monkeypatch.setenv("MURMURY_MANAGED_CONFIG", str(tmp_path / "none.json"))  # never the real managed.json
    monkeypatch.setattr(managed, "_cached", None)
    monkeypatch.setattr(providers, "list_models", lambda provider_id, key=None, address=None: MODELS[provider_id])
    monkeypatch.setattr(providers, "api_key", lambda provider_id: ("test-key", "test")
                        if provider_id == "anthropic" else (None, ""))
    made = SetupDialog()
    made.show()
    made.new_call()
    assert wait(made.call_ready)
    yield made
    if server.hold:
        server.hold.set()
    wait(lambda: not made._size_running)
    made.close()
    made.deleteLater()
    application.processEvents()
    store.clear()
    store.sync()


@pytest.fixture
def price_list(tmp_path):
    path = tmp_path / "prices.md"
    path.write_text("Basic plan: 40 euros per seat per month.", encoding="utf-8")
    return str(path)


@pytest.fixture
def contracts(tmp_path):
    folder = tmp_path / "contracts"
    folder.mkdir()
    for n in range(40):
        (folder / f"contract {n}.txt").write_text("The supplier delivers within thirty days. " * 50, encoding="utf-8")
    return str(folder)


def checked(d) -> bool:
    return not d._size_timer.isActive() and not d._size_running


def shown(d) -> str:
    """The warning on the screen once the check is done; empty when there is none."""
    assert wait(lambda: checked(d))
    assert d.size_label.isHidden() == (d.size_label.text() == "")
    return d.size_label.text()


def test_a_folder_of_contracts_is_reported_before_start(dialog, contracts, server):
    dialog.add_paths([contracts])
    text = shown(dialog)
    assert "These documents don't fit" in text and "Ollama is set to 8,192" in text
    assert "remove some documents" in text
    assert dialog.start.isEnabled()  # a warning, not a block
    assert server.asked == [("ollama", "gemma4:12b", "http://localhost:11434/v1")]


def test_one_short_price_list_shows_nothing(dialog, price_list, server):
    dialog.add_paths([price_list])
    assert shown(dialog) == ""
    assert server.asked


def test_removing_the_documents_removes_the_warning(dialog, contracts, price_list):
    dialog.add_paths([contracts, price_list])
    assert shown(dialog)
    dialog.remove_path(contracts)
    assert shown(dialog) == ""


def test_an_unknown_context_says_nothing_and_reads_no_document(dialog, contracts, server, monkeypatch):
    monkeypatch.setattr(material, "load", lambda paths: pytest.fail("the documents are not needed"))
    server.context = None
    dialog.add_paths([contracts])
    assert shown(dialog) == ""
    assert server.asked


def test_the_screen_does_not_wait_for_a_slow_server(dialog, contracts, server):
    server.hold = threading.Event()
    dialog.add_paths([contracts])
    assert wait(lambda: server.asked)
    started = time.monotonic()
    dialog.call_name.setText("Typed while the server is thinking")
    QApplication.processEvents()
    assert time.monotonic() - started < 1
    assert server.threads[0] is not threading.main_thread()
    assert dialog.size_label.isHidden()
    server.hold.set()
    assert shown(dialog)


def test_an_answer_about_an_older_choice_is_not_shown(dialog, contracts, price_list, server):
    server.hold = threading.Event()
    dialog.add_paths([contracts])
    assert wait(lambda: server.asked)
    dialog.remove_path(contracts)
    dialog.add_paths([price_list])
    server.hold.set()
    assert shown(dialog) == ""
    assert len(server.asked) == 2


def test_another_service_removes_the_warning(dialog, contracts, server):
    dialog.add_paths([contracts])
    assert shown(dialog)
    asked = len(server.asked)
    dialog.call_model.setCurrentIndex(dialog.call_model.findData("anthropic|claude-sonnet-5-5"))
    assert dialog.size_label.isHidden()
    assert shown(dialog) == "" and len(server.asked) == asked  # a cloud service is not asked
    dialog.call_model.setCurrentIndex(dialog.call_model.findData("lm-studio|qwen3-8b"))
    assert "LM Studio is set to" in shown(dialog)


def test_the_warning_goes_when_the_person_comes_back_from_raising_the_context(dialog, contracts, server, monkeypatch):
    dialog.add_paths([contracts])
    assert shown(dialog)
    server.context = 131072
    monkeypatch.setattr(dialog, "isActiveWindow", lambda: True)
    QApplication.sendEvent(dialog, QEvent(QEvent.Type.ActivationChange))
    assert shown(dialog) == ""


def test_the_warning_does_not_follow_to_another_call(dialog, contracts):
    dialog.add_paths([contracts])
    assert shown(dialog)
    dialog.back_to_calls()
    assert dialog.size_label.isHidden()
    dialog.new_call()
    assert shown(dialog) == ""


def test_the_server_on_another_computer_is_the_one_asked(dialog, price_list, server):
    dialog.settings.setValue("address_ollama", "http://mac-mini.local:11434")
    dialog.add_paths([price_list])
    shown(dialog)
    assert server.asked[-1][2] == "http://mac-mini.local:11434/v1"
    assert dialog.config().address == "http://mac-mini.local:11434"
