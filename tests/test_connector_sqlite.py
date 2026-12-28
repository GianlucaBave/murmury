from __future__ import annotations

import json
import sqlite3
from pathlib import PureWindowsPath

import pytest

from copilot import managed
from copilot.connectors import load_all, registered, unregister
from copilot.connectors.sqlite import ROW_LIMIT, SqliteConnector, _readonly_uri, register_configured


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURY_MCP_CONFIG", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("MURMURY_MANAGED_CONFIG", str(tmp_path / "managed.json"))
    managed.reset()
    yield
    for connector in registered():
        if connector.id.startswith("sqlite:"):
            unregister(connector.id)
    managed.reset()


def _db(tmp_path):
    path = tmp_path / "shop.db"
    connection = sqlite3.connect(path)
    connection.execute("create table prices (item text, price real, stock integer, note text)")
    connection.executemany(
        "insert into prices values (?, ?, ?, ?)",
        [("widget", 9.5, 12, None), ("gadget", 1200.0, 0, "sold out")],
    )
    connection.commit()
    connection.close()
    return path


def _fetch(path, query, label="SQLite database"):
    return SqliteConnector(label, str(path), query).fetch({})[0]


def test_query_result_becomes_a_table(tmp_path):
    source = _fetch(_db(tmp_path), "select item, price, stock, note from prices order by item",
                    label="Current prices")
    assert source.name == "Current prices"
    assert source.warning is None
    assert source.text.splitlines() == [
        "item | price | stock | note",
        "gadget | 1200.0 | 0 | sold out",
        "widget | 9.5 | 12 | NULL",
    ]


def test_database_is_opened_read_only(tmp_path):
    path = _db(tmp_path)
    source = _fetch(path, "update prices set price = 0")
    assert source.text == ""
    assert "readonly" in source.warning
    check = sqlite3.connect(path)
    assert check.execute("select price from prices where item = 'widget'").fetchone() == (9.5,)
    check.close()


def test_rows_above_the_limit_are_cut_with_a_warning(tmp_path):
    path = tmp_path / "many.db"
    connection = sqlite3.connect(path)
    connection.execute("create table numbers (n integer)")
    connection.executemany("insert into numbers values (?)", [(n,) for n in range(ROW_LIMIT + 5)])
    connection.commit()
    connection.close()
    source = _fetch(path, "select n from numbers order by n")
    assert len(source.text.splitlines()) == ROW_LIMIT + 1     # header + the rows shown
    assert str(ROW_LIMIT) in source.warning


def test_floats_keep_their_value_and_cells_stay_one_line(tmp_path):
    path = tmp_path / "money.db"
    connection = sqlite3.connect(path)
    connection.execute("create table money (label text, amount real)")
    connection.executemany(
        "insert into money values (?, ?)",
        [("rent | due\nsoon", 1200.5), ("fee", 1234567.89), ("rate", 0.123456)],
    )
    connection.commit()
    connection.close()
    source = _fetch(path, "select label, amount from money order by amount")
    assert source.text.splitlines() == [
        "label | amount",
        "rate | 0.123456",
        "rent / due soon | 1200.5",
        "fee | 1234567.89",
    ]


def test_multiple_statements_warn_instead_of_crashing(tmp_path):
    source = _fetch(_db(tmp_path), "select 1; select 2")
    assert source.text == "" and "query failed" in source.warning


def test_bad_query_and_missing_file_warn_instead_of_crashing(tmp_path):
    bad = _fetch(_db(tmp_path), "select nope from prices")
    assert bad.text == "" and "query failed" in bad.warning
    missing = _fetch(tmp_path / "gone.db", "select 1")
    assert missing.text == "" and "not found" in missing.warning


def test_readonly_uri_for_a_windows_path():
    uri = _readonly_uri(PureWindowsPath(r"C:\data\my shop.db"))
    assert uri == "file:///C:/data/my%20shop.db?mode=ro"


def test_no_sqlite_json_means_no_source():
    assert register_configured() == 0
    assert [c for c in registered() if c.id.startswith("sqlite:")] == []


def test_one_entry_gives_its_table(tmp_path):
    db = _db(tmp_path)
    (tmp_path / "sqlite.json").write_text(json.dumps(
        [{"label": "Current prices", "path": str(db),
          "query": "select item, price from prices order by item"}]))
    assert register_configured() == 1
    sources = [s for s in load_all() if s.name == "Current prices"]
    assert len(sources) == 1
    assert sources[0].warning is None
    assert sources[0].text.splitlines() == [
        "item | price", "gadget | 1200.0", "widget | 9.5"]


def test_locked_managed_config_means_no_source(tmp_path):
    db = _db(tmp_path)
    (tmp_path / "sqlite.json").write_text(json.dumps(
        [{"label": "Current prices", "path": str(db), "query": "select item from prices"}]))
    (tmp_path / "managed.json").write_text(json.dumps(
        {"provider": "ollama", "mcp_servers": {"company": {"url": "https://co.example.com"}}}))
    managed.reset()
    assert register_configured() == 0
    assert [c for c in registered() if c.id.startswith("sqlite:")] == []


def test_long_text_cell_is_capped(tmp_path):
    path = tmp_path / "notes.db"
    connection = sqlite3.connect(path)
    connection.execute("create table notes (body text)")
    connection.execute("insert into notes values (?)", ("x" * 600,))
    connection.commit()
    connection.close()
    source = _fetch(path, "select body from notes")
    cell = source.text.splitlines()[1]
    assert len(cell) == 500 and cell.endswith("…")

def test_add_update_remove_entries_keeps_format(tmp_path):
    from copilot.connectors.sqlite import add_entry, load_entries, remove_entry, update_entry

    cfg = tmp_path / "sqlite.json"
    db = _db(tmp_path)

    # Add
    entries = add_entry("Prices", str(db), "select item, price from prices", path=cfg)
    assert len(entries) == 1
    assert entries[0] == {
        "label": "Prices",
        "path": str(db),
        "query": "select item, price from prices",
    }

    # Extra key added by hand should survive an edit
    entries[0]["note"] = "keep me"
    cfg.write_text(json.dumps(entries, indent=2), encoding="utf-8")

    # Update
    updated = update_entry(0, "Updated prices", str(db), "select item from prices", path=cfg)
    assert updated[0]["label"] == "Updated prices"
    assert updated[0]["query"] == "select item from prices"
    assert updated[0]["note"] == "keep me"

    # Remove
    remaining = remove_entry(0, path=cfg)
    assert remaining == []
    assert load_entries(path=cfg) == []


def test_is_locked_respects_managed_config(tmp_path):
    from copilot.connectors.sqlite import is_locked

    (tmp_path / "managed.json").write_text(json.dumps(
        {"provider": "ollama", "mcp_servers": {"company": {"url": "https://co.example.com"}}}
    ))
    managed.reset()
    assert is_locked() is True


def test_entry_uses_readonly_path_and_previews_rows(tmp_path):
    from copilot.connectors.sqlite import test_entry

    path = tmp_path / "many.db"
    connection = sqlite3.connect(path)
    connection.execute("create table items (name text)")
    connection.executemany("insert into items values (?)", [(f"row {i}",) for i in range(10)])
    connection.commit()
    connection.close()

    source = test_entry("Many", str(path), "select name from items", preview_rows=3)
    assert source.text.splitlines() == ["name", "row 0", "row 1", "row 2"]
    assert source.warning == "showing the first 3 preview rows"

    # Read-only check: write query must warn instead of modifying DB
    write_source = test_entry("Many", str(path), "delete from items")
    assert write_source.text == ""
    assert write_source.warning and "query failed" in write_source.warning
