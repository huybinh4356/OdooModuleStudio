import ast
import io
import json
import os
import re
import shutil
import subprocess
import threading
import time
import zipfile

_DEPLOY_LOCK = threading.Lock()
_CACHE_TTL_SEC = 15.0
_DOCKER_STATUS_CACHE: dict = {"ts": 0.0, "data": None}
_PG_USER_CACHE: dict[str, str] = {}
_PREFLIGHT_DB_CACHE: dict[tuple[str, str], dict] = {}
SAFE_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")
WEB_PORT_RE = re.compile(r"(?:0\.0\.0\.0|127\.0\.0\.1|\[::\]|::):(\d+)->8069/tcp")
WSL_MOUNT_RE = re.compile(r"^/run/desktop/mnt/host/([a-zA-Z])(?:/(.*))?$")
LEGACY_MOUNT_RE = re.compile(r"^/host_mnt/([a-zA-Z])(?:/(.*))?$")
MSYS_MOUNT_RE = re.compile(r"^/([a-zA-Z])/(.*)$")


def _run(cmd: list[str], timeout: int = 30) -> tuple[int, str]:
    try:
        kwargs = {
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": timeout,
        }
        if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        proc = subprocess.run(cmd, **kwargs)
        output = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        return proc.returncode, output.strip()
    except FileNotFoundError:
        return 127, "Không tìm thấy lệnh 'docker'. Hãy cài hoặc mở Docker Desktop."
    except subprocess.TimeoutExpired:
        return 124, f"Lệnh bị quá thời gian ({timeout}s)."
    except Exception as exc:
        return 1, str(exc)


def _is_safe_identifier(name: str) -> bool:
    return bool(name and SAFE_NAME_RE.match(name))


def _parse_web_url(ports_str: str) -> str:
    m = WEB_PORT_RE.search(ports_str or "")
    if m:
        return f"http://localhost:{m.group(1)}"
    return ""


def _invalidate_docker_caches() -> None:
    _DOCKER_STATUS_CACHE["ts"] = 0.0
    _DOCKER_STATUS_CACHE["data"] = None
    _PREFLIGHT_DB_CACHE.clear()


def get_docker_status(force_refresh: bool = False) -> dict:
    now = time.monotonic()
    if (not force_refresh) and _DOCKER_STATUS_CACHE["data"] is not None and (now - _DOCKER_STATUS_CACHE["ts"]) < _CACHE_TTL_SEC:
        return dict(_DOCKER_STATUS_CACHE["data"])
    rc, info_out = _run(["docker", "info", "--format", "{{.ServerVersion}}"], timeout=5)
    if rc != 0:
        res = {
            "docker_running": False,
            "error": info_out or "Docker Desktop chưa chạy.",
            "odoo_containers": [],
            "db_containers": [],
            "default_odoo_container": "",
            "default_db_container": "",
        }
        _DOCKER_STATUS_CACHE["ts"] = now
        _DOCKER_STATUS_CACHE["data"] = res
        return dict(res)

    p_rc, ps_out = _run(
        ["docker", "ps", "-a", "--format", "{{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}"],
        timeout=6,
    )
    odoo_containers = []
    db_containers = []
    if p_rc == 0 and ps_out:
        for line in ps_out.splitlines():
            parts = line.split("\t")
            if len(parts) < 3:
                continue
            name = parts[0].strip()
            image = parts[1].strip()
            status = parts[2].strip()
            ports = parts[3].strip() if len(parts) > 3 else ""
            running = status.lower().startswith("up")

            name_l = name.lower()
            image_l = image.lower()
            is_db = ("postgres" in image_l) or name_l.endswith("-db") or name_l.endswith("_db")
            is_odoo = (("odoo" in image_l) or ("odoo" in name_l)) and not is_db

            info = {
                "name": name,
                "image": image,
                "status": status,
                "running": running,
                "ports": ports,
                "web_url": _parse_web_url(ports) if is_odoo else "",
            }
            if is_db:
                db_containers.append(info)
            elif is_odoo:
                odoo_containers.append(info)

    default_odoo = next((c["name"] for c in odoo_containers if c["running"]), "")
    if not default_odoo and odoo_containers:
        default_odoo = odoo_containers[0]["name"]

    default_db = next((c["name"] for c in db_containers if c["running"]), "")
    if not default_db and db_containers:
        default_db = db_containers[0]["name"]

    res = {
        "docker_running": True,
        "server_version": info_out,
        "odoo_containers": odoo_containers,
        "db_containers": db_containers,
        "default_odoo_container": default_odoo,
        "default_db_container": default_db,
    }
    _DOCKER_STATUS_CACHE["ts"] = now
    _DOCKER_STATUS_CACHE["data"] = res
    return dict(res)


def inspect_container_env(container_name: str) -> dict[str, str]:
    if not _is_safe_identifier(container_name):
        return {}
    rc, out = _run(
        ["docker", "inspect", "--format", "{{json .Config.Env}}", container_name],
        timeout=5,
    )
    if rc != 0 or not out:
        return {}
    try:
        env_list = json.loads(out.splitlines()[0])
    except Exception:
        return {}
    result = {}
    wanted = {"HOST", "USER", "PASSWORD", "PORT", "POSTGRES_USER", "POSTGRES_PASSWORD"}
    for entry in env_list or []:
        if "=" in entry:
            k, v = entry.split("=", 1)
            if k in wanted:
                result[k] = v
    return result


def list_odoo_databases(db_container: str) -> list[str]:
    if not db_container:
        status = get_docker_status()
        db_container = status.get("default_db_container", "")
    if not _is_safe_identifier(db_container):
        return []

    env = inspect_container_env(db_container)
    pg_user = env.get("POSTGRES_USER") or ""
    candidates = [u for u in (pg_user, "odoo", "postgres") if u]
    seen = set()
    query = (
        "SELECT datname FROM pg_database "
        "WHERE datistemplate = false AND datname <> 'postgres' "
        "ORDER BY datname;"
    )
    for user in candidates:
        if user in seen:
            continue
        seen.add(user)
        rc, out = _run(
            ["docker", "exec", db_container, "psql", "-U", user, "-d", "postgres", "-t", "-A", "-c", query],
            timeout=6,
        )
        if rc == 0:
            dbs = [line.strip() for line in out.splitlines() if line.strip() and not line.strip().startswith("WARNING")]
            return dbs
    return []


def get_odoo_logs(container_name: str = "", tail: int = 80) -> tuple[bool, str]:
    if not container_name:
        container_name = get_docker_status().get("default_odoo_container", "")
    if not _is_safe_identifier(container_name):
        return False, "Không tìm thấy container Odoo hợp lệ."
    rc, out = _run(["docker", "logs", "--tail", str(tail), container_name], timeout=10)
    return rc == 0, out


def deploy_module_to_odoo(
    module_name: str,
    db_name: str,
    mode: str = "upgrade",
    container_name: str = "",
) -> tuple[bool, str]:
    if not _is_safe_identifier(module_name):
        return False, f"Tên module không hợp lệ: '{module_name}'"
    if not _is_safe_identifier(db_name):
        return False, f"Tên database Odoo không hợp lệ: '{db_name}'"

    if not container_name:
        status = get_docker_status()
        if not status.get("docker_running"):
            return False, status.get("error") or "Docker Desktop chưa chạy."
        container_name = status.get("default_odoo_container", "")
    if not _is_safe_identifier(container_name):
        return False, "Không tìm thấy container Odoo đang chạy. Hãy chọn container hoặc mở Docker Desktop."

    # Acquire process-wide deploy lock so concurrent installs/upgrades/cleans never collide on ir_module_module
    with _DEPLOY_LOCK:
        # Defensive sweep: remove any stale base.module_* xmlids whose ir_module_module row was deleted earlier
        db_container = get_docker_status().get("default_db_container", "")
        if _is_safe_identifier(db_container):
            _sweep_orphan_module_xmlids(db_container, db_name)

        env = inspect_container_env(container_name)
        flag = "-i" if mode == "install" else "-u"

        cmd = ["docker", "exec", container_name, "odoo"]
        conf_rc, _ = _run(["docker", "exec", container_name, "test", "-f", "/etc/odoo/odoo.conf"], timeout=4)
        if conf_rc == 0:
            cmd.extend(["-c", "/etc/odoo/odoo.conf"])

        if env.get("HOST"):
            cmd.append(f"--db_host={env['HOST']}")
        if env.get("PORT"):
            cmd.append(f"--db_port={env['PORT']}")
        if env.get("USER"):
            cmd.append(f"--db_user={env['USER']}")
        if env.get("PASSWORD"):
            cmd.append(f"--db_password={env['PASSWORD']}")

        cmd.extend(["-d", db_name, flag, module_name, "--no-http", "--max-cron-threads=0", "--stop-after-init"])

        rc, out = 1, ""
        backoffs = (1.5, 3.0)
        for attempt in range(3):
            rc, out = _run(cmd, timeout=90)
            if rc == 0:
                break
            is_serialization = (
                "could not serialize access due to concurrent update" in out
                or "SerializationFailure" in out
            )
            if not is_serialization or attempt >= len(backoffs):
                return False, out
            time.sleep(backoffs[attempt])

        r_rc, r_out = _run(["docker", "restart", container_name], timeout=25)
        _invalidate_docker_caches()
        if r_rc != 0:
            return False, f"Đã {mode} module nhưng lỗi restart '{container_name}':\n{r_out}"
        return (
            True,
            f"Đã {mode} module '{module_name}' trên DB '{db_name}' (container '{container_name}') và khởi động lại thành công!\n\n{out[-1200:]}",
        )


def _read_manifest_meta(manifest_path: str) -> tuple[str, str]:
    try:
        with open(manifest_path, "r", encoding="utf-8") as f:
            data = ast.literal_eval(f.read())
        if isinstance(data, dict):
            return str(data.get("name") or ""), str(data.get("version") or "")
    except Exception:
        pass
    return "", ""


def list_addons_modules(addons_dir: str) -> list[dict]:
    if not os.path.isdir(addons_dir):
        return []
    result = []
    for entry in sorted(os.listdir(addons_dir)):
        full = os.path.join(addons_dir, entry)
        if not os.path.isdir(full):
            continue
        manifest = os.path.join(full, "__manifest__.py")
        has_manifest = os.path.isfile(manifest)
        display_name, version = _read_manifest_meta(manifest) if has_manifest else ("", "")
        result.append(
            {
                "name": entry,
                "has_manifest": has_manifest,
                "display_name": display_name,
                "version": version,
                "path": full,
            }
        )
    return result


def zip_existing_module(addons_dir: str, module_name: str, zip_root_name: str | None = None) -> bytes:
    safe_name = os.path.basename(module_name.strip())
    target = os.path.join(addons_dir, safe_name)
    if not os.path.isdir(target):
        raise FileNotFoundError(f"Không tìm thấy module '{safe_name}' trong addons/.")

    root_name = os.path.basename((zip_root_name or safe_name).strip()) or safe_name
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(target):
            if "__pycache__" in root.split(os.sep):
                continue
            for fn in files:
                if fn.endswith(".pyc"):
                    continue
                abs_file = os.path.join(root, fn)
                rel_inside = os.path.relpath(abs_file, target)
                zf.write(abs_file, os.path.join(root_name, rel_inside))
    return buf.getvalue()


def normalize_docker_host_path(raw_path: str, is_windows: bool | None = None) -> str:
    """Convert Docker Desktop WSL2/legacy mount paths into native host paths."""
    p = str(raw_path or "").strip()
    if not p:
        return ""
    win = (os.name == "nt") if is_windows is None else is_windows
    if win:
        for pattern in (WSL_MOUNT_RE, LEGACY_MOUNT_RE, MSYS_MOUNT_RE):
            m = pattern.match(p)
            if m:
                drive = m.group(1).upper()
                rest = (m.group(2) or "").replace("/", "\\")
                return os.path.normpath(f"{drive}:\\{rest}" if rest else f"{drive}:\\")
    return os.path.normpath(p)


def discover_addons_dirs(extra_candidates: list[str] | None = None) -> list[dict]:
    """Auto-discover Odoo addons/ directories from Docker bind-mounts and common local paths."""
    found: list[dict] = []
    seen_keys: set[str] = set()

    def _add(path_str: str, source: str, priority: int, running: bool = False):
        if not path_str:
            return
        abs_path = os.path.abspath(os.path.expanduser(path_str))
        if not os.path.isdir(abs_path):
            return
        key = os.path.normcase(abs_path)
        if key in seen_keys:
            return
        seen_keys.add(key)
        found.append(
            {
                "path": abs_path,
                "source": source,
                "priority": priority,
                "running": bool(running),
            }
        )

    # Priority 1: Docker bind-mounts on Odoo containers (running first)
    status = get_docker_status()
    if status.get("docker_running"):
        odoo_list = sorted(
            status.get("odoo_containers") or [],
            key=lambda c: (not bool(c.get("running")), c.get("name") or ""),
        )
        for c in odoo_list:
            cname = c.get("name") or ""
            if not _is_safe_identifier(cname):
                continue
            rc, out = _run(["docker", "inspect", "--format", "{{json .Mounts}}", cname], timeout=5)
            if rc != 0 or not out:
                continue
            try:
                mounts = json.loads(out.splitlines()[0]) or []
            except Exception:
                continue
            for m in mounts:
                if (m.get("Type") or "").lower() != "bind":
                    continue
                dest = str(m.get("Destination") or "")
                if "addons" not in dest.lower():
                    continue
                host_path = normalize_docker_host_path(m.get("Source") or "")
                if host_path:
                    _add(host_path, f"Docker ({cname} → {dest})", 1, running=bool(c.get("running")))

    # Priority 2: Extra hints & common local Odoo paths
    common_paths: list[str] = []
    if extra_candidates:
        common_paths.extend(extra_candidates)
    if os.name == "nt":
        common_paths.extend([r"C:\Odoo-Docker\addons", r"D:\Odoo-Docker\addons"])
    home = os.path.expanduser("~")
    common_paths.extend([
        os.path.join(home, "Odoo-Docker", "addons"),
        os.path.join(home, "odoo", "addons"),
        os.path.join(home, "extra-addons"),
    ])
    for cand in common_paths:
        _add(cand, "Thư mục trên máy", 2, running=False)

    found.sort(key=lambda item: (item["priority"], not item["running"]))
    return found


def sync_module_dir(src_module_dir: str, dest_addons_dir: str) -> tuple[str, int]:
    """Mirror a module folder from Vault into dest_addons_dir and clean stale .py/.xml files."""
    src_abs = os.path.abspath(src_module_dir)
    if not os.path.isdir(src_abs):
        raise FileNotFoundError(f"Không tìm thấy thư mục module nguồn: '{src_abs}'")
    mod_name = os.path.basename(src_abs)
    dest_abs = os.path.abspath(dest_addons_dir)
    dest_target = os.path.join(dest_abs, mod_name)

    if os.path.normcase(src_abs) == os.path.normcase(dest_target):
        return dest_target, 0

    os.makedirs(dest_target, exist_ok=True)
    copied = 0
    src_rel_set: set[str] = set()

    for root, dirs, files in os.walk(src_abs):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for fn in files:
            if fn.endswith(".pyc"):
                continue
            src_file = os.path.join(root, fn)
            rel_path = os.path.relpath(src_file, src_abs)
            rel_posix = rel_path.replace(os.sep, "/")
            src_rel_set.add(rel_posix)
            dst_file = os.path.join(dest_target, rel_path)
            os.makedirs(os.path.dirname(dst_file), exist_ok=True)
            shutil.copy2(src_file, dst_file)
            copied += 1

    # Remove stale generated .py/.xml files inside managed subfolders
    for sub in ("models", "views", "data", "demo"):
        sub_dir = os.path.join(dest_target, sub)
        if not os.path.isdir(sub_dir):
            continue
        for fn in os.listdir(sub_dir):
            if not (fn.endswith(".py") or fn.endswith(".xml")):
                continue
            rel_posix = f"{sub}/{fn}"
            if rel_posix not in src_rel_set:
                try:
                    os.remove(os.path.join(sub_dir, fn))
                except OSError:
                    pass
    return dest_target, copied


VALID_PG_IDENT_RE = re.compile(r"^[a-z][a-z0-9_]*$")
CORE_TABLE_PREFIXES = (
    "ir_", "res_", "mail_", "bus_", "web_", "website_", "base_", "account_",
    "sale_", "stock_", "hr_", "crm_", "product_", "purchase_", "payment_",
    "utm_", "iap_", "sms_", "snailmail_", "digest_", "calendar_", "resource_",
    "rating_", "barcodes_", "auth_", "onboarding_", "privacy_", "report_",
    "spreadsheet_", "uom_", "decimal_", "fetchmail_", "google_", "phone_",
    "social_", "theme_", "portal_", "delivery_", "analytic_", "partner_",
    "change_", "wizard_", "pg_", "sql_",
)
BASELINE_CORE_MODULES = {
    "base", "web", "mail", "bus", "auth_signup", "portal", "website",
    "account", "sale", "stock", "hr", "crm", "purchase", "product",
    "contacts", "l10n_vn",
}


def _is_protected_table(table_name: str) -> bool:
    t = str(table_name or "").strip()
    return (not VALID_PG_IDENT_RE.match(t)) or t.startswith(CORE_TABLE_PREFIXES)


def _sql_lit(val: str) -> str:
    return "'" + str(val or "").replace("'", "''") + "'"


def _resolve_containers(odoo_container: str = "", db_container: str = "", force_refresh: bool = False) -> tuple[dict, str, str]:
    status = get_docker_status(force_refresh=force_refresh)
    o_c = (odoo_container or "").strip() or status.get("default_odoo_container", "")
    d_c = (db_container or "").strip() or status.get("default_db_container", "")
    return status, o_c, d_c


def _resolve_pg_user(db_container: str) -> str:
    if db_container in _PG_USER_CACHE:
        return _PG_USER_CACHE[db_container]
    env = inspect_container_env(db_container)
    pg_user = env.get("POSTGRES_USER") or ""
    seen = set()
    for user in (pg_user, "odoo", "postgres"):
        if not user or user in seen:
            continue
        seen.add(user)
        rc, _ = _run(
            ["docker", "exec", db_container, "psql", "-U", user, "-d", "postgres", "-t", "-A", "-c", "SELECT 1;"],
            timeout=5,
        )
        if rc == 0:
            _PG_USER_CACHE[db_container] = user
            return user
    return pg_user or "odoo"


def _run_psql(db_container: str, db_name: str, sql: str, timeout: int = 12) -> tuple[bool, str]:
    if not _is_safe_identifier(db_container) or not _is_safe_identifier(db_name):
        return False, "Tên container hoặc database không hợp lệ."
    user = _resolve_pg_user(db_container)
    rc, out = _run(
        ["docker", "exec", db_container, "psql", "-U", user, "-d", db_name, "-v", "ON_ERROR_STOP=1", "-t", "-A", "-F", "|", "-c", sql],
        timeout=timeout,
    )
    return rc == 0, out


def _sweep_orphan_module_xmlids(db_container: str, db_name: str) -> tuple[bool, str]:
    sql = (
        "DELETE FROM ir_model_data d "
        "WHERE d.model = 'ir.module.module' "
        "AND NOT EXISTS (SELECT 1 FROM ir_module_module m WHERE m.id = d.res_id);"
    )
    return _run_psql(db_container, db_name, sql, timeout=10)


def _get_core_odoo_modules(odoo_container: str) -> set[str]:
    core = set(BASELINE_CORE_MODULES)
    if _is_safe_identifier(odoo_container):
        rc, out = _run(
            ["docker", "exec", odoo_container, "ls", "/usr/lib/python3/dist-packages/odoo/addons"],
            timeout=6,
        )
        if rc == 0 and out:
            for line in out.splitlines():
                name = line.strip()
                if name:
                    core.add(name)
    return core


def list_odoo_custom_state(
    addons_dir: str,
    db_name: str = "",
    odoo_container: str = "",
    db_container: str = "",
) -> dict:
    addons_modules = list_addons_modules(addons_dir)
    disk_names = {m["name"] for m in addons_modules}
    status, o_c, d_c = _resolve_containers(odoo_container, db_container)
    docker_running = bool(status.get("docker_running"))
    resolved_db = (db_name or "").strip()
    db_custom_modules: list[dict] = []
    orphan_tables: list[dict] = []

    if docker_running and d_c:
        if not resolved_db:
            dbs = list_odoo_databases(d_c)
            resolved_db = dbs[0] if dbs else ""
        if resolved_db:
            core_mods = _get_core_odoo_modules(o_c) if o_c else set(BASELINE_CORE_MODULES)
            ok, out = _run_psql(
                d_c,
                resolved_db,
                "SELECT name, state, COALESCE(author, '') FROM ir_module_module "
                "WHERE state <> 'uninstallable' ORDER BY name;",
            )
            if ok and out:
                for line in out.splitlines():
                    parts = line.split("|", 2)
                    if len(parts) < 2:
                        continue
                    m_name = parts[0].strip()
                    m_state = parts[1].strip()
                    m_author = parts[2].strip() if len(parts) > 2 else ""
                    if not m_name or m_name in core_mods:
                        continue
                    db_custom_modules.append({
                        "name": m_name,
                        "state": m_state,
                        "author": m_author,
                        "on_disk": m_name in disk_names,
                        "orphan": m_name not in disk_names,
                    })

            t_sql = (
                "SELECT t.table_name FROM information_schema.tables t "
                "WHERE t.table_schema = 'public' AND t.table_type = 'BASE TABLE' "
                "AND t.table_name NOT IN (SELECT REPLACE(model, '.', '_') FROM ir_model) "
                "AND t.table_name NOT IN (SELECT relation_table FROM ir_model_fields WHERE relation_table IS NOT NULL) "
                "ORDER BY t.table_name;"
            )
            t_ok, t_out = _run_psql(d_c, resolved_db, t_sql)
            if t_ok and t_out:
                for raw_t in t_out.splitlines():
                    tbl = raw_t.strip()
                    if not tbl or _is_protected_table(tbl):
                        continue
                    c_ok, c_out = _run_psql(d_c, resolved_db, f'SELECT COUNT(*) FROM "{tbl}";')
                    row_cnt = 0
                    if c_ok and c_out.strip().splitlines():
                        try:
                            row_cnt = int(c_out.strip().splitlines()[-1].strip())
                        except ValueError:
                            row_cnt = 0
                    orphan_tables.append({"table": tbl, "rows": row_cnt})

    return {
        "docker_running": docker_running,
        "db_name": resolved_db,
        "odoo_container": o_c,
        "db_container": d_c,
        "addons_modules": addons_modules,
        "db_custom_modules": db_custom_modules,
        "orphan_tables": orphan_tables,
    }


def preflight_check_odoo_db(
    spec: dict,
    addons_dir: str,
    db_name: str = "",
    db_container: str = "",
    odoo_container: str = "",
    force_refresh: bool = False,
) -> dict:
    from generator import VALID_TECH_NAME_RE, analyze_spec_warnings, validate_spec

    errors: list[dict] = [
        {"level": "error", "code": "VALIDATION", "model": "", "field": "", "message": msg, "suggestion": ""}
        for msg in validate_spec(spec)
    ]
    warnings: list[dict] = list(analyze_spec_warnings(spec))

    tech_name = (spec.get("technical_name") or "").strip()
    if tech_name and addons_dir:
        target_dir = os.path.join(addons_dir, tech_name)
        if os.path.exists(target_dir):
            if not spec.get("overwrite"):
                errors.append({
                    "level": "error",
                    "code": "ADDONS_EXISTS",
                    "model": "",
                    "field": "",
                    "message": f"Thư mục '{target_dir}' đã tồn tại và đang tắt ghi đè.",
                    "suggestion": "",
                })
            else:
                warnings.append({
                    "level": "warning",
                    "code": "OVERWRITE_EXISTING",
                    "model": "",
                    "field": "",
                    "message": f"Thư mục '{tech_name}' đã có trong addons/ và sẽ bị ghi đè/dọn file cũ khi tạo lại.",
                    "suggestion": "",
                })

    status, _, d_c = _resolve_containers(odoo_container, db_container, force_refresh=force_refresh)
    resolved_db = (db_name or "").strip()
    db_checked = False

    if status.get("docker_running") and d_c:
        if not resolved_db:
            dbs = list_odoo_databases(d_c)
            resolved_db = dbs[0] if dbs else ""
        if resolved_db:
            cache_key = (d_c, resolved_db)
            now = time.monotonic()
            cached = _PREFLIGHT_DB_CACHE.get(cache_key)
            if cached and (not force_refresh) and (now - cached["ts"]) < _CACHE_TTL_SEC:
                db_checked = True
                module_states: dict[str, str] = cached["module_states"]
                ir_model_owners: dict[str, str] = cached["ir_model_owners"]
                pg_tables: set[str] = cached["pg_tables"]
            else:
                meta_sql = (
                    "SELECT 'M' AS tag, name AS col1, state AS col2 FROM ir_module_module "
                    "UNION ALL "
                    "SELECT 'O' AS tag, m.model AS col1, d.module AS col2 FROM ir_model m "
                    "JOIN ir_model_data d ON d.res_id = m.id AND d.model = 'ir.model' "
                    "UNION ALL "
                    "SELECT 'T' AS tag, table_name AS col1, '' AS col2 FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_type = 'BASE TABLE';"
                )
                ok_meta, meta_out = _run_psql(d_c, resolved_db, meta_sql, timeout=8)
                if ok_meta:
                    db_checked = True
                    module_states = {}
                    ir_model_owners = {}
                    pg_tables = set()
                    for line in meta_out.splitlines():
                        parts = line.split("|", 2)
                        if len(parts) < 2:
                            continue
                        tag = parts[0].strip()
                        c1 = parts[1].strip()
                        c2 = parts[2].strip() if len(parts) > 2 else ""
                        if tag == "M" and c1:
                            module_states[c1] = c2
                        elif tag == "O" and c1:
                            ir_model_owners.setdefault(c1, c2)
                        elif tag == "T" and c1:
                            pg_tables.add(c1)
                    _PREFLIGHT_DB_CACHE[cache_key] = {
                        "ts": now,
                        "module_states": module_states,
                        "ir_model_owners": ir_model_owners,
                        "pg_tables": pg_tables,
                    }

            if db_checked:
                if tech_name and module_states.get(tech_name) == "installed":
                    warnings.append({
                        "level": "warning",
                        "code": "MODULE_ALREADY_INSTALLED",
                        "model": "",
                        "field": "",
                        "message": f"Module '{tech_name}' đang cài sẵn trong DB '{resolved_db}' — nên dùng chế độ Nâng cấp (-u).",
                        "suggestion": "upgrade",
                    })

                prefix_ok = bool(tech_name and VALID_TECH_NAME_RE.match(tech_name))
                for m in spec.get("models") or []:
                    m_name = (m.get("name") or "").strip()
                    m_mode = (m.get("model_mode") or "new").strip().lower()
                    if not m_name:
                        continue
                    suggestion = f"{tech_name}.{m_name}" if (prefix_ok and "." not in m_name) else ""

                    if m_mode == "new":
                        owner = ir_model_owners.get(m_name)
                        if owner and owner != tech_name:
                            errors.append({
                                "level": "error",
                                "code": "MODEL_CONFLICT",
                                "model": m_name,
                                "field": "",
                                "message": (
                                    f"Model '{m_name}' đang thuộc module '{owner}' trên DB '{resolved_db}'. "
                                    "Cài thêm sẽ xung đột tên model/bảng."
                                ),
                                "suggestion": suggestion,
                            })

                        pg_table = m_name.replace(".", "_")
                        if pg_table in pg_tables and VALID_PG_IDENT_RE.match(pg_table):
                            if m_name not in ir_model_owners:
                                c_ok, c_out = _run_psql(d_c, resolved_db, f'SELECT COUNT(*) FROM "{pg_table}";')
                                row_cnt = 0
                                if c_ok and c_out.strip().splitlines():
                                    try:
                                        row_cnt = int(c_out.strip().splitlines()[-1].strip())
                                    except ValueError:
                                        row_cnt = 0
                                warnings.append({
                                    "level": "warning",
                                    "code": "ORPHAN_PG_TABLE",
                                    "model": m_name,
                                    "field": "",
                                    "message": (
                                        f"Bảng PostgreSQL '{pg_table}' vẫn còn sót trên DB '{resolved_db}' ({row_cnt} dòng) "
                                        "dù không thuộc model nào đang đăng ký — dễ gây UniqueViolation."
                                    ),
                                    "suggestion": suggestion,
                                })

                            # Only flag DB unique conflicts for tables owned by another module or orphaned;
                            # a module's own noupdate demo records will not collide on upgrade (-u).
                            if owner != tech_name:
                                col_ok, col_out = _run_psql(
                                    d_c,
                                    resolved_db,
                                    f"SELECT column_name FROM information_schema.columns "
                                    f"WHERE table_schema = 'public' AND table_name = {_sql_lit(pg_table)};",
                                )
                                table_cols = {c.strip() for c in col_out.splitlines() if c.strip()} if col_ok and col_out else set()

                                for f in m.get("fields") or []:
                                    if not f.get("unique"):
                                        continue
                                    col = (f.get("name") or "").strip()
                                    if col not in table_cols or not VALID_PG_IDENT_RE.match(col):
                                        continue
                                    seen_vals: set[str] = set()
                                    for row in m.get("demo_rows") or []:
                                        raw_v = row.get(col)
                                        if raw_v is None or str(raw_v).strip() == "":
                                            continue
                                        v_str = str(raw_v).strip()
                                        if v_str in seen_vals:
                                            continue
                                        seen_vals.add(v_str)
                                        d_ok, d_out = _run_psql(
                                            d_c,
                                            resolved_db,
                                            f'SELECT 1 FROM "{pg_table}" WHERE "{col}"::text = {_sql_lit(v_str)} LIMIT 1;',
                                        )
                                        if d_ok and d_out.strip():
                                            errors.append({
                                                "level": "error",
                                                "code": "DB_UNIQUE_CONFLICT",
                                                "model": m_name,
                                                "field": col,
                                                "message": (
                                                    f"Xung đột UniqueViolation: bảng '{pg_table}' trong DB '{resolved_db}' "
                                                    f"đã có dòng '{col}={v_str}'. Hãy đổi tên model có tiền tố hoặc dọn bảng cũ trước khi cài."
                                                ),
                                                "suggestion": suggestion,
                                            })
                    elif m_mode == "inherit":
                        if m_name not in ir_model_owners:
                            warnings.append({
                                "level": "warning",
                                "code": "INHERIT_TARGET_MISSING",
                                "model": m_name,
                                "field": "",
                                "message": f"Chưa thấy model gốc '{m_name}' trong DB '{resolved_db}' (kiểm tra depends/cài đặt module gốc).",
                                "suggestion": "",
                            })

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "db_checked": db_checked,
        "db_name": resolved_db,
    }


def _try_odoo_shell_uninstall(odoo_container: str, db_name: str, mod_name: str) -> bool:
    if not _is_safe_identifier(odoo_container) or not _is_safe_identifier(db_name) or not _is_safe_identifier(mod_name):
        return False
    env = inspect_container_env(odoo_container)
    cmd = ["docker", "exec", "-i", odoo_container, "odoo", "shell"]
    conf_rc, _ = _run(["docker", "exec", odoo_container, "test", "-f", "/etc/odoo/odoo.conf"], timeout=4)
    if conf_rc == 0:
        cmd.extend(["-c", "/etc/odoo/odoo.conf"])
    if env.get("HOST"):
        cmd.append(f"--db_host={env['HOST']}")
    if env.get("PORT"):
        cmd.append(f"--db_port={env['PORT']}")
    if env.get("USER"):
        cmd.append(f"--db_user={env['USER']}")
    if env.get("PASSWORD"):
        cmd.append(f"--db_password={env['PASSWORD']}")
    cmd.extend(["-d", db_name, "--no-http"])
    py_code = (
        f"m = env['ir.module.module'].search([('name', '=', {mod_name!r}), ('state', 'in', ('installed', 'to upgrade', 'to remove'))])\n"
        "if m:\n"
        "    m.button_immediate_uninstall()\n"
        "env.cr.commit()\n"
    )
    try:
        kwargs = {
            "input": py_code,
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": 60,
        }
        if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        proc = subprocess.run(cmd, **kwargs)
        return proc.returncode == 0
    except Exception:
        return False


def _sql_force_cleanup_module(db_container: str, db_name: str, mod_name: str, owned_tables: list[str]) -> tuple[bool, str]:
    lit = _sql_lit(mod_name)
    stmts = [
        "BEGIN;",
        f"DELETE FROM ir_ui_menu WHERE id IN (SELECT res_id FROM ir_model_data WHERE module = {lit} AND model = 'ir.ui.menu');",
        f"DELETE FROM ir_ui_view WHERE id IN (SELECT res_id FROM ir_model_data WHERE module = {lit} AND model = 'ir.ui.view');",
        f"DELETE FROM ir_cron WHERE id IN (SELECT res_id FROM ir_model_data WHERE module = {lit} AND model = 'ir.cron') OR ir_actions_server_id IN (SELECT res_id FROM ir_model_data WHERE module = {lit} AND model = 'ir.actions.server');",
        f"DELETE FROM ir_act_server WHERE id IN (SELECT res_id FROM ir_model_data WHERE module = {lit} AND model = 'ir.actions.server');",
        f"DELETE FROM ir_act_client WHERE id IN (SELECT res_id FROM ir_model_data WHERE module = {lit} AND model = 'ir.actions.client');",
        f"DELETE FROM ir_act_window WHERE id IN (SELECT res_id FROM ir_model_data WHERE module = {lit} AND model = 'ir.actions.act_window');",
        f"DELETE FROM ir_act_report_xml WHERE id IN (SELECT res_id FROM ir_model_data WHERE module = {lit} AND model = 'ir.actions.report');",
        f"DELETE FROM ir_sequence WHERE id IN (SELECT res_id FROM ir_model_data WHERE module = {lit} AND model = 'ir.sequence');",
        f"DELETE FROM ir_rule WHERE id IN (SELECT res_id FROM ir_model_data WHERE module = {lit} AND model = 'ir.rule');",
        f"DELETE FROM res_groups WHERE id IN (SELECT res_id FROM ir_model_data WHERE module = {lit} AND model = 'res.groups');",
        f"DELETE FROM ir_module_category WHERE id IN (SELECT res_id FROM ir_model_data WHERE module = {lit} AND model = 'ir.module.category');",
        f"DELETE FROM ir_model_access WHERE id IN (SELECT res_id FROM ir_model_data WHERE module = {lit} AND model = 'ir.model.access');",
        f"DELETE FROM ir_model_constraint WHERE id IN (SELECT res_id FROM ir_model_data WHERE module = {lit} AND model = 'ir.model.constraint');",
        f"DELETE FROM ir_model_fields_selection WHERE id IN (SELECT res_id FROM ir_model_data WHERE module = {lit} AND model = 'ir.model.fields.selection');",
        f"DELETE FROM ir_model_fields WHERE id IN (SELECT res_id FROM ir_model_data WHERE module = {lit} AND model = 'ir.model.fields');",
        f"DELETE FROM ir_model WHERE id IN (SELECT res_id FROM ir_model_data WHERE module = {lit} AND model = 'ir.model');",
        f"DELETE FROM ir_model_data WHERE module = {lit};",
        f"UPDATE ir_module_module SET state = 'uninstalled' WHERE name = {lit};",
    ]
    for tbl in owned_tables:
        if VALID_PG_IDENT_RE.match(tbl):
            stmts.append(f'DROP TABLE IF EXISTS "{tbl}" CASCADE;')
    stmts.append("COMMIT;")
    return _run_psql(db_container, db_name, " ".join(stmts), timeout=25)


def clean_old_modules(
    addons_dir: str,
    module_names: list[str] | None = None,
    drop_orphan_tables: list[str] | None = None,
    clean_disk: bool = True,
    clean_db: bool = True,
    db_name: str = "",
    odoo_container: str = "",
    db_container: str = "",
) -> dict:
    state = list_odoo_custom_state(addons_dir, db_name=db_name, odoo_container=odoo_container, db_container=db_container)
    o_c = state["odoo_container"]
    d_c = state["db_container"]
    resolved_db = state["db_name"]
    core_mods = _get_core_odoo_modules(o_c) if o_c else set(BASELINE_CORE_MODULES)

    warnings: list[str] = []
    removed_disk: list[str] = []
    uninstalled_db: list[str] = []
    removed_db_records: list[str] = []
    dropped_tables: list[str] = []

    if module_names is None:
        raw_mods = sorted(
            {m["name"] for m in state["addons_modules"]}
            | {m["name"] for m in state["db_custom_modules"]}
        )
    else:
        raw_mods = sorted({str(m).strip() for m in module_names if str(m).strip()})

    target_mods: list[str] = []
    for mod in raw_mods:
        if not _is_safe_identifier(mod):
            warnings.append(f"Bỏ qua tên module không hợp lệ: '{mod}'.")
            continue
        if mod in core_mods:
            warnings.append(f"Từ chối xóa module hệ thống Odoo: '{mod}'.")
            continue
        target_mods.append(mod)

    if drop_orphan_tables is None and module_names is None:
        target_tables = [t["table"] for t in state["orphan_tables"]]
    else:
        target_tables = [str(t).strip() for t in (drop_orphan_tables or []) if str(t).strip()]

    db_reachable = bool(clean_db and state["docker_running"] and d_c and resolved_db)
    with _DEPLOY_LOCK:
        if db_reachable:
            for mod in target_mods:
                lit = _sql_lit(mod)
                owned_tables: list[str] = []
                ot_ok, ot_out = _run_psql(
                    d_c,
                    resolved_db,
                    "SELECT REPLACE(m.model, '.', '_') FROM ir_model m "
                    "JOIN ir_model_data d ON d.res_id = m.id AND d.model = 'ir.model' "
                    f"WHERE d.module = {lit};",
                )
                if ot_ok and ot_out:
                    owned_tables = [t.strip() for t in ot_out.splitlines() if t.strip() and VALID_PG_IDENT_RE.match(t.strip())]

                st_ok, st_out = _run_psql(
                    d_c,
                    resolved_db,
                    f"SELECT state FROM ir_module_module WHERE name = {lit} LIMIT 1;",
                )
                cur_state = st_out.strip() if st_ok else ""

                if cur_state in ("installed", "to upgrade", "to remove"):
                    shell_ok = _try_odoo_shell_uninstall(o_c, resolved_db, mod) if o_c else False
                    chk_ok, chk_out = _run_psql(
                        d_c,
                        resolved_db,
                        f"SELECT state FROM ir_module_module WHERE name = {lit} LIMIT 1;",
                    )
                    after_state = chk_out.strip() if chk_ok else ""
                    if (not shell_ok) or after_state in ("installed", "to upgrade", "to remove"):
                        fc_ok, fc_out = _sql_force_cleanup_module(d_c, resolved_db, mod, owned_tables)
                        if not fc_ok:
                            warnings.append(f"Lỗi dọn SQL module '{mod}': {fc_out}")
                            continue
                        warnings.append(f"Đã dọn SQL cưỡng bức module '{mod}' (không gỡ được bằng odoo shell).")
                    uninstalled_db.append(mod)

                for tbl in owned_tables:
                    if not VALID_PG_IDENT_RE.match(tbl):
                        continue
                    exists_ok, exists_out = _run_psql(
                        d_c,
                        resolved_db,
                        "SELECT 1 FROM ir_model WHERE REPLACE(model, '.', '_') = " + _sql_lit(tbl) + " LIMIT 1;",
                    )
                    if exists_ok and not exists_out.strip():
                        d_ok, _ = _run_psql(d_c, resolved_db, f'DROP TABLE IF EXISTS "{tbl}" CASCADE;')
                        if d_ok and tbl not in dropped_tables:
                            dropped_tables.append(tbl)

                if cur_state or owned_tables:
                    del_ok, del_out = _run_psql(
                        d_c,
                        resolved_db,
                        f"DELETE FROM ir_model_data WHERE module = {lit}; "
                        f"DELETE FROM ir_model_data WHERE module = 'base' AND model = 'ir.module.module' AND name = {_sql_lit('module_' + mod)}; "
                        f"DELETE FROM ir_module_module WHERE name = {lit} AND state = 'uninstalled';",
                    )
                    if del_ok:
                        removed_db_records.append(mod)
                    else:
                        warnings.append(f"Không thể xóa metadata DB của '{mod}': {del_out}")

            for tbl in target_tables:
                if _is_protected_table(tbl):
                    warnings.append(f"Từ chối xóa bảng được bảo vệ: '{tbl}'.")
                    continue
                chk_ok, chk_out = _run_psql(
                    d_c,
                    resolved_db,
                    "SELECT 1 FROM ir_model WHERE REPLACE(model, '.', '_') = " + _sql_lit(tbl)
                    + " UNION ALL SELECT 1 FROM ir_model_fields WHERE relation_table = " + _sql_lit(tbl) + " LIMIT 1;",
                )
                if chk_ok and chk_out.strip():
                    warnings.append(f"Bỏ qua bảng '{tbl}' vì vẫn đang được ir_model sử dụng.")
                    continue
                dr_ok, dr_out = _run_psql(d_c, resolved_db, f'DROP TABLE IF EXISTS "{tbl}" CASCADE;')
                if dr_ok:
                    if tbl not in dropped_tables:
                        dropped_tables.append(tbl)
                else:
                    warnings.append(f"Lỗi xóa bảng '{tbl}': {dr_out}")

            sw_ok, sw_out = _sweep_orphan_module_xmlids(d_c, resolved_db)
            if not sw_ok:
                warnings.append(f"Không thể dọn xmlid module mồ côi: {sw_out}")

        if clean_disk and addons_dir:
            abs_addons = os.path.abspath(addons_dir)
            for mod in target_mods:
                target = os.path.abspath(os.path.join(abs_addons, os.path.basename(mod)))
                if os.path.dirname(target) != abs_addons:
                    warnings.append(f"Bỏ qua đường dẫn không an toàn: '{mod}'.")
                    continue
                if os.path.isdir(target):
                    try:
                        shutil.rmtree(target)
                        removed_disk.append(mod)
                    except Exception as exc:
                        warnings.append(f"Không xóa được thư mục '{target}': {exc}")

        restarted = False
        if (uninstalled_db or removed_db_records or dropped_tables) and o_c and _is_safe_identifier(o_c):
            r_rc, r_out = _run(["docker", "restart", o_c], timeout=30)
            restarted = r_rc == 0
            if not restarted:
                warnings.append(f"Đã dọn DB nhưng lỗi restart '{o_c}': {r_out}")
        if uninstalled_db or removed_db_records or dropped_tables:
            _invalidate_docker_caches()

    summary_parts = []
    if removed_disk:
        summary_parts.append(f"xóa {len(removed_disk)} thư mục addons")
    if uninstalled_db:
        summary_parts.append(f"gỡ {len(uninstalled_db)} module đang cài")
    if removed_db_records:
        summary_parts.append(f"dọn {len(removed_db_records)} bản ghi DB")
    if dropped_tables:
        summary_parts.append(f"xóa {len(dropped_tables)} bảng sót")
    msg = (
        "Hoàn tất dọn dẹp: " + ", ".join(summary_parts) + (" (đã restart Odoo)." if restarted else ".")
        if summary_parts
        else "Không có module cũ hoặc bảng sót nào cần dọn."
    )
    return {
        "ok": True,
        "removed_disk": removed_disk,
        "uninstalled_db": uninstalled_db,
        "removed_db_records": removed_db_records,
        "dropped_tables": dropped_tables,
        "restarted": restarted,
        "warnings": warnings,
        "message": msg,
    }
