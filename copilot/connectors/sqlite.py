"""SQLite as a read-only connector (#107): one query the user writes before the call, its result as a table.

The database file is opened read-only (SQLite URI ``mode=ro``), so a query that tries to write fails
instead of changing anything. The query runs once when the material is fetched and the table stays in
memory, like documents today: nothing is written to disk, and no path or query goes into a log.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path, PurePath
from typing import Mapping

from ..material import Source
from . import ConfigField, register

ROW_LIMIT = 200          # rows shown in full; more than that is cut, with a warning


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
    # extra rows or columns.
    return str(value).replace("\r", " ").replace("\n", " ").replace("|", "/")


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

    id = "sqlite"
    name = "SQLite database"
    config_fields = (
        ConfigField("path", "Database file"),
        ConfigField("query", "Read-only query"),
        ConfigField("label", "Label", required=False),
    )

    def fetch(self, config: Mapping[str, str]) -> list[Source]:
        label = (config.get("label") or "").strip() or self.name
        path = Path((config.get("path") or "").strip()).expanduser()
        query = (config.get("query") or "").strip()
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


connector = SqliteConnector()

try:
    register(connector)
except ValueError:      # already registered (module imported twice)
    pass
