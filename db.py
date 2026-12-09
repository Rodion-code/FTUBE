# -*- coding: utf-8 -*-
"""Database layer supporting Turso (libSQL HTTP pipeline) with local SQLite fallback."""

import json
import os
import sqlite3
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

import requests


def _load_dotenv_if_present() -> None:
    """Load simple KEY=VALUE pairs from a local .env file without overriding existing env vars."""
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = val
    except OSError:
        pass


_load_dotenv_if_present()

DB_PATH: str = os.environ.get(
    "FTUBE_SQLITE_PATH",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "ftube.db"),
)


def _normalize_turso_url(raw_url: str) -> str:
    url = raw_url.strip().rstrip("/")
    if url.startswith("libsql://"):
        url = "https://" + url[len("libsql://"):]
    return url


def is_turso_configured() -> bool:
    return bool(os.environ.get("TURSO_DATABASE_URL", "").strip() and os.environ.get("TURSO_AUTH_TOKEN", "").strip())


def _encode_turso_arg(value: Any) -> Dict[str, Any]:
    if value is None:
        return {"type": "null"}
    if isinstance(value, bool):
        return {"type": "integer", "value": "1" if value else "0"}
    if isinstance(value, int):
        return {"type": "integer", "value": str(value)}
    if isinstance(value, float):
        return {"type": "float", "value": value}
    return {"type": "text", "value": str(value)}


def _decode_turso_cell(cell: Dict[str, Any]) -> Any:
    ctype = cell.get("type")
    if ctype == "null":
        return None
    val = cell.get("value")
    if ctype == "integer":
        return int(val)
    if ctype == "float":
        return float(val)
    return val


class TursoBackend:
    """Pure-Python client for Turso Hrana HTTP v2 pipeline API."""

    def __init__(self, database_url: str, auth_token: str, timeout: int = 10) -> None:
        self.base_url = _normalize_turso_url(database_url)
        self.endpoint = f"{self.base_url}/v2/pipeline"
        self.headers = {
            "Authorization": f"Bearer {auth_token.strip()}",
            "Content-Type": "application/json",
        }
        self.timeout = timeout

    def _run_pipeline(self, statements: Sequence[Tuple[str, Sequence[Any]]]) -> List[Dict[str, Any]]:
        requests_payload = [
            {
                "type": "execute",
                "stmt": {
                    "sql": sql,
                    "args": [_encode_turso_arg(a) for a in args],
                },
            }
            for sql, args in statements
        ]
        requests_payload.append({"type": "close"})
        res = requests.post(
            self.endpoint,
            headers=self.headers,
            json={"requests": requests_payload},
            timeout=self.timeout,
        )
        res.raise_for_status()
        body = res.json()
        results: List[Dict[str, Any]] = []
        for item in body.get("results", []):
            if item.get("type") == "error":
                err_msg = item.get("error", {}).get("message", "Turso query error")
                raise RuntimeError(err_msg)
            resp = item.get("response", {})
            if resp.get("type") == "execute":
                results.append(resp.get("result", {}))
        return results

    def execute_many_ddl(self, ddl_statements: Sequence[str]) -> None:
        self._run_pipeline([(sql, ()) for sql in ddl_statements])

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        res = self._run_pipeline([(sql, params)])[0]
        raw_id = res.get("last_insert_rowid")
        return int(raw_id) if raw_id is not None else 0

    def fetchall(self, sql: str, params: Sequence[Any] = ()) -> List[Dict[str, Any]]:
        res = self._run_pipeline([(sql, params)])[0]
        cols = [c["name"] for c in res.get("cols", [])]
        rows = []
        for raw_row in res.get("rows", []):
            rows.append({col: _decode_turso_cell(cell) for col, cell in zip(cols, raw_row)})
        return rows

    def fetchone(self, sql: str, params: Sequence[Any] = ()) -> Optional[Dict[str, Any]]:
        rows = self.fetchall(sql, params)
        return rows[0] if rows else None


class LocalSQLiteBackend:
    """Thread-safe local SQLite fallback backend."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def execute_many_ddl(self, ddl_statements: Sequence[str]) -> None:
        with self._conn() as conn:
            for sql in ddl_statements:
                conn.execute(sql)

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        with self._conn() as conn:
            cur = conn.execute(sql, params)
            return int(cur.lastrowid or 0)

    def fetchall(self, sql: str, params: Sequence[Any] = ()) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def fetchone(self, sql: str, params: Sequence[Any] = ()) -> Optional[Dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute(sql, params).fetchone()
            return dict(row) if row else None


SCHEMA_STATEMENTS: List[str] = [
    """
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS favorites (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        title TEXT NOT NULL,
        url TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS playlists (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        name TEXT NOT NULL,
        items TEXT NOT NULL DEFAULT '[]'
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        title TEXT NOT NULL,
        url TEXT NOT NULL,
        watched_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS channels (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        channel_id TEXT NOT NULL,
        channel_name TEXT NOT NULL,
        handle TEXT DEFAULT '',
        avatar TEXT DEFAULT ''
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS keywords (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        keyword TEXT NOT NULL
    )
    """,
]


def get_backend() -> Any:
    if is_turso_configured():
        return TursoBackend(
            os.environ["TURSO_DATABASE_URL"],
            os.environ["TURSO_AUTH_TOKEN"],
        )
    return LocalSQLiteBackend(DB_PATH)


def init_db() -> str:
    """Initialize schema on active backend and return backend label ('turso' or 'sqlite')."""
    backend = get_backend()
    backend.execute_many_ddl(SCHEMA_STATEMENTS)
    return "turso" if isinstance(backend, TursoBackend) else "sqlite"


def get_or_create_local_user(hash_fn: Any) -> Dict[str, Any]:
    backend = get_backend()
    row = backend.fetchone("SELECT id, username FROM users WHERE username = ?", ("local",))
    if row:
        return {"id": row["id"], "username": row["username"]}
    new_id = backend.execute(
        "INSERT INTO users (username, password) VALUES (?, ?)",
        ("local", hash_fn("local")),
    )
    return {"id": new_id, "username": "local"}


def get_user_by_id(user_id: int) -> Optional[Dict[str, Any]]:
    row = get_backend().fetchone("SELECT id, username FROM users WHERE id = ?", (user_id,))
    return {"id": row["id"], "username": row["username"]} if row else None


def get_user_by_username(username: str) -> Optional[Dict[str, Any]]:
    return get_backend().fetchone(
        "SELECT id, username, password FROM users WHERE username = ?",
        (username,),
    )


def create_user(username: str, password_hash: str) -> Dict[str, Any]:
    new_id = get_backend().execute(
        "INSERT INTO users (username, password) VALUES (?, ?)",
        (username, password_hash),
    )
    return {"id": new_id, "username": username}


def get_favorites(user_id: int) -> List[Dict[str, Any]]:
    return get_backend().fetchall(
        "SELECT * FROM favorites WHERE user_id = ? ORDER BY id DESC",
        (user_id,),
    )


def toggle_favorite(user_id: int, title: str, url: str) -> bool:
    """Toggle favorite state for url; returns True if now favorited, False if removed."""
    backend = get_backend()
    existing = backend.fetchone(
        "SELECT id FROM favorites WHERE user_id = ? AND url = ?",
        (user_id, url),
    )
    if existing:
        backend.execute("DELETE FROM favorites WHERE id = ?", (existing["id"],))
        return False
    backend.execute(
        "INSERT INTO favorites (user_id, title, url) VALUES (?, ?, ?)",
        (user_id, title, url),
    )
    return True


def get_playlists(user_id: int) -> List[Dict[str, Any]]:
    rows = get_backend().fetchall(
        "SELECT * FROM playlists WHERE user_id = ? ORDER BY id DESC",
        (user_id,),
    )
    for row in rows:
        try:
            row["items_list"] = json.loads(row.get("items") or "[]")
        except (TypeError, json.JSONDecodeError):
            row["items_list"] = []
    return rows


def create_playlist(user_id: int, name: str, items: Optional[List[Dict[str, Any]]] = None) -> int:
    return get_backend().execute(
        "INSERT INTO playlists (user_id, name, items) VALUES (?, ?, ?)",
        (user_id, name.strip(), json.dumps(items or [], ensure_ascii=False)),
    )


def delete_playlist(user_id: int, playlist_id: int) -> None:
    get_backend().execute(
        "DELETE FROM playlists WHERE id = ? AND user_id = ?",
        (playlist_id, user_id),
    )


def add_track_to_playlist(user_id: int, playlist_id: int, track: Dict[str, Any]) -> bool:
    backend = get_backend()
    row = backend.fetchone(
        "SELECT * FROM playlists WHERE id = ? AND user_id = ?",
        (playlist_id, user_id),
    )
    if not row:
        return False
    items = json.loads(row.get("items") or "[]")
    if any(item.get("url") == track.get("url") for item in items):
        return False
    items.append({
        "title": track.get("title") or track.get("raw_title", "Track"),
        "artist": track.get("artist", "Unknown Artist"),
        "url": track.get("url", ""),
        "duration": track.get("duration", ""),
        "channel": track.get("channel", ""),
    })
    backend.execute(
        "UPDATE playlists SET items = ? WHERE id = ? AND user_id = ?",
        (json.dumps(items, ensure_ascii=False), playlist_id, user_id),
    )
    return True


def remove_track_from_playlist(user_id: int, playlist_id: int, track_url: str) -> None:
    backend = get_backend()
    row = backend.fetchone(
        "SELECT * FROM playlists WHERE id = ? AND user_id = ?",
        (playlist_id, user_id),
    )
    if not row:
        return
    items = json.loads(row.get("items") or "[]")
    updated_items = [item for item in items if item.get("url") != track_url]
    backend.execute(
        "UPDATE playlists SET items = ? WHERE id = ? AND user_id = ?",
        (json.dumps(updated_items, ensure_ascii=False), playlist_id, user_id),
    )


def get_history(user_id: int, limit: int = 50) -> List[Dict[str, Any]]:
    return get_backend().fetchall(
        "SELECT * FROM history WHERE user_id = ? ORDER BY watched_at DESC, id DESC LIMIT ?",
        (user_id, limit),
    )


def add_history(user_id: int, title: str, url: str) -> None:
    if not url:
        return
    get_backend().execute(
        "INSERT INTO history (user_id, title, url) VALUES (?, ?, ?)",
        (user_id, title, url),
    )


def delete_history_item(user_id: int, history_id: int) -> None:
    get_backend().execute(
        "DELETE FROM history WHERE id = ? AND user_id = ?",
        (history_id, user_id),
    )


def clear_history(user_id: int) -> None:
    get_backend().execute("DELETE FROM history WHERE user_id = ?", (user_id,))


def get_keywords(user_id: int) -> List[Dict[str, Any]]:
    return get_backend().fetchall(
        "SELECT * FROM keywords WHERE user_id = ?",
        (user_id,),
    )


def get_user_channels(user_id: int) -> List[Dict[str, Any]]:
    return get_backend().fetchall(
        "SELECT * FROM channels WHERE user_id = ? ORDER BY id DESC",
        (user_id,),
    )


def add_user_channel(user_id: int, channel_info: Dict[str, Any]) -> bool:
    cid = channel_info.get("channel_id")
    if not cid:
        return False
    backend = get_backend()
    existing = backend.fetchone(
        "SELECT id FROM channels WHERE user_id = ? AND channel_id = ?",
        (user_id, cid),
    )
    if existing:
        return False
    backend.execute(
        "INSERT INTO channels (user_id, channel_id, channel_name, handle, avatar) VALUES (?, ?, ?, ?, ?)",
        (
            user_id,
            cid,
            channel_info.get("name", "Unknown Channel"),
            channel_info.get("handle", ""),
            channel_info.get("avatar", ""),
        ),
    )
    return True


def remove_user_channel(user_id: int, channel_id: str) -> None:
    get_backend().execute(
        "DELETE FROM channels WHERE user_id = ? AND channel_id = ?",
        (user_id, channel_id),
    )
