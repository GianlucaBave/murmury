"""SQLite as a read-only connector (#107): one query the user writes before the call, its result as a table.

Databases are listed in sqlite.json, in the same folder as mcp.json, as a list:

  [{"label": "Current prices", "path": "/Users/me/shop.db", "query": "select item, price from prices"}]

One connector is registered per entry, and only for a database the person has set up: without the
file nothing is registered and nobody sees a warning. When a company's managed settings lock the
sources (mcp_servers set and locked, as in mcp.configured()), nothing is registered either: what
IT sets always wins.

The database file is opened read-only (SQLite URI ``mode=ro``), so a query that tries to write fails
instead of changing anything. The query runs once when the material is fetched and the table stays in
memory, like documents today: nothing is written to disk, and no path or query goes into a log.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path, PurePath
from typing import Mapping

from ..material import Source
from . import ConfigField, register, registered, unregister

ROW_LIMIT = 200          # rows shown in full; more than that is cut, with a warning
CELL_LIMIT = 500         # characters per text cell; longer is cut, ending in …


def _cell(value: object) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bytes):
        return f"<blob {len(value)} bytes>"
    if isinstance(value, (int, float)):
        # Never change a number: quote it exactly as stored, with no
        # grouping or rounding (0.123456 stays 0.123456, and 1200.5 is
        # never written 1,200.5, which some readers take for 1.2).
        return str(value)
    # One row per line, " | " between cells: keep cell text from forging
    # extra rows or columns, and cap it so one notes column cannot fill
    # the model's context.
    text = str(value).replace("\r", " ").replace("\n", " ").replace("|", "/")
    return text if len(text) <= CELL_LIMIT else text[:CELL_LIMIT - 1] + "…"


def _readonly_uri(path: PurePath) -> str:
    """The read-only SQLite URI for an absolute path, Windows or POSIX.

    ``as_uri()`` gives ``file:///C:/...`` for a Windows path and
    percent-encodes spaces and ``#`` in the file name on both systems.
    """
    return f"{path.as_uri()}?mode=ro"


def _column(name: str) -> str:
    return name.replace("\r", " ").replace("\n", " ").replace("|", "/")


class SqliteConnector:
    """Runs one read-only query against a local SQLite file and returns the result as material."""

    config_fields: tuple[ConfigField, ...] = ()

    def __init__(self, label: str, path: str, query: str):
        self.label = label.strip() or "SQLite database"
        self.path = path.strip()
        self.query = query.strip()

    @property
    def id(self) -> str:
        return f"sqlite:{self.label}"

    @property
    def name(self) -> str:
        return self.label

    def fetch(self, config: Mapping[str, str]) -> list[Source]:
        label = self.label
        path = Path(self.path).expanduser()
        query = self.query
        if not query:
            return [Source(label, "connector", "", warning="no query given")]
        if not path.is_file():
            return [Source(label, "connector", "", warning=f"database file not found: {path.name}")]
        try:
            connection = sqlite3.connect(_readonly_uri(path.resolve()), uri=True, timeout=5)
            # A runaway query (e.g. an accidental cross join) must not hang
            # the call: abort it after a bounded number of VM steps.
            steps = [0]

            def _guard() -> int:
                steps[0] += 1
                return 1 if steps[0] > 2000 else 0

            connection.set_progress_handler(_guard, 10000)
            try:
                cursor = connection.execute(query)
                if cursor.description is None:
                    return [Source(label, "connector", "", warning="the query returned no table")]
                columns = [column[0] for column in cursor.description]
                rows = cursor.fetchmany(ROW_LIMIT + 1)
            finally:
                connection.close()
        except sqlite3.Error as error:
            return [Source(label, "connector", "", warning=f"query failed: {error}")]
        cut = len(rows) > ROW_LIMIT
        rows = rows[:ROW_LIMIT]
        lines = [" | ".join(_column(column) for column in columns)]
        lines += [" | ".join(_cell(value) for value in row) for row in rows]
        warning = f"showing the first {ROW_LIMIT} rows; the query returned more" if cut else None
        return [Source(label, "connector", "\n".join(lines), warning=warning)]


class _ConfigProblem:
    """Reports a broken sqlite.json as a warning when the call starts."""

    id = "sqlite:config"
    name = "SQLite databases"
    config_fields: tuple[ConfigField, ...] = ()

    def __init__(self, problem: str):
        self.problem = problem

    def fetch(self, config: Mapping[str, str]) -> list[Source]:
        return [Source(self.name, "connector", "", warning=self.problem)]


def register_configured() -> int:
    """Register one connector per database in sqlite.json, replacing the ones from an earlier call.

    No file means no source. A locked managed configuration with mcp_servers set means no source
    either: what IT sets always wins. How many databases were registered.
    """
    for connector in registered():
        if connector.id.startswith("sqlite:"):
            unregister(connector.id)
    from .. import managed
    from .mcp import config_path

    company = managed.load()
    if company and (company.error or (company.locked and company.mcp_servers is not None)):
        return 0
    path = config_path().parent / "sqlite.json"
    if not path.exists():
        return 0
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, list) or not all(isinstance(entry, dict) for entry in data):
            raise ValueError('needs [{"label": "...", "path": "...", "query": "..."}]')
    except (OSError, ValueError) as error:
        register(_ConfigProblem(f"{path.name}: {error}"))
        return 0
    count = 0
    for entry in data:
        label = str(entry.get("label") or "").strip()
        db_path = str(entry.get("path") or "").strip()
        query = str(entry.get("query") or "").strip()
        if not db_path or not query:
            continue
        connector = SqliteConnector(label or Path(db_path).stem or "SQLite database", db_path, query)
        unregister(connector.id)   # a repeated label: the later entry wins
        register(connector)
        count += 1
    return count

def sqlite_config_path() -> Path:
    """Path to sqlite.json, sitting next to mcp.json."""
    from .mcp import config_path

    return config_path().parent / "sqlite.json"


def is_locked() -> bool:
    """True when managed settings forbid user-configured SQLite sources."""
    from .. import managed

    company = managed.load()
    return bool(company and (company.error or (company.locked and company.mcp_servers is not None)))


def load_entries(path: Path | None = None) -> list[dict[str, object]]:
    """Read sqlite.json entries as a list of dicts, preserving any extra keys."""
    target = path if path is not None else sqlite_config_path()
    if not target.exists():
        return []
    data = json.loads(target.read_text(encoding="utf-8-sig"))
    if not isinstance(data, list) or not all(isinstance(entry, dict) for entry in data):
        raise ValueError('needs [{"label": "...", "path": "...", "query": "..."}]')
    return data


def save_entries(entries: list[dict[str, object]], path: Path | None = None) -> Path:
    """Write entries back to sqlite.json in the same human-editable format."""
    target = path if path is not None else sqlite_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(entries, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return target


def add_entry(label: str, db_path: str, query: str, path: Path | None = None) -> list[dict[str, object]]:
    """Append a new database entry to sqlite.json."""
    clean_path = db_path.strip()
    clean_query = query.strip()
    if not clean_path or not clean_query:
        raise ValueError("database path and query are required")
    clean_label = label.strip() or Path(clean_path).stem or "SQLite database"
    entries = load_entries(path)
    entries.append({"label": clean_label, "path": clean_path, "query": clean_query})
    save_entries(entries, path)
    return entries


def update_entry(
    index: int, label: str, db_path: str, query: str, path: Path | None = None
) -> list[dict[str, object]]:
    """Edit an existing entry in sqlite.json by index, keeping extra keys."""
    clean_path = db_path.strip()
    clean_query = query.strip()
    if not clean_path or not clean_query:
        raise ValueError("database path and query are required")
    entries = load_entries(path)
    if index < 0 or index >= len(entries):
        raise IndexError(f"entry index out of range: {index}")
    clean_label = label.strip() or Path(clean_path).stem or "SQLite database"
    updated = dict(entries[index])
    updated.update({"label": clean_label, "path": clean_path, "query": clean_query})
    entries[index] = updated
    save_entries(entries, path)
    return entries


def remove_entry(index: int, path: Path | None = None) -> list[dict[str, object]]:
    """Remove an entry from sqlite.json by index."""
    entries = load_entries(path)
    if index < 0 or index >= len(entries):
        raise IndexError(f"entry index out of range: {index}")
    entries.pop(index)
    save_entries(entries, path)
    return entries


def test_entry(
    label: str, db_path: str, query: str, preview_rows: int = 5
) -> Source:
    """Run a read-only test query via SqliteConnector.fetch() and keep a short preview."""
    connector = SqliteConnector(label, db_path, query)
    source = connector.fetch({})[0]
    if not source.text or preview_rows <= 0:
        return source
    lines = source.text.splitlines()
    # First line is the column header, followed by data rows.
    max_lines = 1 + preview_rows
    if len(lines) > max_lines:
        return Source(
            connector.name,
            source.kind,
            "\n".join(lines[:max_lines]),
            warning=f"showing the first {preview_rows} preview rows",
        )
    return source
