
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from config import DATABASES


@contextmanager
def get_connection(database_name: str) -> Iterator[sqlite3.Connection]:
    """Open a database connection and close it safely."""

    if database_name not in DATABASES:
        raise ValueError(f"Unknown database: {database_name}")

    database_path = DATABASES[database_name]

    if not database_path.is_file():
        raise FileNotFoundError(f"Database not found: {database_path}")

    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row

    try:
        yield connection
    finally:
        connection.close()


def fetch_all(database_name: str, query: str, params: tuple = ()) -> list[dict]:
    """Execute a parameterized SELECT query and return dictionary rows."""

    with get_connection(database_name) as connection:
        cursor = connection.execute(query, params)
        return [dict(row) for row in cursor.fetchall()]


def get_table_names(database_name: str) -> list[str]:
    """Return available table names from a database."""

    rows = fetch_all(
        database_name,
        "SELECT name FROM sqlite_master WHERE type = ? ORDER BY name",
        ("table",),
    )

    return [row["name"] for row in rows]
