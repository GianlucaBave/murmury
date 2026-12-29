"""The managed configuration (copilot/managed.py) and the "Your own server" service.

Every test points MURMURY_MANAGED_CONFIG at a file of its own, so a real managed.json on the machine
running the tests never changes the result. No network, no real keyring, no real preferences.
"""

import json
import os
import sys
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from copilot import managed, providers, theme


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURY_MANAGED_CONFIG", str(tmp_path / "none.json"))
    monkeypatch.setenv("MURMURY_MCP_CONFIG", str(tmp_path / "no-mcp.json"))  # never the user's own servers
    monkeypatch.setenv("MURMURY_TEST_SETTINGS", "1")
    monkeypatch.delenv("MURMURY_CUSTOM_API_KEY", raising=False)
    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(get_password=lambda service, account: None))
    providers._keychain_cache.clear()
    managed.reset()
    saved = {name: os.environ.get(name) for name in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE")}
    yield
    for name, value in saved.items():  # apply_environment() writes os.environ directly: put it back
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value
    managed.reset()
    providers._keychain_cache.clear()


def write(tmp_path, monkeypatch, data, name="managed.json"):
    path = tmp_path / name
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    monkeypatch.setenv("MURMURY_MANAGED_CONFIG", str(path))
    managed.reset()
    return path


# no file: nothing changes

def test_without_a_file_every_service_is_available():
    assert managed.load() is None
    assert providers.available() == providers.PROVIDERS
    assert managed.outside_requests_allowed()


# a valid file

def test_own_server_file_allows_only_that_server(tmp_path, monkeypatch):
    write(tmp_path, monkeypatch, {"provider": "custom", "address": "https://llm.example.internal/", "model": "qwen3-32b"})

    config = managed.load()

    assert config.error == ""
    assert config.address == "https://llm.example.internal/v1"
    assert config.allowed == ("custom",)
    assert config.locked and config.block_outside_requests
    assert [p.id for p in providers.available()] == ["custom"]


def test_the_chosen_provider_is_always_allowed(tmp_path, monkeypatch):
    write(tmp_path, monkeypatch, {"provider": "custom", "address": "https://llm.example.com",
                                  "allowed_providers": ["ollama"]})

    assert managed.load().allowed == ("custom", "ollama")


def test_blocked_outside_requests_skip_the_recommended_models(tmp_path, monkeypatch):
    write(tmp_path, monkeypatch, {"provider": "ollama"})

    def no_network(*args, **kwargs):
        raise AssertionError("no request should leave the company")

    monkeypatch.setattr("urllib.request.urlopen", no_network)
    providers._recommended = (0.0, {})

    assert providers.recommended() == {}


def test_outside_requests_can_stay_allowed(tmp_path, monkeypatch):
    write(tmp_path, monkeypatch, {"provider": "ollama", "block_outside_requests": False})

    assert managed.outside_requests_allowed()


def test_the_company_certificate_is_trusted(tmp_path, monkeypatch):
    ca = tmp_path / "company-ca.pem"
    ca.write_text("-----BEGIN CERTIFICATE-----\n")
    write(tmp_path, monkeypatch, {"provider": "custom", "address": "https://llm.example.com", "ca_bundle": str(ca)})
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.delenv("REQUESTS_CA_BUNDLE", raising=False)

    managed.apply_environment()

    assert os.environ["SSL_CERT_FILE"] == str(ca)
    assert os.environ["REQUESTS_CA_BUNDLE"] == str(ca)


def test_unknown_keys_are_reported_not_fatal(tmp_path, monkeypatch):
    write(tmp_path, monkeypatch, {"provider": "ollama", "colour": "green"})

    config = managed.load()

    assert config.error == "" and config.unknown == ("colour",)


# a broken file fails closed

@pytest.mark.parametrize("data, expected", [
    ("{not json", "Expecting"),
    ('["custom"]', "one JSON object"),
    ({"provider": "nope"}, "unknown provider"),
    ({"provider": "custom"}, "needs an address"),
    ({"provider": "custom", "address": "ftp://llm.example.com"}, "http://"),
    ({"provider": "ollama", "allowed_providers": "ollama"}, "allowed_providers"),
    ({"provider": "ollama", "quiet_when_unsure": "false"}, "quiet_when_unsure must be true or false"),
    ({"provider": "ollama", "locked": "yes"}, "locked must be true or false"),
    ({"provider": "custom", "address": "https://llm.example.com", "ca_bundle": "/no/such/ca.pem"}, "ca_bundle not found"),
])
def test_a_broken_file_allows_nothing(tmp_path, monkeypatch, data, expected):
    write(tmp_path, monkeypatch, data)

    config = managed.load()

    assert expected in config.error
    assert not config.allows("anthropic") and not config.allows("custom")
    assert providers.available() == []
    assert not managed.outside_requests_allowed()


# the "Your own server" service

def test_own_server_needs_an_address():
    custom = providers.provider("custom")

    with pytest.raises(ValueError, match="Enter your server's address"):
        providers.with_address(custom, "")
    assert providers.with_address(custom, "https://llm.example.com/").base_url == "https://llm.example.com/v1"


def test_own_server_key_is_optional_and_read_from_the_environment(monkeypatch):
    assert providers.api_key("custom") == (None, "")

    monkeypatch.setenv("MURMURY_CUSTOM_API_KEY", "token-123")

    assert providers.api_key("custom") == ("token-123", "MURMURY_CUSTOM_API_KEY")


def test_local_servers_still_never_read_a_key(monkeypatch):
    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(
        get_password=lambda service, account: pytest.fail("the keyring must not be read")))

    assert providers.api_key("ollama") == (None, "")


# the setup screen

@pytest.fixture
def dialog_factory(monkeypatch):
    from copilot.setup import SetupDialog, settings_store

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(SetupDialog, "check_connection", lambda self: None)
    monkeypatch.setattr(SetupDialog, "scan_services", lambda self: None)  # no service is asked for models
    monkeypatch.setattr(theme, "watch", lambda callback: None)
    store = settings_store()
    store.clear()
    store.setValue("tour_done", "true")
    dialogs = []

    def make():
        dialogs.append(SetupDialog())
        return dialogs[-1]

    yield make
    for d in dialogs:
        d.close()
        d.deleteLater()
    app.processEvents()
    store.clear()


def test_quiet_when_unsure_defaults_off_and_remembers_the_choice(dialog_factory):
    dialog = dialog_factory()
    assert dialog.quiet_when_unsure.isEnabled()
    assert not dialog.config().quiet_when_unsure
    dialog.quiet_when_unsure.click()
    assert dialog.config().quiet_when_unsure
    assert dialog_factory().quiet_when_unsure.isChecked()


@pytest.mark.parametrize("forced", [True, False])
def test_it_can_force_quiet_when_unsure_without_replacing_the_preference(tmp_path, monkeypatch, dialog_factory, forced):
    from copilot.setup import settings_store

    settings_store().setValue("quiet_when_unsure", str(not forced).lower())
    write(tmp_path, monkeypatch, {"provider": "ollama", "locked": False, "quiet_when_unsure": forced})
    dialog = dialog_factory()
    assert not managed.load().unknown
    assert not dialog.quiet_when_unsure.isEnabled()
    dialog.quiet_when_unsure.click()
    assert dialog.quiet_when_unsure.isChecked() is forced
    assert dialog.config().quiet_when_unsure is forced

    write(tmp_path, monkeypatch, {"provider": "ollama"})
    restored = dialog_factory()
    assert restored.quiet_when_unsure.isEnabled()
    assert restored.quiet_when_unsure.isChecked() is (not forced)


def test_locked_own_server_on_the_setup_screen(tmp_path, monkeypatch, dialog_factory):
    write(tmp_path, monkeypatch, {"provider": "custom", "address": "https://llm.example.internal"})

    dialog = dialog_factory()

    assert [dialog.provider.itemData(i) for i in range(dialog.provider.count())] == ["custom"]
    assert not dialog.provider.isEnabled()
    assert dialog.address_field.text() == "https://llm.example.internal/v1"
    assert dialog.address_field.isReadOnly()


def test_saved_cloud_choice_is_ignored_when_the_company_locks_the_service(tmp_path, monkeypatch, dialog_factory):
    from copilot.setup import default_provider, settings_store

    settings_store().setValue("provider", "openai")
    write(tmp_path, monkeypatch, {"provider": "ollama", "allowed_providers": ["openai"]})

    assert default_provider() == "ollama"


def test_without_a_file_the_setup_screen_lists_every_service(dialog_factory):
    dialog = dialog_factory()

    assert dialog.provider.count() == len(providers.PROVIDERS)
    assert dialog.provider.isEnabled()


# the last check, when the call starts

class _Signal:
    def __init__(self):
        self.sent = []

    def emit(self, *values):
        self.sent.append(values[0] if len(values) == 1 else values)


def _start(provider_id):
    import threading

    from copilot import app

    bridge = SimpleNamespace(status=_Signal(), sources=_Signal(), loaded=_Signal(), warning=_Signal())
    args = SimpleNamespace(docs=[], provider=provider_id, address="", situation="a call", model="m", style=None)
    app.start(threading.Event(), {}, bridge, args)
    return bridge.status.sent


def test_a_service_the_company_does_not_allow_never_starts(tmp_path, monkeypatch):
    write(tmp_path, monkeypatch, {"provider": "custom", "address": "https://llm.example.com"})
    monkeypatch.setattr("copilot.openai_copilot.OpenAICopilot", lambda *a, **k: pytest.fail("no model may be reached"))

    status = _start("openai")

    assert status[-1] == "Your organization doesn't allow OpenAI"


def test_a_broken_company_file_stops_the_call_with_its_reason(tmp_path, monkeypatch):
    write(tmp_path, monkeypatch, "{not json")

    status = _start("anthropic")

    assert "could not" not in status[-1] and "Expecting" in status[-1]
