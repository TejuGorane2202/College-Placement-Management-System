"""
Database configuration and PyMySQL connection helper for CampusConnect.

Connection parameters are resolved in this order:
1. Runtime overrides saved in Streamlit session_state (optional UI setup form)
2. Environment variables / .env file (DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME)
3. Sensible local MySQL defaults (localhost:3306, root, empty password, campusconnect_db)
"""

from __future__ import annotations

import os
from typing import Any, Optional, Tuple

import pymysql
from pymysql.cursors import DictCursor

try:
    from dotenv import load_dotenv

    _PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    load_dotenv(os.path.join(_PROJECT_ROOT, ".env"))
except Exception:
    # python-dotenv is optional; environment variables still work without it.
    pass

DEFAULT_DB_NAME = "campusconnect_db"


def get_db_config(include_db: bool = True) -> dict[str, Any]:
    """Return the active PyMySQL connection configuration dictionary."""
    override: dict[str, Any] = {}
    try:
        import streamlit as st

        if "db_config_override" in st.session_state and st.session_state["db_config_override"]:
            override = st.session_state["db_config_override"]
    except Exception:
        # Running outside Streamlit (e.g., CLI setup script)
        pass

    host = str(override.get("host") or os.getenv("DB_HOST", "localhost")).strip()
    port_raw = override.get("port") or os.getenv("DB_PORT", "3306")
    try:
        port = int(port_raw)
    except (TypeError, ValueError):
        port = 3306

    user = str(override.get("user") or os.getenv("DB_USER", "root")).strip()
    password = (
        override.get("password")
        if "password" in override
        else os.getenv("DB_PASSWORD", "")
    )
    database = str(override.get("database") or os.getenv("DB_NAME", DEFAULT_DB_NAME)).strip()

    config: dict[str, Any] = {
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "charset": "utf8mb4",
        "cursorclass": DictCursor,
        "autocommit": False,
        "connect_timeout": 5,
        "read_timeout": 15,
        "write_timeout": 15,
    }
    if include_db:
        config["database"] = database
    return config


def get_db_name() -> str:
    """Return the configured database name."""
    return str(get_db_config(include_db=True).get("database", DEFAULT_DB_NAME))


def format_db_error(exc: Exception) -> str:
    """Translate PyMySQL errors into clear, beginner-friendly messages."""
    err_str = str(exc)
    if isinstance(exc, pymysql.err.OperationalError) and exc.args:
        code = exc.args[0]
        if code == 2003:
            return (
                "Cannot connect to the MySQL server. Make sure MySQL 8.0 is installed "
                "and running on the configured host and port (default: localhost:3306)."
            )
        if code == 1045:
            return (
                "MySQL authentication failed (Access denied). Please verify your DB_USER "
                "and DB_PASSWORD in the .env file or in the connection settings below."
            )
        if code == 1049:
            return (
                f"Database '{get_db_name()}' does not exist yet. Click 'Initialize Database' "
                "or run `python database/setup_database.py` to create it automatically."
            )
    return f"Database error: {err_str}"


def get_connection(include_db: bool = True) -> pymysql.connections.Connection:
    """Create and return a new PyMySQL connection."""
    return pymysql.connect(**get_db_config(include_db=include_db))


def test_connection(include_db: bool = False) -> Tuple[bool, str]:
    """
    Verify connectivity to MySQL.
    Set include_db=False to test the server credentials before creating the database.
    """
    conn: Optional[pymysql.connections.Connection] = None
    try:
        conn = get_connection(include_db=include_db)
        with conn.cursor() as cursor:
            cursor.execute("SELECT VERSION() AS version")
            row = cursor.fetchone()
            version = row["version"] if row else "Unknown"
        return True, f"Connected to MySQL server (version {version})."
    except Exception as exc:
        return False, format_db_error(exc)
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def execute_query(
    query: str,
    params: Optional[tuple[Any, ...] | list[Any]] = None,
    fetch: Optional[str] = None,
) -> Any:
    """
    Execute a parameterized SQL query safely.

    Args:
        query: Parameterized SQL statement using %s placeholders.
        params: Tuple or list of query parameter values.
        fetch: "one" for a single dict, "all" for a list of dicts,
               "lastrowid" for inserted PK, "rowcount" for affected rows,
               or None to commit and return rowcount.
    """
    conn: Optional[pymysql.connections.Connection] = None
    try:
        conn = get_connection(include_db=True)
        with conn.cursor() as cursor:
            affected = cursor.execute(query, params or ())
            if fetch == "one":
                result = cursor.fetchone()
                conn.commit()
                return result
            if fetch == "all":
                result = cursor.fetchall()
                conn.commit()
                return list(result) if result else []
            if fetch == "lastrowid":
                last_id = cursor.lastrowid
                conn.commit()
                return last_id
            conn.commit()
            return affected
    except Exception:
        if conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass
        raise
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def execute_transaction(operations: list[tuple[str, tuple[Any, ...]]]) -> list[int]:
    """
    Execute multiple SQL statements atomically inside a single transaction.
    Returns a list of lastrowid values for each statement.
    """
    conn: Optional[pymysql.connections.Connection] = None
    last_ids: list[int] = []
    try:
        conn = get_connection(include_db=True)
        with conn.cursor() as cursor:
            for query, params in operations:
                cursor.execute(query, params)
                last_ids.append(cursor.lastrowid)
        conn.commit()
        return last_ids
    except Exception:
        if conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass
        raise
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
