import argparse
import ast
import atexit
import csv
import io
import json
import os
import re
import secrets
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from datetime import datetime
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

import db
import docker_ops
from generator import (
    analyze_spec_warnings,
    build_module_zip,
    parse_quick_dsl,
    preview_module_files,
    write_module_to_dir,
)
from presets import DEMO_STUDIO_PRESET, KIEMTRA2_PRESET, get_preset, list_presets_meta

RESOURCE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = (
    os.path.dirname(os.path.abspath(sys.executable))
    if getattr(sys, "frozen", False)
    else os.path.dirname(os.path.abspath(__file__))
)
SETTINGS_PATH = os.path.join(DATA_DIR, "app_settings.json")
PID_PATH = os.path.join(DATA_DIR, "server.pid")
LOG_PATH = os.path.join(DATA_DIR, "server.log")
BACKUPS_DIR = os.path.join(DATA_DIR, "backups")
_CLI_ADDONS_OVERRIDE: str | None = None
_LOG_HANDLE = None
_ACCESS_TOKEN: str = ""
MAX_BODY_BYTES = 10 * 1024 * 1024


class _PayloadTooLargeError(Exception):
    pass


def _setup_logging(force_file: bool = False):
    """Redirect stdout/stderr to server.log when running via pythonw.exe or --log-file."""
    global _LOG_HANDLE
    if force_file or sys.stdout is None or sys.stderr is None:
        os.makedirs(DATA_DIR, exist_ok=True)
        _LOG_HANDLE = open(LOG_PATH, "a", encoding="utf-8", buffering=1)
        sys.stdout = _LOG_HANDLE
        sys.stderr = _LOG_HANDLE


def _write_pid_file(port: int):
    try:
        with open(PID_PATH, "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "port": port}, f)
    except OSError:
        pass


def _remove_pid_file():
    try:
        if os.path.isfile(PID_PATH):
            with open(PID_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if int(data.get("pid") or 0) == os.getpid():
                os.remove(PID_PATH)
    except Exception:
        pass


def _check_existing_instance() -> int | None:
    """Return active port if a previous instance recorded in server.pid is still healthy."""
    if not os.path.isfile(PID_PATH):
        return None
    try:
        with open(PID_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        port = int(data.get("port") or 0)
        if port <= 0:
            return None
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1.5) as r:
            if r.status == 200:
                return port
    except Exception:
        pass
    return None


def _save_autosave_backup(spec: dict) -> dict:
    os.makedirs(BACKUPS_DIR, exist_ok=True)
    clean_spec = dict(spec)
    icon = clean_spec.get("icon_base64") or ""
    if len(icon) > 200_000:
        clean_spec.pop("icon_base64", None)
    payload_str = json.dumps(clean_spec, ensure_ascii=False, indent=2)
    latest_path = os.path.join(BACKUPS_DIR, "autosave_latest.json")
    prev_str = ""
    if os.path.isfile(latest_path):
        try:
            with open(latest_path, "r", encoding="utf-8") as f:
                prev_str = f.read()
        except Exception:
            pass
    with open(latest_path, "w", encoding="utf-8") as f:
        f.write(payload_str)

    snap_name = "autosave_latest.json"
    if payload_str != prev_str:
        tech_slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", (clean_spec.get("technical_name") or "draft").strip()).strip("_") or "draft"
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        snap_name = f"snap_{ts}_{tech_slug}.json"
        with open(os.path.join(BACKUPS_DIR, snap_name), "w", encoding="utf-8") as f:
            f.write(payload_str)
        # Keep only 8 newest snapshots
        snaps = sorted(
            [fn for fn in os.listdir(BACKUPS_DIR) if fn.startswith("snap_") and fn.endswith(".json")],
            reverse=True,
        )
        for old_fn in snaps[8:]:
            try:
                os.remove(os.path.join(BACKUPS_DIR, old_fn))
            except OSError:
                pass

    return {
        "ok": True,
        "file": snap_name,
        "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def _list_backups() -> list[dict]:
    if not os.path.isdir(BACKUPS_DIR):
        return []
    items = []
    for fn in sorted(os.listdir(BACKUPS_DIR), reverse=True):
        if not fn.endswith(".json"):
            continue
        full = os.path.join(BACKUPS_DIR, fn)
        try:
            stat = os.stat(full)
            with open(full, "r", encoding="utf-8") as f:
                spec = json.load(f)
            items.append(
                {
                    "file": fn,
                    "technical_name": str(spec.get("technical_name") or ""),
                    "display_name": str(spec.get("display_name") or ""),
                    "models_count": len(spec.get("models") or []),
                    "updated_at": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                    "size": stat.st_size,
                }
            )
        except Exception:
            continue
    return items

def _local_addons_dir() -> str:
    return os.path.abspath(os.path.join(DATA_DIR, "addons"))


def _sibling_addons_dir() -> str:
    return os.path.abspath(os.path.join(DATA_DIR, "..", "addons"))


def _resolve_default_addons_dir() -> str:
    env_dir = os.environ.get("ODOO_ADDONS_DIR", "").strip()
    if env_dir:
        return os.path.abspath(env_dir)
    local_addons = _local_addons_dir()
    sibling = _sibling_addons_dir()
    discovered = docker_ops.discover_addons_dirs([local_addons, sibling])
    if discovered:
        return discovered[0]["path"]
    if os.path.isdir(local_addons):
        return local_addons
    if os.path.isdir(sibling):
        return sibling
    return os.path.join(DATA_DIR, "generated_addons")


def default_addons_dir() -> str:
    return _resolve_default_addons_dir()


def load_app_settings() -> dict:
    env_dir = os.environ.get("ODOO_ADDONS_DIR", "").strip()
    addons_dir = ""
    vault_dir = ""
    auto_sync_addons = True
    if os.path.exists(SETTINGS_PATH):
        try:
            with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                saved_addons = str(data.get("addons_dir") or "").strip()
                if saved_addons and os.path.isdir(os.path.abspath(saved_addons)):
                    addons_dir = os.path.abspath(saved_addons)
                saved_vault = str(data.get("vault_dir") or "").strip()
                if saved_vault:
                    vault_dir = os.path.abspath(saved_vault)
                if "auto_sync_addons" in data:
                    auto_sync_addons = bool(data.get("auto_sync_addons"))
        except Exception:
            pass
    if env_dir:
        addons_dir = os.path.abspath(env_dir)
    elif not addons_dir:
        addons_dir = _resolve_default_addons_dir()
    return {
        "addons_dir": addons_dir,
        "vault_dir": vault_dir,
        "auto_sync_addons": auto_sync_addons,
    }


def save_app_settings(cfg: dict) -> dict:
    existing = load_app_settings()
    addons_dir = str(cfg.get("addons_dir") if "addons_dir" in cfg else existing["addons_dir"]).strip()
    if not addons_dir:
        raise ValueError("Đường dẫn thư mục addons không được để trống.")
    abs_addons = os.path.abspath(addons_dir)
    os.makedirs(abs_addons, exist_ok=True)

    vault_raw = str(cfg.get("vault_dir") if "vault_dir" in cfg else existing["vault_dir"]).strip()
    abs_vault = ""
    if vault_raw:
        abs_vault = os.path.abspath(vault_raw)
        os.makedirs(abs_vault, exist_ok=True)

    auto_sync = bool(cfg.get("auto_sync_addons", existing["auto_sync_addons"]))
    saved = {
        "addons_dir": abs_addons,
        "vault_dir": abs_vault,
        "auto_sync_addons": auto_sync,
    }
    os.makedirs(os.path.dirname(SETTINGS_PATH) or ".", exist_ok=True)
    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(saved, f, ensure_ascii=False, indent=2)
    return saved


def get_addons_dir() -> str:
    if _CLI_ADDONS_OVERRIDE:
        return os.path.abspath(_CLI_ADDONS_OVERRIDE)
    return load_app_settings()["addons_dir"]


def _detect_lan_ip() -> str:
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        sock.close()
        return ip
    except Exception:
        return ""


def _validate_file_content(rel_path: str, content: str) -> tuple[bool, str]:
    base = os.path.basename(rel_path)
    if rel_path.endswith(".py"):
        try:
            ast.parse(content, filename=rel_path)
        except SyntaxError as exc:
            return False, f"Lỗi cú pháp Python dòng {exc.lineno}: {exc.msg}"
        if base == "__manifest__.py":
            try:
                parsed = ast.literal_eval(content)
                if not isinstance(parsed, dict):
                    return False, "__manifest__.py phải là một dict Python hợp lệ."
            except Exception as exc:
                return False, f"Lỗi cấu trúc __manifest__.py: {exc}"
        return True, f"Cú pháp {rel_path} hoàn toàn hợp lệ!"
    if rel_path.endswith(".xml"):
        try:
            ET.fromstring(content)
        except ET.ParseError as exc:
            return False, f"Lỗi cú pháp XML: {exc}"
        return True, f"Cú pháp {rel_path} hoàn toàn hợp lệ!"
    if base == "ir.model.access.csv":
        reader = csv.reader(io.StringIO(content))
        rows = [r for r in reader if any(cell.strip() for cell in r)]
        if not rows:
            return False, "ir.model.access.csv bị trống."
        expected = ["id", "name", "model_id:id", "group_id:id", "perm_read", "perm_write", "perm_create", "perm_unlink"]
        if [c.strip() for c in rows[0]] != expected:
            return False, f"Dòng tiêu đề CSV phải là: {','.join(expected)}"
        for i, row in enumerate(rows[1:], start=2):
            if len(row) != 8:
                return False, f"Dòng {i} trong ir.model.access.csv phải có đúng 8 cột (hiện có {len(row)})."
        return True, f"Cú pháp {rel_path} hợp lệ ({len(rows) - 1} dòng quyền)!"
    return True, f"File {rel_path} đã sẵn sàng."


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


class ModuleGenHandler(BaseHTTPRequestHandler):
    def _send_json(self, status: int, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length < 0 or length > MAX_BODY_BYTES:
            raise _PayloadTooLargeError(f"Payload vượt quá giới hạn cho phép ({MAX_BODY_BYTES // (1024 * 1024)} MB).")
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8")) if raw else {}

    def _is_same_origin(self) -> bool:
        origin = (self.headers.get("Origin") or "").strip()
        if not origin:
            return True
        if origin.lower() == "null":
            return False
        try:
            o_host = (urlparse(origin).hostname or "").lower()
            req_host_raw = (self.headers.get("Host") or "").strip()
            r_host = (urlparse(f"http://{req_host_raw}").hostname or "").lower()
        except Exception:
            return False
        if not o_host or not r_host:
            return False
        if o_host == r_host:
            return True
        loopbacks = {"127.0.0.1", "localhost", "::1"}
        return o_host in loopbacks and r_host in loopbacks

    def _is_authorized(self, qs: dict) -> bool:
        if not _ACCESS_TOKEN:
            return True
        hdr_tok = (self.headers.get("X-OMS-Token") or "").strip()
        if hdr_tok and secrets.compare_digest(hdr_tok, _ACCESS_TOKEN):
            return True
        q_tok = ((qs.get("token") or [""])[0]).strip()
        if q_tok and secrets.compare_digest(q_tok, _ACCESS_TOKEN):
            return True
        cookie_hdr = self.headers.get("Cookie") or ""
        if cookie_hdr:
            try:
                c = SimpleCookie()
                c.load(cookie_hdr)
                m = c.get("oms_token")
                if m and secrets.compare_digest(m.value, _ACCESS_TOKEN):
                    return True
            except Exception:
                pass
        return False

    def _send_zip(self, filename_stem: str, zip_bytes: bytes):
        safe_stem = re.sub(r"[^a-zA-Z0-9_.-]+", "_", (filename_stem or "module").strip()).strip("_") or "module"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Disposition", f'attachment; filename="{safe_stem}.zip"')
        self.send_header("Content-Length", str(len(zip_bytes)))
        self.end_headers()
        self.wfile.write(zip_bytes)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path in ("/", "/index.html"):
            if _ACCESS_TOKEN and not self._is_authorized(qs):
                msg = (
                    "<!DOCTYPE html><html lang='vi'><head><meta charset='utf-8'><title>Yêu cầu mã truy cập LAN</title></head>"
                    "<body style='font-family:Segoe UI,sans-serif;padding:40px;color:#212529;'>"
                    "<h2 style='color:#714b67;'>Yêu cầu mã truy cập LAN</h2>"
                    "<p>Server đang chạy chế độ LAN có bảo vệ bằng token. Hãy mở đúng đường dẫn kèm <code>?token=...</code> được in trên terminal của máy chủ.</p>"
                    "</body></html>"
                ).encode("utf-8")
                self.send_response(HTTPStatus.UNAUTHORIZED)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(msg)))
                self.end_headers()
                self.wfile.write(msg)
                return
            index_path = os.path.join(RESOURCE_DIR, "index.html")
            with open(index_path, "rb") as f:
                data = f.read()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            if _ACCESS_TOKEN:
                q_tok = ((qs.get("token") or [""])[0]).strip()
                if q_tok and secrets.compare_digest(q_tok, _ACCESS_TOKEN):
                    self.send_header("Set-Cookie", f"oms_token={_ACCESS_TOKEN}; HttpOnly; SameSite=Strict; Path=/")
            self.end_headers()
            self.wfile.write(data)
            return

        if path == "/api/health":
            settings = load_app_settings()
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "version": "2.2",
                    "pid": os.getpid(),
                    "addons_dir": get_addons_dir(),
                    "vault_dir": settings["vault_dir"],
                    "auto_sync_addons": settings["auto_sync_addons"],
                },
            )
            return

        if path.startswith("/api/") and not self._is_authorized(qs):
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Thiếu hoặc sai mã truy cập LAN (token)."})
            return

        if path == "/api/backup/list":
            self._send_json(HTTPStatus.OK, {"backups": _list_backups()})
            return

        if path == "/api/backup/load":
            fn = os.path.basename((qs.get("file") or [""])[0].strip())
            if not fn or not fn.endswith(".json"):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Tên file backup không hợp lệ."})
                return
            full = os.path.join(BACKUPS_DIR, fn)
            if not os.path.isfile(full):
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Không tìm thấy file backup."})
                return
            try:
                with open(full, "r", encoding="utf-8") as f:
                    spec = json.load(f)
                self._send_json(HTTPStatus.OK, {"file": fn, "spec": spec})
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if path == "/api/settings":
            settings = load_app_settings()
            self._send_json(
                HTTPStatus.OK,
                {
                    "addons_dir": get_addons_dir(),
                    "vault_dir": settings["vault_dir"],
                    "auto_sync_addons": settings["auto_sync_addons"],
                },
            )
            return

        if path == "/api/addons/discover":
            settings = load_app_settings()
            cur_addons = get_addons_dir()
            candidates = docker_ops.discover_addons_dirs([_local_addons_dir(), _sibling_addons_dir(), cur_addons])
            self._send_json(
                HTTPStatus.OK,
                {
                    "candidates": candidates,
                    "addons_dir": cur_addons,
                    "vault_dir": settings["vault_dir"],
                    "auto_sync_addons": settings["auto_sync_addons"],
                },
            )
            return

        if path == "/api/presets":
            self._send_json(HTTPStatus.OK, {"presets": list_presets_meta()})
            return

        if path.startswith("/api/preset/"):
            p_key = unquote(path.split("/api/preset/", 1)[1]).strip()
            spec = get_preset(p_key)
            if not spec:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Không tìm thấy mẫu '{p_key}'."})
                return
            self._send_json(HTTPStatus.OK, spec)
            return

        if path == "/api/docker/custom-state":
            db_name = (qs.get("db_name") or [""])[0].strip()
            odoo_container = (qs.get("odoo_container") or [""])[0].strip()
            db_container = (qs.get("db_container") or [""])[0].strip()
            try:
                state = docker_ops.list_odoo_custom_state(
                    get_addons_dir(),
                    db_name=db_name,
                    odoo_container=odoo_container,
                    db_container=db_container,
                )
                self._send_json(HTTPStatus.OK, state)
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if path == "/api/db/config":
            cfg = dict(db.load_db_config())
            cfg["has_password"] = bool(cfg.get("password"))
            cfg["password"] = ""
            self._send_json(HTTPStatus.OK, cfg)
            return

        if path == "/api/db/status":
            self._send_json(HTTPStatus.OK, db.check_status())
            return

        if path == "/api/templates/export":
            try:
                self._send_json(HTTPStatus.OK, {"templates": db.export_all_templates()})
            except Exception as exc:
                self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": str(exc), "templates": []})
            return

        if path == "/api/templates":
            try:
                self._send_json(HTTPStatus.OK, {"templates": db.list_templates()})
            except Exception as exc:
                self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": str(exc), "templates": []})
            return

        if path.startswith("/api/templates/"):
            try:
                tpl_id = int(path.rsplit("/", 1)[-1])
                tpl = db.get_template(tpl_id)
                if not tpl:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Không tìm thấy mẫu."})
                    return
                self._send_json(HTTPStatus.OK, tpl)
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if path == "/api/history":
            try:
                self._send_json(HTTPStatus.OK, {"history": db.list_history()})
            except Exception as exc:
                self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": str(exc), "history": []})
            return

        if path == "/api/docker/status":
            self._send_json(HTTPStatus.OK, docker_ops.get_docker_status())
            return

        if path == "/api/docker/databases":
            db_container = (qs.get("container") or [""])[0].strip()
            dbs = docker_ops.list_odoo_databases(db_container)
            self._send_json(HTTPStatus.OK, {"databases": dbs, "container": db_container})
            return

        if path == "/api/docker/logs":
            container = (qs.get("container") or [""])[0].strip()
            ok, out = docker_ops.get_odoo_logs(container_name=container, tail=80)
            self._send_json(HTTPStatus.OK if ok else HTTPStatus.BAD_REQUEST, {"ok": ok, "logs": out})
            return

        if path == "/api/addons":
            addons_dir = get_addons_dir()
            self._send_json(
                HTTPStatus.OK,
                {"addons_dir": addons_dir, "modules": docker_ops.list_addons_modules(addons_dir)},
            )
            return

        if path.startswith("/api/addons/zip/"):
            mod_name = unquote(path.split("/api/addons/zip/", 1)[1])
            zip_root = (qs.get("root") or [None])[0]
            try:
                zip_bytes = docker_ops.zip_existing_module(get_addons_dir(), mod_name, zip_root_name=zip_root)
                self._send_zip(zip_root or os.path.basename(mod_name), zip_bytes)
            except Exception as exc:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if not self._is_same_origin():
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Yêu cầu cross-origin bị từ chối (CSRF protection)."})
            return
        if not self._is_authorized(qs):
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Thiếu hoặc sai mã truy cập LAN (token)."})
            return

        try:
            body = self._read_json_body()
        except _PayloadTooLargeError as exc:
            self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": str(exc)})
            return
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"JSON không hợp lệ: {exc}"})
            return

        if path == "/api/backup/autosave":
            try:
                res = _save_autosave_backup(body)
                self._send_json(HTTPStatus.OK, res)
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
            return

        if path == "/api/shutdown":
            self._send_json(HTTPStatus.OK, {"ok": True, "message": "Đang tắt server..."})
            threading.Timer(0.3, self.server.shutdown).start()
            return

        if path == "/api/preflight":
            try:
                if isinstance(body, dict) and isinstance(body.get("spec"), dict):
                    spec = body["spec"]
                    db_name = str(body.get("db_name") or "").strip()
                    db_container = str(body.get("db_container") or "").strip()
                    odoo_container = str(body.get("odoo_container") or "").strip()
                    force_refresh = bool(body.get("force_refresh", False))
                else:
                    spec = body
                    db_name = ""
                    db_container = ""
                    odoo_container = ""
                    force_refresh = False
                res = docker_ops.preflight_check_odoo_db(
                    spec,
                    get_addons_dir(),
                    db_name=db_name,
                    db_container=db_container,
                    odoo_container=odoo_container,
                    force_refresh=force_refresh,
                )
                self._send_json(HTTPStatus.OK, res)
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "errors": [{"level": "error", "code": "ERROR", "message": str(exc)}], "warnings": []})
            return

        if path == "/api/docker/clean":
            try:
                res = docker_ops.clean_old_modules(
                    get_addons_dir(),
                    module_names=body.get("module_names"),
                    drop_orphan_tables=body.get("drop_orphan_tables"),
                    clean_disk=bool(body.get("clean_disk", True)),
                    clean_db=bool(body.get("clean_db", True)),
                    db_name=str(body.get("db_name") or "").strip(),
                    odoo_container=str(body.get("odoo_container") or "").strip(),
                    db_container=str(body.get("db_container") or "").strip(),
                )
                self._send_json(HTTPStatus.OK, res)
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
            return

        if path == "/api/settings":
            try:
                saved = save_app_settings(body)
                global _CLI_ADDONS_OVERRIDE
                if "addons_dir" in body:
                    _CLI_ADDONS_OVERRIDE = None
                msg = f"Đã cập nhật cấu hình! addons: {saved['addons_dir']}"
                if saved["vault_dir"]:
                    msg += f" | Kho riêng: {saved['vault_dir']}"
                self._send_json(HTTPStatus.OK, {"message": msg, **saved})
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if path == "/api/addons/sync-vault":
            try:
                settings = load_app_settings()
                vault_dir = (body.get("vault_dir") or settings["vault_dir"] or "").strip()
                if not vault_dir or not os.path.isdir(vault_dir):
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": "Chưa cấu hình hoặc không tìm thấy thư mục lưu trữ riêng (Vault)."},
                    )
                    return
                addons_dir = get_addons_dir()
                os.makedirs(addons_dir, exist_ok=True)
                only_mod = (body.get("module_name") or "").strip()
                synced = []
                if only_mod:
                    src = os.path.join(vault_dir, os.path.basename(only_mod))
                    dest, count = docker_ops.sync_module_dir(src, addons_dir)
                    synced.append({"name": os.path.basename(only_mod), "dest": dest, "files": count})
                else:
                    for entry in sorted(os.listdir(vault_dir)):
                        src = os.path.join(vault_dir, entry)
                        if os.path.isdir(src) and os.path.isfile(os.path.join(src, "__manifest__.py")):
                            dest, count = docker_ops.sync_module_dir(src, addons_dir)
                            synced.append({"name": entry, "dest": dest, "files": count})
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "message": f"Đã đồng bộ {len(synced)} module từ Kho riêng sang {addons_dir}",
                        "synced": synced,
                        "addons_dir": addons_dir,
                    },
                )
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if path == "/api/quick-parse":
            try:
                models = parse_quick_dsl(body.get("text", ""))
                self._send_json(HTTPStatus.OK, {"models": models})
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if path == "/api/validate-file":
            rel_path = (body.get("rel_path") or "").strip()
            content = body.get("content") or ""
            ok, msg = _validate_file_content(rel_path, content)
            if ok:
                self._send_json(HTTPStatus.OK, {"valid": True, "message": msg})
            else:
                self._send_json(HTTPStatus.BAD_REQUEST, {"valid": False, "error": msg})
            return

        if path == "/api/addons/save-file":
            mod_name = os.path.basename((body.get("module_name") or "").strip())
            rel_path = (body.get("rel_path") or "").strip().lstrip("/\\")
            content = body.get("content")
            if not mod_name or not rel_path or content is None:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Thiếu module_name, rel_path hoặc content."})
                return
            settings = load_app_settings()
            addons_dir = get_addons_dir()
            vault_dir = settings.get("vault_dir") or ""
            use_vault = bool(
                vault_dir and os.path.normcase(os.path.abspath(vault_dir)) != os.path.normcase(os.path.abspath(addons_dir))
            )
            primary_base = vault_dir if use_vault else addons_dir
            mod_root = os.path.abspath(os.path.join(primary_base, mod_name))
            target_file = os.path.abspath(os.path.join(mod_root, rel_path))
            if not target_file.startswith(mod_root + os.sep):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Đường dẫn file không hợp lệ."})
                return
            os.makedirs(os.path.dirname(target_file), exist_ok=True)
            with open(target_file, "w", encoding="utf-8") as f:
                f.write(content)
            msg = f"Đã lưu {rel_path} vào {mod_root}"
            if use_vault and settings.get("auto_sync_addons", True):
                mirror_root = os.path.abspath(os.path.join(addons_dir, mod_name))
                mirror_file = os.path.abspath(os.path.join(mirror_root, rel_path))
                if mirror_file.startswith(mirror_root + os.sep):
                    os.makedirs(os.path.dirname(mirror_file), exist_ok=True)
                    with open(mirror_file, "w", encoding="utf-8") as f:
                        f.write(content)
                    msg += f" (và đồng bộ sang {mirror_root})"
            self._send_json(HTTPStatus.OK, {"message": msg})
            return

        if path == "/api/docker/deploy":
            mod_name = (body.get("module_name") or "").strip()
            db_name = (body.get("db_name") or "").strip()
            mode = body.get("mode") or "upgrade"
            container_name = (body.get("container_name") or "").strip()
            if not mod_name:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "output": "Thiếu tên module."})
                return
            if not db_name:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "output": "Thiếu tên database Odoo."})
                return
            ok, out = docker_ops.deploy_module_to_odoo(mod_name, db_name, mode, container_name=container_name)
            self._send_json(HTTPStatus.OK if ok else HTTPStatus.BAD_REQUEST, {"ok": ok, "output": out})
            return

        if path == "/api/db/config":
            try:
                existing = db.load_db_config()
                if not body.get("password"):
                    body["password"] = existing.get("password", "")
                saved = db.save_db_config(body)
                status = db.init_db(saved)
                self._send_json(HTTPStatus.OK, status)
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"connected": False, "backend": body.get("backend", "sqlite"), "error": str(exc)})
            return

        if path == "/api/templates/import":
            try:
                items = body.get("templates") if isinstance(body, dict) else []
                count = db.import_templates(items)
                self._send_json(HTTPStatus.OK, {"message": f"Đã khôi phục {count} mẫu!", "count": count})
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Lỗi khôi phục mẫu: {exc}"})
            return

        if path == "/api/templates":
            try:
                row = db.save_template(body)
                backend = db.load_db_config().get("backend", "sqlite")
                label = "SQLite" if backend == "sqlite" else "PostgreSQL"
                self._send_json(HTTPStatus.OK, {"message": f"Đã lưu mẫu vào {label}.", "template": row})
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Lỗi lưu mẫu: {exc}"})
            return

        if path == "/api/preview":
            try:
                files = preview_module_files(body)
                self._send_json(HTTPStatus.OK, {"files": files})
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if path == "/api/generate":
            try:
                overwrite = bool(body.get("overwrite"))
                settings = load_app_settings()
                addons_dir = get_addons_dir()
                vault_dir = settings.get("vault_dir") or ""
                use_vault = bool(
                    vault_dir and os.path.normcase(os.path.abspath(vault_dir)) != os.path.normcase(os.path.abspath(addons_dir))
                )
                primary_base = vault_dir if use_vault else addons_dir
                target_dir, files = write_module_to_dir(body, primary_base, overwrite=overwrite)
                synced_to = ""
                msg = f"Đã tạo module thành công tại {target_dir}"
                if use_vault and settings.get("auto_sync_addons", True):
                    synced_to, _ = docker_ops.sync_module_dir(target_dir, addons_dir)
                    msg += f"\n→ Tự động đồng bộ sang: {synced_to}"
                db.log_generation(
                    body["technical_name"].strip(),
                    (body.get("display_name") or body["technical_name"]).strip(),
                    synced_to or target_dir,
                    len(files),
                )
                payload = {
                    "message": msg,
                    "target_dir": target_dir,
                    "files": files,
                    "warnings": analyze_spec_warnings(body),
                }
                if synced_to:
                    payload["synced_to"] = synced_to
                self._send_json(HTTPStatus.OK, payload)
            except (ValueError, FileExistsError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except Exception as exc:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Lỗi hệ thống: {exc}"})
            return

        if path == "/api/download-zip":
            try:
                zip_bytes = build_module_zip(body)
                zip_name = (body.get("zip_name") or body["technical_name"]).strip()
                self._send_zip(zip_name, zip_bytes)
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except Exception as exc:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Lỗi hệ thống: {exc}"})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_DELETE(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        if not self._is_same_origin():
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Yêu cầu cross-origin bị từ chối (CSRF protection)."})
            return
        if not self._is_authorized(qs):
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Thiếu hoặc sai mã truy cập LAN (token)."})
            return
        if path.startswith("/api/templates/"):
            try:
                tpl_id = int(path.rsplit("/", 1)[-1])
                ok = db.delete_template(tpl_id)
                self._send_json(HTTPStatus.OK, {"deleted": ok})
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def log_message(self, format, *args):
        try:
            if sys.stdout is not None:
                print(f"[ModuleGen] {self.address_string()} - {format % args}")
        except Exception:
            pass


def _bind_server(host: str, preferred_port: int, attempts: int = 35) -> tuple[ReusableThreadingHTTPServer, int]:
    last_err = None
    for port in range(preferred_port, preferred_port + attempts):
        try:
            return ReusableThreadingHTTPServer((host, port), ModuleGenHandler), port
        except OSError as exc:
            last_err = exc
    raise RuntimeError(f"Không tìm thấy cổng trống trong khoảng {preferred_port}-{preferred_port + attempts - 1}: {last_err}")


def main():
    parser = argparse.ArgumentParser(description="Odoo Module Studio Server")
    parser.add_argument("--host", default="127.0.0.1", help="Host để bind (mặc định: 127.0.0.1)")
    parser.add_argument("--lan", action="store_true", help="Cho phép thiết bị khác trong mạng Wi-Fi/LAN truy cập (bind 0.0.0.0)")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8765)), help="Cổng bắt đầu (tự chuyển cổng nếu bận)")
    parser.add_argument("--no-browser", action="store_true", help="Không tự mở trình duyệt")
    parser.add_argument("--addons-dir", default="", help="Đường dẫn thư mục addons đích")
    parser.add_argument("--token", default="", help="Mã truy cập tùy chọn (tự tạo khi dùng --lan)")
    parser.add_argument("--reuse-existing", action="store_true", help="Mở lại instance đang chạy nếu còn sống thay vì tạo tiến trình trùng")
    parser.add_argument("--new-instance", action="store_true", help="Luôn mở tiến trình mới, bỏ qua tự động dùng lại instance đang chạy")
    parser.add_argument("--log-file", action="store_true", help="Ghi log ra server.log (hữu ích khi chạy nền bằng pythonw)")
    args = parser.parse_args()

    _setup_logging(force_file=args.log_file)

    should_reuse = args.reuse_existing or (getattr(sys, "frozen", False) and not args.new_instance)
    if should_reuse:
        existing_port = _check_existing_instance()
        if existing_port:
            url = f"http://127.0.0.1:{existing_port}"
            print(f"[ModuleGen] Server đã chạy sẵn tại {url}, mở trình duyệt.")
            if not args.no_browser:
                webbrowser.open(url)
            return

    global _CLI_ADDONS_OVERRIDE
    if args.addons_dir:
        _CLI_ADDONS_OVERRIDE = os.path.abspath(args.addons_dir)

    host = "0.0.0.0" if args.lan else args.host
    global _ACCESS_TOKEN
    if args.token:
        _ACCESS_TOKEN = args.token.strip()
    elif host == "0.0.0.0":
        _ACCESS_TOKEN = secrets.token_urlsafe(12)
    else:
        _ACCESS_TOKEN = ""

    os.makedirs(get_addons_dir(), exist_ok=True)
    db_status = db.check_status()

    server, actual_port = _bind_server(host, args.port)
    _write_pid_file(actual_port)
    atexit.register(_remove_pid_file)
    local_url = f"http://127.0.0.1:{actual_port}" + (f"/?token={_ACCESS_TOKEN}" if _ACCESS_TOKEN else "")
    print("=" * 56)
    print(f"Odoo Module Studio đang chạy tại: {local_url} (PID {os.getpid()})")
    if host == "0.0.0.0":
        lan_ip = _detect_lan_ip()
        if lan_ip:
            print(f"Truy cập từ điện thoại / máy khác cùng Wi-Fi: http://{lan_ip}:{actual_port}/?token={_ACCESS_TOKEN}")
        print(f"Mã truy cập LAN (Token): {_ACCESS_TOKEN}")
    print(f"Thư mục addons đích: {get_addons_dir()}")
    if db_status.get("connected"):
        print(f"Lưu trữ mẫu: {db_status.get('backend').upper()} ({db_status.get('dbname')}) - SẴN SÀNG")
    else:
        print(f"Lưu trữ mẫu: {db_status.get('backend', '').upper()} chưa kết nối ({db_status.get('error', '')})")
    print("Dùng Stop_Background.bat hoặc nút Tắt server trên giao diện để dừng.")
    print("=" * 56)

    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(local_url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nĐã dừng server.")
    finally:
        server.server_close()
        _remove_pid_file()


if __name__ == "__main__":
    main()
