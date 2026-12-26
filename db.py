import json
import os
import re
import sqlite3
import sys
from typing import Any

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ImportError:
    psycopg2 = None
    RealDictCursor = None

DATA_DIR = (
    os.path.dirname(os.path.abspath(sys.executable))
    if getattr(sys, "frozen", False)
    else os.path.dirname(os.path.abspath(__file__))
)
CONFIG_PATH = os.path.join(DATA_DIR, "db_config.json")
DEFAULT_SQLITE_PATH = os.path.join(DATA_DIR, "module_gen_data.db")

DEFAULT_CONFIG = {
    "backend": "sqlite",
    "sqlite_path": "module_gen_data.db",
    "host": "127.0.0.1",
    "port": 5432,
    "dbname": "postgres",
    "user": "postgres",
    "password": "",
}


def _resolve_sqlite_path(cfg: dict) -> str:
    raw = str(cfg.get("sqlite_path") or "module_gen_data.db").strip()
    if os.path.isabs(raw):
        return raw
    return os.path.join(DATA_DIR, raw)


def load_db_config() -> dict:
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            merged = {**DEFAULT_CONFIG, **data}
            if merged.get("backend") not in ("sqlite", "postgres"):
                merged["backend"] = "sqlite"
            return merged
        except Exception:
            pass
    return dict(DEFAULT_CONFIG)


def save_db_config(cfg: dict) -> dict:
    backend = str(cfg.get("backend") or "sqlite").strip().lower()
    if backend not in ("sqlite", "postgres"):
        backend = "sqlite"
    try:
        port = int(cfg.get("port") or 5432)
    except (TypeError, ValueError):
        port = 5432
    merged = {
        "backend": backend,
        "sqlite_path": str(cfg.get("sqlite_path") or "module_gen_data.db").strip(),
        "host": str(cfg.get("host") or "127.0.0.1").strip(),
        "port": port,
        "dbname": str(cfg.get("dbname") or "postgres").strip(),
        "user": str(cfg.get("user") or "postgres").strip(),
        "password": str(cfg.get("password") or ""),
    }
    os.makedirs(os.path.dirname(CONFIG_PATH) or ".", exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)
    return merged


def _connect_sqlite(cfg: dict) -> sqlite3.Connection:
    db_path = _resolve_sqlite_path(cfg)
    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def _connect_pg(cfg: dict, dbname_override: str | None = None):
    if psycopg2 is None:
        raise RuntimeError(
            "Chưa cài thư viện 'psycopg2-binary'. Chạy: pip install psycopg2-binary (hoặc chuyển về SQLite mặc định)."
        )
    return psycopg2.connect(
        host=cfg["host"],
        port=int(cfg["port"]),
        dbname=dbname_override or cfg["dbname"],
        user=cfg["user"],
        password=cfg["password"],
        connect_timeout=3,
    )


def _init_sqlite(cfg: dict) -> dict[str, Any]:
    db_path = _resolve_sqlite_path(cfg)
    conn = _connect_sqlite(cfg)
    try:
        with conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS module_templates (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    technical_name TEXT UNIQUE NOT NULL,
                    display_name TEXT NOT NULL,
                    odoo_target TEXT NOT NULL DEFAULT '18.0',
                    author TEXT DEFAULT '',
                    spec_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
                    updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS generation_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    technical_name TEXT NOT NULL,
                    display_name TEXT DEFAULT '',
                    target_dir TEXT NOT NULL,
                    files_count INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'success',
                    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
                );
                """
            )
        return {
            "connected": True,
            "backend": "sqlite",
            "dbname": os.path.basename(db_path),
            "path": db_path,
        }
    finally:
        conn.close()


def _init_pg(cfg: dict) -> dict[str, Any]:
    target_db = cfg["dbname"]
    pg_op_err = (psycopg2.OperationalError,) if psycopg2 is not None else ()

    try:
        conn = _connect_pg(cfg)
    except pg_op_err as exc:
        if f'database "{target_db}" does not exist' in str(exc):
            safe_db = re.sub(r'[^a-zA-Z0-9_-]', '', target_db)
            if not safe_db:
                raise ValueError(f"Tên database không hợp lệ: {target_db}") from exc
            admin_conn = _connect_pg(cfg, dbname_override="postgres")
            admin_conn.autocommit = True
            try:
                with admin_conn.cursor() as cur:
                    cur.execute(f'CREATE DATABASE "{safe_db}"')
            finally:
                admin_conn.close()
            conn = _connect_pg(cfg)
        else:
            raise

    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS module_templates (
                        id SERIAL PRIMARY KEY,
                        technical_name VARCHAR(120) UNIQUE NOT NULL,
                        display_name VARCHAR(255) NOT NULL,
                        odoo_target VARCHAR(20) NOT NULL DEFAULT '18.0',
                        author VARCHAR(255) DEFAULT '',
                        spec_json JSONB NOT NULL,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                    """
                )
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS generation_history (
                        id SERIAL PRIMARY KEY,
                        technical_name VARCHAR(120) NOT NULL,
                        display_name VARCHAR(255) DEFAULT '',
                        target_dir TEXT NOT NULL,
                        files_count INTEGER NOT NULL DEFAULT 0,
                        status VARCHAR(32) NOT NULL DEFAULT 'success',
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                    """
                )
        return {
            "connected": True,
            "backend": "postgres",
            "dbname": target_db,
            "host": cfg["host"],
            "port": cfg["port"],
        }
    finally:
        conn.close()


def init_db(cfg: dict | None = None) -> dict[str, Any]:
    """Ensure target database and tables exist. Returns status dict."""
    cfg = cfg or load_db_config()
    if cfg.get("backend", "sqlite") == "postgres":
        return _init_pg(cfg)
    return _init_sqlite(cfg)


def check_status() -> dict[str, Any]:
    cfg = load_db_config()
    backend = cfg.get("backend", "sqlite")
    try:
        return init_db(cfg)
    except Exception as exc:
        if backend == "postgres":
            return {
                "connected": False,
                "backend": "postgres",
                "dbname": cfg["dbname"],
                "host": cfg["host"],
                "port": cfg["port"],
                "error": str(exc),
            }
        db_path = _resolve_sqlite_path(cfg)
        return {
            "connected": False,
            "backend": "sqlite",
            "dbname": os.path.basename(db_path),
            "path": db_path,
            "error": str(exc),
        }


def save_template(spec: dict) -> dict:
    cfg = load_db_config()
    init_db(cfg)
    tech_name = (spec.get("technical_name") or "").strip()
    if not tech_name:
        raise ValueError("Cần nhập tên kỹ thuật module trước khi lưu mẫu.")
    display_name = (spec.get("display_name") or tech_name).strip()
    odoo_target = spec.get("odoo_target") or "18.0"
    author = (spec.get("author") or "").strip()
    spec_json_str = json.dumps(spec, ensure_ascii=False)

    if cfg.get("backend", "sqlite") == "postgres":
        conn = _connect_pg(cfg)
        try:
            with conn:
                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                    cur.execute(
                        """
                        INSERT INTO module_templates (technical_name, display_name, odoo_target, author, spec_json, updated_at)
                        VALUES (%s, %s, %s, %s, %s::jsonb, NOW())
                        ON CONFLICT (technical_name) DO UPDATE SET
                            display_name = EXCLUDED.display_name,
                            odoo_target = EXCLUDED.odoo_target,
                            author = EXCLUDED.author,
                            spec_json = EXCLUDED.spec_json,
                            updated_at = NOW()
                        RETURNING id, technical_name, display_name, odoo_target, author,
                                  to_char(updated_at, 'YYYY-MM-DD HH24:MI:SS') AS updated_at;
                        """,
                        (tech_name, display_name, odoo_target, author, spec_json_str),
                    )
                    return dict(cur.fetchone())
        finally:
            conn.close()

    conn = _connect_sqlite(cfg)
    try:
        with conn:
            conn.execute(
                """
                INSERT INTO module_templates (technical_name, display_name, odoo_target, author, spec_json, updated_at)
                VALUES (?, ?, ?, ?, ?, datetime('now','localtime'))
                ON CONFLICT(technical_name) DO UPDATE SET
                    display_name = excluded.display_name,
                    odoo_target = excluded.odoo_target,
                    author = excluded.author,
                    spec_json = excluded.spec_json,
                    updated_at = datetime('now','localtime');
                """,
                (tech_name, display_name, odoo_target, author, spec_json_str),
            )
            cur = conn.execute(
                """
                SELECT id, technical_name, display_name, odoo_target, author, updated_at
                FROM module_templates
                WHERE technical_name = ?;
                """,
                (tech_name,),
            )
            return dict(cur.fetchone())
    finally:
        conn.close()


def list_templates() -> list[dict]:
    cfg = load_db_config()
    init_db(cfg)
    if cfg.get("backend", "sqlite") == "postgres":
        conn = _connect_pg(cfg)
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT id, technical_name, display_name, odoo_target, author,
                           to_char(updated_at, 'YYYY-MM-DD HH24:MI:SS') AS updated_at
                    FROM module_templates
                    ORDER BY updated_at DESC;
                    """
                )
                return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()

    conn = _connect_sqlite(cfg)
    try:
        cur = conn.execute(
            """
            SELECT id, technical_name, display_name, odoo_target, author, updated_at
            FROM module_templates
            ORDER BY updated_at DESC, id DESC;
            """
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def get_template(template_id: int) -> dict | None:
    cfg = load_db_config()
    init_db(cfg)
    if cfg.get("backend", "sqlite") == "postgres":
        conn = _connect_pg(cfg)
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT id, spec_json FROM module_templates WHERE id = %s;", (template_id,))
                row = cur.fetchone()
                return dict(row) if row else None
        finally:
            conn.close()

    conn = _connect_sqlite(cfg)
    try:
        cur = conn.execute("SELECT id, spec_json FROM module_templates WHERE id = ?;", (template_id,))
        row = cur.fetchone()
        if not row:
            return None
        return {"id": row["id"], "spec_json": json.loads(row["spec_json"])}
    finally:
        conn.close()


def delete_template(template_id: int) -> bool:
    cfg = load_db_config()
    init_db(cfg)
    if cfg.get("backend", "sqlite") == "postgres":
        conn = _connect_pg(cfg)
        try:
            with conn:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM module_templates WHERE id = %s;", (template_id,))
                    return cur.rowcount > 0
        finally:
            conn.close()

    conn = _connect_sqlite(cfg)
    try:
        with conn:
            cur = conn.execute("DELETE FROM module_templates WHERE id = ?;", (template_id,))
            return cur.rowcount > 0
    finally:
        conn.close()


def export_all_templates() -> list[dict]:
    """Return full template specs for backup/transfer between devices."""
    cfg = load_db_config()
    init_db(cfg)
    if cfg.get("backend", "sqlite") == "postgres":
        conn = _connect_pg(cfg)
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT technical_name, display_name, odoo_target, author, spec_json,
                           to_char(updated_at, 'YYYY-MM-DD HH24:MI:SS') AS updated_at
                    FROM module_templates
                    ORDER BY updated_at DESC;
                    """
                )
                return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()

    conn = _connect_sqlite(cfg)
    try:
        cur = conn.execute(
            """
            SELECT technical_name, display_name, odoo_target, author, spec_json, updated_at
            FROM module_templates
            ORDER BY updated_at DESC, id DESC;
            """
        )
        items = []
        for row in cur.fetchall():
            d = dict(row)
            d["spec_json"] = json.loads(d["spec_json"])
            items.append(d)
        return items
    finally:
        conn.close()


def import_templates(items: list[dict]) -> int:
    """Import templates exported by export_all_templates() or raw spec dicts."""
    if not isinstance(items, list):
        raise ValueError("Danh sách mẫu import phải là một mảng JSON.")
    count = 0
    for item in items:
        if not isinstance(item, dict):
            continue
        spec = item.get("spec_json") if isinstance(item.get("spec_json"), dict) else item
        if not (spec.get("technical_name") or "").strip():
            continue
        save_template(spec)
        count += 1
    return count


def log_generation(technical_name: str, display_name: str, target_dir: str, files_count: int, status: str = "success"):
    cfg = load_db_config()
    try:
        init_db(cfg)
        if cfg.get("backend", "sqlite") == "postgres":
            conn = _connect_pg(cfg)
            try:
                with conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO generation_history (technical_name, display_name, target_dir, files_count, status)
                            VALUES (%s, %s, %s, %s, %s);
                            """,
                            (technical_name, display_name, target_dir, files_count, status),
                        )
            finally:
                conn.close()
            return

        conn = _connect_sqlite(cfg)
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO generation_history (technical_name, display_name, target_dir, files_count, status)
                    VALUES (?, ?, ?, ?, ?);
                    """,
                    (technical_name, display_name, target_dir, files_count, status),
                )
        finally:
            conn.close()
    except Exception:
        # Logging to DB should never break module generation if DB is offline
        pass


def list_history(limit: int = 20) -> list[dict]:
    cfg = load_db_config()
    init_db(cfg)
    if cfg.get("backend", "sqlite") == "postgres":
        conn = _connect_pg(cfg)
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT id, technical_name, display_name, target_dir, files_count, status,
                           to_char(created_at, 'YYYY-MM-DD HH24:MI:SS') AS created_at
                    FROM generation_history
                    ORDER BY created_at DESC
                    LIMIT %s;
                    """,
                    (limit,),
                )
                return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()

    conn = _connect_sqlite(cfg)
    try:
        cur = conn.execute(
            """
            SELECT id, technical_name, display_name, target_dir, files_count, status, created_at
            FROM generation_history
            ORDER BY created_at DESC, id DESC
            LIMIT ?;
            """,
            (limit,),
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()
