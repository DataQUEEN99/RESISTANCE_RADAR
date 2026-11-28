"""MySQL connection and live catalogue schema access."""

import os
from pathlib import Path
from typing import Any

import mysql.connector
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().with_name(".env"), override=False)


class DatabaseError(RuntimeError):
    """A safe-to-display database configuration, connection, or query error."""


def _connection_settings() -> dict[str, Any]:
    required = ("DB_HOST", "DB_USER", "DB_PASSWORD", "DB_NAME")
    missing = [key for key in required if not os.getenv(key)]
    if missing:
        raise DatabaseError(
            "Database configuration is incomplete. Add DB_HOST, DB_USER, "
            "DB_PASSWORD, and DB_NAME to your local .env file."
        )

    raw_port = os.getenv("DB_PORT", "3306")
    try:
        port = int(raw_port)
    except ValueError:
        raise DatabaseError("DB_PORT must be a number between 1 and 65535.") from None
    if not 1 <= port <= 65535:
        raise DatabaseError("DB_PORT must be a number between 1 and 65535.")

    return {
        "host": os.environ["DB_HOST"],
        "user": os.environ["DB_USER"],
        "password": os.environ["DB_PASSWORD"],
        "database": os.environ["DB_NAME"],
        "port": port,
        "connection_timeout": 5,
    }


def get_connection():
    """Open a connection without logging connection details or credentials."""
    settings = _connection_settings()
    try:
        return mysql.connector.connect(**settings, use_pure=True)
    except mysql.connector.Error:
        raise DatabaseError(
            "The database connection failed. Check your .env settings and confirm "
            "that the MySQL server is running."
        ) from None


def fetch_all(sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    """Execute a parameterized read query and always close its resources."""
    connection = get_connection()
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(sql, params)
        return cursor.fetchall()
    except mysql.connector.Error:
        raise DatabaseError(
            "The database query could not be completed. Check the existing database "
            "schema and permissions."
        ) from None
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def get_schema() -> dict[str, Any]:
    """Read table columns and foreign-key relationships from MySQL metadata."""
    database_name = _connection_settings()["database"]
    column_rows = fetch_all(
        """
        SELECT TABLE_NAME, COLUMN_NAME
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = %s
        ORDER BY TABLE_NAME, ORDINAL_POSITION
        """,
        (database_name,),
    )
    foreign_key_rows = fetch_all(
        """
        SELECT TABLE_NAME, COLUMN_NAME, REFERENCED_TABLE_NAME,
               REFERENCED_COLUMN_NAME
        FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE
        WHERE TABLE_SCHEMA = %s
          AND REFERENCED_TABLE_NAME IS NOT NULL
        """,
        (database_name,),
    )

    tables: dict[str, dict[str, Any]] = {}
    for row in column_rows:
        table_name = row["TABLE_NAME"]
        table_key = table_name.casefold()
        if table_key not in tables:
            tables[table_key] = {"name": table_name, "columns": {}}
        column_name = row["COLUMN_NAME"]
        tables[table_key]["columns"][column_name.casefold()] = column_name

    foreign_keys = [
        {
            "table": row["TABLE_NAME"],
            "column": row["COLUMN_NAME"],
            "referenced_table": row["REFERENCED_TABLE_NAME"],
            "referenced_column": row["REFERENCED_COLUMN_NAME"],
        }
        for row in foreign_key_rows
    ]
    return {"tables": tables, "foreign_keys": foreign_keys}


def quote_identifier(identifier: str) -> str:
    """Quote an identifier read from MySQL metadata."""
    return "`" + identifier.replace("`", "``") + "`"