from __future__ import annotations

import sys
from types import SimpleNamespace

from copilot import material
from copilot import connectors


class FakeConnector:
    id = "fake"
    name = "Fake service"
    config_fields = (connectors.ConfigField("token", "Access token", secret=True),)

    def fetch(self, config):
        return [material.Source("Fake service", "connector", f"Context for {config['token']}")]


def test_registered_connector_sources_are_prompt_material():
    connector = FakeConnector()
    connectors.register(connector)
    try:
        sources = connectors.load_all(
            configs={"fake": {"token": "test-token"}},
        )
    finally:
        connectors.unregister(connector.id)

    assert len(sources) == 1
    assert sources[0].text == "Context for test-token"
    assert "Context for test-token" in material.as_prompt(sources)


def test_connector_failure_becomes_warning_source():
    class BrokenConnector(FakeConnector):
        def fetch(self, config):
            raise RuntimeError("service unavailable")

    sources = connectors.load_all(
        configs={"fake": {"token": "test-token"}},
        connectors=(BrokenConnector(),),
    )

    assert len(sources) == 1
    assert sources[0].warning == "could not load context (RuntimeError)"
    assert sources[0].text == ""


def test_missing_required_configuration_becomes_warning(monkeypatch):
    # a fake keyring with nothing saved, so the test never reads the real credential store
    fake_keyring = SimpleNamespace(get_password=lambda service, account: None)
    monkeypatch.setitem(sys.modules, "keyring", fake_keyring)
    connectors._keychain_cache.clear()

    sources = connectors.load_all(connectors=(FakeConnector(),))

    assert len(sources) == 1
    assert "Access token" in sources[0].warning


def test_secret_is_saved_and_read_through_keychain(monkeypatch):
    data = {}
    calls = []

    def set_password(service, account, secret):
        calls.append(("set", service, account))
        data[(service, account)] = secret

    def get_password(service, account):
        calls.append(("get", service, account))
        return data.get((service, account))

    def delete_password(service, account):
        calls.append(("delete", service, account))
        data.pop((service, account), None)

    fake_keyring = SimpleNamespace(
        set_password=set_password,
        get_password=get_password,
        delete_password=delete_password,
    )
    monkeypatch.setitem(sys.modules, "keyring", fake_keyring)
    connectors._keychain_cache.clear()

    connectors.save_secret("fake", "token", "secret-value")
    connectors._keychain_cache.clear()

    assert connectors.get_secret("fake", "token") == "secret-value"
    assert calls == [
        ("set", connectors.KEYCHAIN_SERVICE, "fake:token"),
        ("get", connectors.KEYCHAIN_SERVICE, "fake:token"),
    ]
