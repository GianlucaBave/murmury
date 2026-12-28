"""SourcesPage tests for SQLite databases management (#241)."""

import json
import os
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from copilot import connectors, managed


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURY_MCP_CONFIG", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("MURMURY_MANAGED_CONFIG", str(tmp_path / "managed.json"))
    store: dict[tuple[str, str], str] = {}
    monkeypatch.setitem(
        sys.modules,
        "keyring",
        SimpleNamespace(
            get_password=lambda service, account: store.get((service, account)),
            set_password=lambda service, account, value: store.__setitem__((service, account), value),
            delete_password=lambda service, account: store.pop((service, account), None),
        ),
    )
    connectors._keychain_cache.clear()
    managed.reset()
    yield
    connectors._keychain_cache.clear()
    managed.reset()


@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture
def page(qapp, monkeypatch):
    from copilot.connectors import sources
    from copilot.sources_page import SourcesPage

    monkeypatch.setattr(sources, "icon", lambda spec, server_icons=None: None)
    widget = SourcesPage()
    yield widget
    widget.deleteLater()


def make_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "prices.db"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE items (name TEXT, price REAL)")
    conn.execute("INSERT INTO items VALUES ('Widget', 9.99)")
    conn.commit()
    conn.close()
    return db_path


def texts(widget) -> list[str]:
    from PySide6.QtWidgets import QLabel

    return [label.text() for label in widget.findChildren(QLabel) if label.text()]


def buttons_by_text(widget, label: str):
    from PySide6.QtWidgets import QPushButton

    return [btn for btn in widget.findChildren(QPushButton) if btn.text() == label]


def test_add_edit_and_remove_sqlite_database(page, tmp_path):
    db_path = make_db(tmp_path)
    sqlite_json = tmp_path / "sqlite.json"

    # Add through the form
    page.show_sqlite_form(True)
    page.sqlite_label_input.setText("Prices")
    page.sqlite_path_input.setText(str(db_path))
    page.sqlite_query_input.setPlainText("SELECT name, price FROM items")
    page.save_sqlite()

    assert "Prices" in " ".join(texts(page.sqlite_list))
    entries = json.loads(sqlite_json.read_text(encoding="utf-8"))
    assert len(entries) == 1
    assert entries[0]["label"] == "Prices"

    # Edit through the form
    edit_btns = buttons_by_text(page.sqlite_list, "Edit")
    assert len(edit_btns) == 1
    edit_btns[0].click()
    page.sqlite_label_input.setText("Current Prices")
    page.save_sqlite()

    assert "Current Prices" in " ".join(texts(page.sqlite_list))
    entries = json.loads(sqlite_json.read_text(encoding="utf-8"))
    assert entries[0]["label"] == "Current Prices"

    # Remove
    remove_btns = buttons_by_text(page.sqlite_list, "Remove")
    assert len(remove_btns) == 1
    remove_btns[0].click()

    assert "Current Prices" not in " ".join(texts(page.sqlite_list))
    assert json.loads(sqlite_json.read_text(encoding="utf-8")) == []


def test_locked_managed_config_hides_sqlite_actions(qapp, monkeypatch, tmp_path):
    from copilot.connectors import sources, sqlite as sqlite_connector
    from copilot.sources_page import SourcesPage

    db_path = make_db(tmp_path)
    sqlite_connector.save_entries(
        [{"label": "Prices", "path": str(db_path), "query": "SELECT name FROM items"}]
    )
    (tmp_path / "managed.json").write_text(
        json.dumps({"provider": "ollama", "locked": True, "mcp_servers": {}}),
        encoding="utf-8",
    )
    managed.reset()
    monkeypatch.setattr(sources, "icon", lambda spec, server_icons=None: None)

    page = SourcesPage()
    try:
        assert page.sqlite_add_btn.isHidden()
        assert not page.sqlite_locked_note.isHidden()
        assert buttons_by_text(page.sqlite_list, "Edit") == []
        assert buttons_by_text(page.sqlite_list, "Remove") == []
    finally:
        page.deleteLater()
