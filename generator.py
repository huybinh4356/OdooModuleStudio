import ast
import base64
import io
import json
import os
import re
import struct
import zipfile
import zlib
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape


VALID_TECH_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
VALID_MODEL_NAME_RE = re.compile(r"^[a-z][a-z0-9_.]*$")
VALID_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
VALID_XMLID_RE = re.compile(r"^[a-zA-Z0-9_]+(?:\.[a-zA-Z0-9_]+)?$")
SHORT_VER_RE = re.compile(r"^\d+\.\d+(?:\.\d+)?$")
ODOO_VER_RE = re.compile(r"^(\d+\.0)\.(\d+\.\d+(?:\.\d+)?)$")
RESERVED_FIELDS = {"id", "create_uid", "create_date", "write_uid", "write_date", "display_name"}
VALID_XPATH_POSITIONS = {"after", "before", "inside", "replace", "attributes"}
NON_TRACKABLE_TYPES = {"One2many", "Many2many", "Binary", "Html", "Text"}
VALID_SECURITY_MODES = {"basic", "roles", "roles_3tier", "custom"}
VALID_RECORD_RULE_MODES = {"", "none", "own_only", "read_all_write_own", "multi_company"}
VALID_GRAPH_TYPES = {"bar", "line", "pie"}
VALID_INTERVALS = {"", "day", "week", "month", "quarter", "year"}
VALID_CALENDAR_MODES = {"", "month", "week", "day"}
VALID_LIST_AGGREGATES = {"", "sum", "avg"}
VALID_LIST_OPTIONALS = {"", "show", "hide"}
VALID_CRON_INTERVAL_TYPES = {"minutes", "hours", "days", "weeks", "months"}
VALID_DASHBOARD_CHART_TYPES = {
    "bar", "horizontal_bar", "stacked_bar", "line", "area",
    "pie", "doughnut", "polarArea", "radar", "scatter", "mixed",
}
VALID_KPI_AGGREGATES = {"count", "sum", "avg"}
VALID_KPI_COLORS = {"primary", "teal", "success", "warning", "danger", "info"}
NUMERIC_FIELD_TYPES = {"Integer", "Float", "Monetary"}
DATE_FIELD_TYPES = {"Date", "Datetime"}
LIST_FORBIDDEN_WIDGETS = {"radio", "statusbar", "image"}
DEFAULT_INHERIT_VIEWS: dict[str, str] = {
    "res.partner": "base.view_partner_form",
    "sale.order": "sale.view_order_form",
    "product.template": "product.product_template_only_form_view",
    "product.product": "product.product_normal_form_view",
    "hr.employee": "hr.view_employee_form",
    "account.move": "account.view_move_form",
    "crm.lead": "crm.crm_lead_view_form",
    "purchase.order": "purchase.purchase_order_form",
    "project.project": "project.edit_project",
    "project.task": "project.view_task_form2",
    "stock.picking": "stock.view_picking_form",
}
WIDGET_ALLOWED_TYPES: dict[str, set[str]] = {
    "phone": {"Char"},
    "email": {"Char"},
    "url": {"Char"},
    "boolean_toggle": {"Boolean"},
    "radio": {"Selection", "Many2one"},
    "statusbar": {"Selection", "Many2one"},
    "badge": {"Selection", "Char", "Many2one"},
    "many2many_tags": {"Many2many"},
    "image": {"Binary"},
    "monetary": {"Monetary", "Float"},
    "progressbar": {"Integer", "Float"},
    "remaining_days": {"Date", "Datetime"},
    "priority": {"Selection"},
    "handle": {"Integer"},
}


def _generate_default_icon_png(size: int = 128) -> bytes:
    """Generate a clean 128x128 Odoo-style gradient PNG icon without external dependencies."""
    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", crc)

    raw_rows = bytearray()
    cx, cy = size / 2.0, size / 2.0
    radius = size * 0.45
    inner_r = size * 0.22
    for y in range(size):
        raw_rows.append(0)
        for x in range(size):
            dx, dy = abs(x - cx), abs(y - cy)
            corner_dist = max(dx - (radius - 18), 0) ** 2 + max(dy - (radius - 18), 0) ** 2
            if dx <= radius and dy <= radius and corner_dist <= 18 ** 2:
                t = (x + y) / (2.0 * size)
                r = int(113 * (1 - t) + 1 * t)
                g = int(75 * (1 - t) + 126 * t)
                b = int(103 * (1 - t) + 132 * t)
                dist = (dx * dx + dy * dy) ** 0.5
                if inner_r - 6 <= dist <= inner_r:
                    raw_rows.extend((255, 255, 255, 235))
                else:
                    raw_rows.extend((r, g, b, 255))
            else:
                raw_rows.extend((0, 0, 0, 0))

    ihdr = struct.pack("!IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), 9)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def _py_str(value: str) -> str:
    return repr(str(value or ""))


def _to_class_name(model_name: str) -> str:
    parts = re.split(r"[._]+", model_name.strip())
    return "".join(p.capitalize() for p in parts if p)


def _to_file_name(model_name: str) -> str:
    return model_name.strip().replace(".", "_")


def _parse_selection_options(raw_options: str) -> list[tuple[str, str]]:
    options = []
    for item in (raw_options or "").split(","):
        item = item.strip()
        if not item:
            continue
        if ":" in item:
            key, label = item.split(":", 1)
            options.append((key.strip(), label.strip()))
        else:
            options.append((item, item))
    return options


def _format_default(f_type: str, raw_default: str) -> str | None:
    val = (raw_default or "").strip()
    if val == "":
        return None
    if f_type == "Boolean":
        return "True" if val.lower() in ("1", "true", "yes", "có") else "False"
    if f_type == "Integer":
        return str(int(val))
    if f_type in ("Float", "Monetary"):
        return str(float(val))
    return _py_str(val)


def normalize_version(raw_version: str, odoo_target: str) -> tuple[str, str | None]:
    """Normalize and validate an Odoo module version string for the target Odoo version."""
    target = (odoo_target or "18.0").strip()
    if target not in ("16.0", "17.0", "18.0"):
        target = "18.0"
    ver = (raw_version or "").strip()
    if not ver:
        return f"{target}.0.1", None
    if SHORT_VER_RE.match(ver):
        return ver, None
    m = ODOO_VER_RE.match(ver)
    if m:
        return f"{target}.{m.group(2)}", None
    return (
        ver,
        f"Version '{ver}' không hợp lệ cho Odoo {target}. Định dạng chuẩn: x.y, x.y.z, {target}.x.y hoặc {target}.x.y.z.",
    )


def _xml_id_slug(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", str(text or "")).strip("_").lower()
    return slug or "val"


def _get_model_mode(model: dict) -> str:
    mode = (model.get("model_mode") or "new").strip().lower()
    return mode if mode in ("new", "inherit", "transient") else "new"


def _needs_auto_currency(model: dict) -> bool:
    if _get_model_mode(model) == "inherit":
        return False
    fields = model.get("fields") or []
    has_monetary = any((f.get("type") or "") == "Monetary" for f in fields)
    has_currency_field = any((f.get("name") or "").strip() == "currency_id" for f in fields)
    return has_monetary and not has_currency_field


def _needs_auto_company(model: dict) -> bool:
    if _get_model_mode(model) == "inherit":
        return False
    if (model.get("record_rule_mode") or "").strip().lower() != "multi_company":
        return False
    fields = model.get("fields") or []
    return not any((f.get("name") or "").strip() == "company_id" for f in fields)


def _get_effective_roles(spec: dict) -> list[dict]:
    mode = (spec.get("security_mode") or "basic").strip().lower()
    if mode == "roles":
        return [
            {"key": "user", "name": "Nhân viên", "implied_keys": [], "assign_admin": False, "default_acl": (1, 1, 1, 0)},
            {"key": "manager", "name": "Quản lý", "implied_keys": ["user"], "assign_admin": True, "default_acl": (1, 1, 1, 1)},
        ]
    if mode == "roles_3tier":
        return [
            {"key": "viewer", "name": "Người xem", "implied_keys": [], "assign_admin": False, "default_acl": (1, 0, 0, 0)},
            {"key": "user", "name": "Nhân viên", "implied_keys": ["viewer"], "assign_admin": False, "default_acl": (1, 1, 1, 0)},
            {"key": "manager", "name": "Quản lý", "implied_keys": ["user"], "assign_admin": True, "default_acl": (1, 1, 1, 1)},
        ]
    if mode == "custom":
        out = []
        for r in spec.get("security_roles") or []:
            key = (r.get("key") or "").strip()
            name = (r.get("name") or key).strip()
            raw_imp = r.get("implied_keys")
            if isinstance(raw_imp, str):
                imp = [x.strip() for x in raw_imp.split(",") if x.strip()]
            else:
                imp = [str(x).strip() for x in (raw_imp or []) if str(x).strip()]
            assign_admin = bool(r.get("assign_admin"))
            raw_acl = r.get("default_acl")
            if isinstance(raw_acl, (list, tuple)) and len(raw_acl) == 4:
                def_acl = tuple(1 if bool(v) else 0 for v in raw_acl)
            else:
                def_acl = (1, 1, 1, 1) if assign_admin else (1, 1, 1, 0)
            if key:
                out.append({
                    "key": key,
                    "name": name,
                    "implied_keys": imp,
                    "assign_admin": assign_admin,
                    "default_acl": def_acl,
                })
        return out
    return []


def _resolve_groups_attr(spec: dict, raw_groups: str) -> str:
    tech_name = (spec.get("technical_name") or "").strip()
    role_keys = {r["key"] for r in _get_effective_roles(spec)}
    resolved = []
    for tok in (raw_groups or "").split(","):
        t = tok.strip()
        if not t:
            continue
        if "." in t:
            resolved.append(t)
        elif t in role_keys and tech_name:
            resolved.append(f"{tech_name}.group_{tech_name}_{t}")
    return ",".join(resolved)


def _has_security_xml(spec: dict, has_own_models: bool) -> bool:
    if not has_own_models:
        return False
    mode = (spec.get("security_mode") or "basic").strip().lower()
    if mode != "basic":
        return True
    if any(
        _get_model_mode(m) == "new" and (m.get("record_rule_mode") or "none").strip().lower() not in ("", "none")
        for m in (spec.get("models") or [])
    ):
        return True
    return bool(spec.get("record_rules"))


def _has_dashboard(spec: dict, has_own_models: bool) -> bool:
    if not has_own_models:
        return False
    return bool((spec.get("dashboard") or {}).get("enabled"))


def _validate_group_refs(spec: dict, raw_groups: str, context_label: str, role_keys: set[str], errors: list[str]) -> None:
    for tok in (raw_groups or "").split(","):
        t = tok.strip()
        if not t:
            continue
        if "." in t:
            if not re.match(r"^[a-z][a-z0-9_]*\.[a-zA-Z0-9_]+$", t):
                errors.append(f"{context_label}: group XML ID '{t}' không hợp lệ (vd: base.group_system).")
        elif t not in role_keys:
            errors.append(
                f"{context_label}: vai trò '{t}' không tồn tại trong chế độ phân quyền hiện tại."
            )


def validate_spec(spec: dict) -> list[str]:
    errors = []
    tech_name = (spec.get("technical_name") or "").strip()
    if not tech_name or not VALID_TECH_NAME_RE.match(tech_name):
        errors.append(
            "Tên kỹ thuật module chỉ được chứa chữ thường, số, dấu gạch dưới và bắt đầu bằng chữ cái (ví dụ: kiemtra2)."
        )

    odoo_target = (spec.get("odoo_target") or "18.0").strip()
    if odoo_target != "18.0":
        errors.append(
            f"Odoo {odoo_target} hiện đang tạm khóa vì chưa được kiểm thử thực tế trên container odoo:{odoo_target}. "
            "Vui lòng chọn phiên bản Odoo 18.0."
        )
    _, ver_err = normalize_version(spec.get("version") or "", odoo_target)
    if ver_err:
        errors.append(ver_err)

    for dep in [d.strip() for d in (spec.get("depends") or "base").split(",") if d.strip()]:
        if not VALID_TECH_NAME_RE.match(dep):
            errors.append(
                f"Depends '{dep}' không hợp lệ (chỉ dùng chữ thường, số, '_', cách nhau bằng dấu phẩy)."
            )

    sec_mode = (spec.get("security_mode") or "basic").strip().lower()
    if sec_mode not in VALID_SECURITY_MODES:
        errors.append(
            f"security_mode '{sec_mode}' không hợp lệ (chọn: {', '.join(sorted(VALID_SECURITY_MODES))})."
        )
    effective_roles = _get_effective_roles(spec)
    role_keys = {r["key"] for r in effective_roles}
    if sec_mode == "custom":
        raw_roles = spec.get("security_roles") or []
        if not raw_roles:
            errors.append("Chế độ phân quyền 'custom' cần ít nhất 1 vai trò trong security_roles.")
        seen_rkeys: set[str] = set()
        role_imp_map: dict[str, list[str]] = {}
        for r_idx, r in enumerate(raw_roles, start=1):
            rk = (r.get("key") or "").strip()
            rn = (r.get("name") or "").strip()
            if not rk or not VALID_TECH_NAME_RE.match(rk):
                errors.append(f"Vai trò #{r_idx}: mã '{rk}' không hợp lệ (chỉ dùng chữ thường, số, '_').")
            elif rk in seen_rkeys:
                errors.append(f"Vai trò '{rk}' bị trùng lặp.")
            seen_rkeys.add(rk)
            if not rn:
                errors.append(f"Vai trò '{rk or f'#{r_idx}'}': cần nhập tên hiển thị.")
            raw_imp = r.get("implied_keys")
            imp = [x.strip() for x in raw_imp.split(",") if x.strip()] if isinstance(raw_imp, str) else [str(x).strip() for x in (raw_imp or []) if str(x).strip()]
            role_imp_map[rk] = imp
        for rk, imp_list in role_imp_map.items():
            for ik in imp_list:
                if ik not in seen_rkeys:
                    errors.append(f"Vai trò '{rk}': kế thừa implied_keys '{ik}' không tồn tại.")
        # Cycle detection in role inheritance
        state_map: dict[str, int] = {}

        def _has_cycle(node: str) -> bool:
            st = state_map.get(node, 0)
            if st == 1:
                return True
            if st == 2:
                return False
            state_map[node] = 1
            for nxt in role_imp_map.get(node, []):
                if nxt in role_imp_map and _has_cycle(nxt):
                    return True
            state_map[node] = 2
            return False

        for rk in role_imp_map:
            if _has_cycle(rk):
                errors.append(f"Vai trò '{rk}': phát hiện vòng lặp kế thừa (implied_keys).")
                break

    if (spec.get("root_menu_groups") or "").strip():
        _validate_group_refs(spec, spec["root_menu_groups"], "Menu gốc", role_keys, errors)

    models = spec.get("models") or []
    if not models:
        errors.append("Cần ít nhất 1 model trong module.")

    models_by_name = {(m.get("name") or "").strip(): m for m in models if (m.get("name") or "").strip()}
    seen_models = set()
    for idx, m in enumerate(models, start=1):
        m_name = (m.get("name") or "").strip()
        m_mode = _get_model_mode(m)
        if not m_name or not VALID_MODEL_NAME_RE.match(m_name):
            errors.append(f"Model #{idx}: _name/_inherit '{m_name}' không hợp lệ (chỉ dùng chữ thường, số, '_', '.').")
        elif (m_name, m_mode) in seen_models:
            errors.append(f"Model '{m_name}' bị trùng lặp.")
        seen_models.add((m_name, m_mode))

        if (m.get("record_rule_mode") or "").strip().lower() not in VALID_RECORD_RULE_MODES:
            errors.append(
                f"Model '{m_name}': record_rule_mode '{m.get('record_rule_mode')}' không hợp lệ."
            )
        if (m.get("menu_groups") or "").strip():
            _validate_group_refs(spec, m["menu_groups"], f"Model '{m_name}' (menu_groups)", role_keys, errors)

        fields = m.get("fields") or []
        if not fields:
            errors.append(f"Model '{m_name}': cần ít nhất 1 field.")
        seen_fields = set()
        fields_map: dict[str, dict] = {}
        for f_idx, f in enumerate(fields, start=1):
            f_name = (f.get("name") or "").strip()
            if not f_name or not VALID_TECH_NAME_RE.match(f_name):
                errors.append(
                    f"Model '{m_name}', field #{f_idx}: tên '{f_name}' không hợp lệ (chỉ dùng chữ thường, số, '_')."
                )
            elif f_name in RESERVED_FIELDS:
                errors.append(
                    f"Model '{m_name}': '{f_name}' là field hệ thống của Odoo, không được tự khai báo lại."
                )
            elif f_name in seen_fields:
                errors.append(f"Model '{m_name}': field '{f_name}' bị trùng lặp.")
            seen_fields.add(f_name)
            if f_name:
                fields_map[f_name] = f

            f_type = f.get("type") or "Char"
            list_agg = (f.get("list_aggregate") or "").strip().lower()
            if list_agg not in VALID_LIST_AGGREGATES:
                errors.append(
                    f"Model '{m_name}', field '{f_name}': list_aggregate '{list_agg}' không hợp lệ (chọn: sum, avg)."
                )
            elif list_agg and f_type not in NUMERIC_FIELD_TYPES:
                errors.append(
                    f"Model '{m_name}', field '{f_name}': list_aggregate '{list_agg}' chỉ dùng cho kiểu Integer/Float/Monetary (hiện là {f_type})."
                )
            list_opt = (f.get("list_optional") or "").strip().lower()
            if list_opt not in VALID_LIST_OPTIONALS:
                errors.append(
                    f"Model '{m_name}', field '{f_name}': list_optional '{list_opt}' không hợp lệ (chọn: show, hide)."
                )
            if (f.get("groups") or "").strip():
                _validate_group_refs(spec, f["groups"], f"Model '{m_name}', field '{f_name}'", role_keys, errors)
            custom_w = (f.get("widget") or "").strip()
            if custom_w in WIDGET_ALLOWED_TYPES and f_type not in WIDGET_ALLOWED_TYPES[custom_w]:
                allowed_txt = ", ".join(sorted(WIDGET_ALLOWED_TYPES[custom_w]))
                errors.append(
                    f"Model '{m_name}', field '{f_name}': widget '{custom_w}' chỉ dùng cho kiểu {allowed_txt} "
                    f"(hiện là {f_type} — sẽ gây lỗi OwlError trên Odoo)."
                )
            opts = (f.get("options") or "").strip()
            sel_opts = _parse_selection_options(opts) if f_type == "Selection" else []
            if f_type == "Selection":
                if not sel_opts:
                    errors.append(f"Model '{m_name}', field '{f_name}': kiểu Selection cần ít nhất 1 giá trị.")
                else:
                    seen_sel_keys: set[str] = set()
                    for sk, _ in sel_opts:
                        if "'" in sk or '"' in sk:
                            errors.append(
                                f"Model '{m_name}', field '{f_name}': khóa Selection '{sk}' không được chứa dấu nháy."
                            )
                        elif sk in seen_sel_keys:
                            errors.append(
                                f"Model '{m_name}', field '{f_name}': khóa Selection '{sk}' bị trùng lặp."
                            )
                        seen_sel_keys.add(sk)
            if f_type in ("Many2one", "Many2many"):
                if not opts:
                    errors.append(f"Model '{m_name}', field '{f_name}': kiểu {f_type} cần nhập tên model liên kết.")
                elif not VALID_MODEL_NAME_RE.match(opts):
                    errors.append(
                        f"Model '{m_name}', field '{f_name}': tên model liên kết '{opts}' không hợp lệ (chỉ dùng chữ thường, số, '_', '.')."
                    )
            if f_type == "One2many":
                if "," not in opts:
                    errors.append(
                        f"Model '{m_name}', field '{f_name}': kiểu One2many cần nhập 'comodel, inverse_field' (vd: nhanvien, phong_id)."
                    )
                else:
                    comodel, inv_field = [p.strip() for p in opts.split(",", 1)]
                    if not comodel or not VALID_MODEL_NAME_RE.match(comodel):
                        errors.append(
                            f"Model '{m_name}', field '{f_name}': comodel '{comodel}' trong One2many không hợp lệ."
                        )
                    elif not inv_field or not VALID_TECH_NAME_RE.match(inv_field):
                        errors.append(
                            f"Model '{m_name}', field '{f_name}': inverse_field '{inv_field}' trong One2many không hợp lệ."
                        )
                    elif comodel in models_by_name:
                        target_fields = {
                            (tf.get("name") or "").strip(): tf
                            for tf in (models_by_name[comodel].get("fields") or [])
                            if (tf.get("name") or "").strip()
                        }
                        inv_meta = target_fields.get(inv_field)
                        if not inv_meta or (inv_meta.get("type") or "") != "Many2one" or (inv_meta.get("options") or "").strip() != m_name:
                            errors.append(
                                f"Model '{m_name}', field '{f_name}': One2many yêu cầu model '{comodel}' phải có field '{inv_field}' kiểu Many2one trỏ ngược về '{m_name}'."
                            )
            if (f.get("default") or "").strip():
                try:
                    _format_default(f_type, f.get("default", ""))
                except ValueError:
                    errors.append(f"Model '{m_name}', field '{f_name}': giá trị mặc định không khớp kiểu {f_type}.")
                if f_type == "Selection" and sel_opts:
                    valid_keys = {k for k, _ in sel_opts}
                    if f.get("default", "").strip() not in valid_keys:
                        errors.append(
                            f"Model '{m_name}', field '{f_name}': giá trị mặc định '{f.get('default').strip()}' không nằm trong Selection ({', '.join(valid_keys)})."
                        )

        # Inherit view settings
        if m_mode == "inherit":
            inh_ref = (m.get("inherit_view_ref") or "").strip()
            if not inh_ref and m_name not in DEFAULT_INHERIT_VIEWS:
                errors.append(
                    f"Model '{m_name}': chế độ kế thừa (_inherit) cần nhập inherit_view_ref (vd: base.view_partner_form) vì Odoo không cho dùng <xpath> thiếu inherit_id."
                )
            elif inh_ref and "." not in inh_ref:
                errors.append(
                    f"Model '{m_name}': inherit_view_ref '{inh_ref}' phải có dạng 'module.xml_id' (vd: base.view_partner_form)."
                )
            xpath_pos = (m.get("inherit_xpath_pos") or "inside").strip().lower()
            if xpath_pos not in VALID_XPATH_POSITIONS:
                errors.append(
                    f"Model '{m_name}': vị trí XPath '{xpath_pos}' không hợp lệ (chọn: {', '.join(sorted(VALID_XPATH_POSITIONS))})."
                )

        # Validate computed fields
        for f in fields:
            f_name = (f.get("name") or "").strip()
            compute_expr = (f.get("compute_expr") or "").strip()
            if not compute_expr:
                continue
            deps_raw = (f.get("compute_depends") or "").strip()
            if deps_raw:
                for dep in [d.strip() for d in deps_raw.split(",") if d.strip()]:
                    top = dep.split(".", 1)[0]
                    if m_mode != "inherit" and top not in seen_fields:
                        errors.append(
                            f"Model '{m_name}', field '{f_name}': compute_depends '{dep}' không tồn tại trong danh sách fields."
                        )
            try:
                ast.parse(f"_v = ({compute_expr})")
            except SyntaxError as exc:
                errors.append(
                    f"Model '{m_name}', field '{f_name}': biểu thức compute_expr không hợp lệ ({exc.msg})."
                )

        # Validate constraints (@api.constrains)
        for c_idx, c in enumerate(m.get("constraints") or [], start=1):
            c_field = (c.get("field") or "").strip()
            c_cond = (c.get("condition") or "").strip()
            if not c_field or not VALID_TECH_NAME_RE.match(c_field):
                errors.append(f"Model '{m_name}', ràng buộc #{c_idx}: tên field '{c_field}' không hợp lệ.")
            elif m_mode != "inherit" and c_field not in seen_fields:
                errors.append(
                    f"Model '{m_name}', ràng buộc #{c_idx}: field '{c_field}' không tồn tại trong danh sách fields."
                )
            if not c_cond:
                errors.append(f"Model '{m_name}', ràng buộc #{c_idx}: cần nhập điều kiện lỗi (vd: rec.gia <= 0).")
            else:
                try:
                    ast.parse(f"bool({c_cond})")
                except SyntaxError as exc:
                    errors.append(
                        f"Model '{m_name}', ràng buộc #{c_idx}: điều kiện '{c_cond}' không hợp lệ ({exc.msg})."
                    )

        # Validate workflow buttons
        state_field = fields_map.get("state")
        state_keys = (
            {k for k, _ in _parse_selection_options(state_field.get("options", ""))}
            if state_field and state_field.get("type") == "Selection"
            else set()
        )
        seen_buttons: set[str] = set()
        for b_idx, b in enumerate(m.get("buttons") or [], start=1):
            b_name = (b.get("name") or "").strip()
            if not b_name or not VALID_TECH_NAME_RE.match(b_name):
                errors.append(f"Model '{m_name}', nút #{b_idx}: tên action '{b_name}' không hợp lệ.")
            elif b_name in seen_buttons:
                errors.append(f"Model '{m_name}': tên nút action '{b_name}' bị trùng lặp.")
            seen_buttons.add(b_name)
            if (b.get("groups") or "").strip():
                _validate_group_refs(spec, b["groups"], f"Model '{m_name}', nút '{b_name}'", role_keys, errors)
            target_state = (b.get("target_state") or "").strip()
            vis_states = [s.strip() for s in (b.get("visible_states") or "").split(",") if s.strip()]
            if (target_state or vis_states) and not state_keys:
                errors.append(
                    f"Model '{m_name}', nút '{b_name}': cần có field 'state' kiểu Selection trước khi dùng target_state hoặc visible_states."
                )
            elif state_keys:
                if target_state and target_state not in state_keys:
                    errors.append(
                        f"Model '{m_name}', nút '{b_name}': target_state '{target_state}' không có trong Selection 'state' ({', '.join(sorted(state_keys))})."
                    )
                for vs in vis_states:
                    if vs not in state_keys:
                        errors.append(
                            f"Model '{m_name}', nút '{b_name}': visible_state '{vs}' không có trong Selection 'state' ({', '.join(sorted(state_keys))})."
                        )

        if m_mode != "inherit":
            rec_name = (m.get("rec_name") or "").strip()
            if rec_name and rec_name not in seen_fields:
                errors.append(
                    f"Model '{m_name}': _rec_name '{rec_name}' phải là tên của một field trong model (vd: name)."
                )
            elif rec_name in fields_map and fields_map[rec_name].get("type") in ("One2many", "Many2many", "Binary", "Html"):
                errors.append(
                    f"Model '{m_name}': _rec_name '{rec_name}' không được dùng kiểu {fields_map[rec_name].get('type')}."
                )

            order_raw = (m.get("order") or "").strip()
            if order_raw:
                order_parts = order_raw.split()
                order_field = order_parts[0]
                if order_field != "id" and order_field not in seen_fields:
                    errors.append(
                        f"Model '{m_name}': trường sắp xếp '{order_field}' không tồn tại trong danh sách fields."
                    )
                if len(order_parts) > 2 or (len(order_parts) == 2 and order_parts[1].lower() not in ("asc", "desc")):
                    errors.append(
                        f"Model '{m_name}': cú pháp sắp xếp '{order_raw}' không hợp lệ (vd: name asc hoặc id desc)."
                    )

        # Validate calendar_date_field & sequence_field on new models
        if m_mode == "new":
            cal_field = (m.get("calendar_date_field") or "").strip()
            if cal_field:
                if cal_field not in seen_fields:
                    errors.append(
                        f"Model '{m_name}': calendar_date_field '{cal_field}' không tồn tại trong danh sách fields."
                    )
                elif fields_map[cal_field].get("type") not in ("Date", "Datetime"):
                    errors.append(
                        f"Model '{m_name}': calendar_date_field '{cal_field}' phải là kiểu Date hoặc Datetime."
                    )

            seq_prefix = (m.get("sequence_prefix") or "").strip()
            if seq_prefix:
                seq_field = (m.get("sequence_field") or "name").strip()
                if seq_field not in seen_fields:
                    errors.append(
                        f"Model '{m_name}': sequence_field '{seq_field}' không tồn tại trong danh sách fields."
                    )
                elif fields_map[seq_field].get("type") != "Char":
                    errors.append(
                        f"Model '{m_name}': sequence_field '{seq_field}' bắt buộc phải có kiểu Char (hiện là {fields_map[seq_field].get('type')})."
                    )

            # Tier 1: Activity, Calendar, Kanban, Graph, Pivot
            if m.get("enable_activity") and not m.get("enable_chatter"):
                errors.append(
                    f"Model '{m_name}': enable_activity yêu cầu bật enable_chatter (mail.activity.mixin)."
                )

            cal_stop = (m.get("calendar_date_stop") or "").strip()
            if cal_stop:
                if not cal_field:
                    errors.append(
                        f"Model '{m_name}': cần chọn calendar_date_field (ngày bắt đầu) trước khi đặt calendar_date_stop."
                    )
                elif cal_stop not in seen_fields:
                    errors.append(
                        f"Model '{m_name}': calendar_date_stop '{cal_stop}' không tồn tại trong danh sách fields."
                    )
                elif fields_map[cal_stop].get("type") not in DATE_FIELD_TYPES:
                    errors.append(
                        f"Model '{m_name}': calendar_date_stop '{cal_stop}' phải là kiểu Date hoặc Datetime."
                    )
            cal_color = (m.get("calendar_color_field") or "").strip()
            if cal_color and cal_color not in seen_fields:
                errors.append(
                    f"Model '{m_name}': calendar_color_field '{cal_color}' không tồn tại trong danh sách fields."
                )
            cal_mode = (m.get("calendar_mode") or "").strip().lower()
            if cal_mode not in VALID_CALENDAR_MODES:
                errors.append(
                    f"Model '{m_name}': calendar_mode '{cal_mode}' không hợp lệ (chọn: month, week, day)."
                )

            kb_grp = (m.get("kanban_group_by") or "").strip()
            if kb_grp:
                if kb_grp not in seen_fields:
                    errors.append(
                        f"Model '{m_name}': kanban_group_by '{kb_grp}' không tồn tại trong danh sách fields."
                    )
                elif fields_map[kb_grp].get("type") not in {"Selection", "Many2one", "Boolean", "Char"}:
                    errors.append(
                        f"Model '{m_name}': kanban_group_by '{kb_grp}' phải thuộc kiểu Selection, Many2one, Boolean hoặc Char."
                    )

            def _validate_graph_cfg(g_cfg: dict, g_label: str) -> None:
                gt = (g_cfg.get("type") or "bar").strip().lower()
                if gt not in VALID_GRAPH_TYPES:
                    errors.append(f"Model '{m_name}', {g_label}: graph type '{gt}' không hợp lệ (chọn: bar, line, pie).")
                gi = (g_cfg.get("interval") or "").strip().lower()
                if gi not in VALID_INTERVALS:
                    errors.append(f"Model '{m_name}', {g_label}: interval '{gi}' không hợp lệ (day/week/month/quarter/year).")
                for key_name in ("row_field", "col_field"):
                    gf = (g_cfg.get(key_name) or "").strip()
                    if gf and gf not in seen_fields:
                        errors.append(f"Model '{m_name}', {g_label}: {key_name} '{gf}' không tồn tại trong danh sách fields.")
                gm = (g_cfg.get("measure_field") or "").strip()
                if gm:
                    if gm not in seen_fields:
                        errors.append(f"Model '{m_name}', {g_label}: measure_field '{gm}' không tồn tại trong danh sách fields.")
                    elif fields_map[gm].get("type") not in NUMERIC_FIELD_TYPES:
                        errors.append(f"Model '{m_name}', {g_label}: measure_field '{gm}' phải có kiểu Integer/Float/Monetary.")

            _validate_graph_cfg(
                {
                    "type": m.get("graph_type") or "bar",
                    "interval": m.get("graph_interval") or "",
                    "row_field": m.get("graph_row_field") or "",
                    "col_field": m.get("graph_col_field") or "",
                    "measure_field": m.get("graph_measure_field") or "",
                },
                "Graph chính",
            )
            for eg_idx, eg in enumerate(m.get("extra_graphs") or [], start=1):
                _validate_graph_cfg(eg, f"Graph phụ #{eg_idx}")

            piv_iv = (m.get("pivot_interval") or "").strip().lower()
            if piv_iv not in VALID_INTERVALS:
                errors.append(f"Model '{m_name}': pivot_interval '{piv_iv}' không hợp lệ (day/week/month/quarter/year).")
            for pk in ("pivot_row_field", "pivot_col_field"):
                pf = (m.get(pk) or "").strip()
                if pf and pf not in seen_fields:
                    errors.append(f"Model '{m_name}': {pk} '{pf}' không tồn tại trong danh sách fields.")
            piv_measures_raw = (m.get("pivot_measure_fields") or "").strip()
            if piv_measures_raw:
                for pm in [x.strip() for x in piv_measures_raw.split(",") if x.strip()]:
                    if pm not in seen_fields:
                        errors.append(f"Model '{m_name}': pivot measure '{pm}' không tồn tại trong danh sách fields.")
                    elif fields_map[pm].get("type") not in NUMERIC_FIELD_TYPES:
                        errors.append(f"Model '{m_name}': pivot measure '{pm}' phải có kiểu Integer/Float/Monetary.")

            # Tier 2: ir.cron
            seen_crons: set[str] = set()
            for cr_idx, cr in enumerate(m.get("crons") or [], start=1):
                cr_name = (cr.get("name") or "").strip()
                if not cr_name or not VALID_TECH_NAME_RE.match(cr_name):
                    errors.append(f"Model '{m_name}', cron #{cr_idx}: tên '{cr_name}' không hợp lệ (chỉ dùng chữ thường, số, '_').")
                elif cr_name in seen_crons:
                    errors.append(f"Model '{m_name}': tên cron '{cr_name}' bị trùng lặp.")
                seen_crons.add(cr_name)
                try:
                    iv_num = int(cr.get("interval_number") or 1)
                except (TypeError, ValueError):
                    iv_num = 0
                if iv_num < 1:
                    errors.append(f"Model '{m_name}', cron '{cr_name or cr_idx}': interval_number phải là số nguyên >= 1.")
                iv_type = (cr.get("interval_type") or "days").strip().lower()
                if iv_type not in VALID_CRON_INTERVAL_TYPES:
                    errors.append(f"Model '{m_name}', cron '{cr_name or cr_idx}': interval_type '{iv_type}' không hợp lệ.")
                act_type = (cr.get("action_type") or "mark_overdue").strip().lower()
                if act_type not in ("mark_overdue", "custom"):
                    errors.append(f"Model '{m_name}', cron '{cr_name or cr_idx}': action_type '{act_type}' không hợp lệ.")
                elif act_type == "mark_overdue":
                    df_name = (cr.get("deadline_field") or "").strip()
                    if not df_name or df_name not in seen_fields:
                        errors.append(f"Model '{m_name}', cron '{cr_name or cr_idx}': deadline_field '{df_name}' không tồn tại.")
                    elif fields_map[df_name].get("type") not in DATE_FIELD_TYPES:
                        errors.append(f"Model '{m_name}', cron '{cr_name or cr_idx}': deadline_field '{df_name}' phải là Date/Datetime.")
                    t_state = (cr.get("target_state") or "").strip()
                    if not state_keys:
                        errors.append(f"Model '{m_name}', cron '{cr_name or cr_idx}': cần có field 'state' kiểu Selection.")
                    elif not t_state or t_state not in state_keys:
                        errors.append(
                            f"Model '{m_name}', cron '{cr_name or cr_idx}': target_state '{t_state}' không có trong Selection 'state' ({', '.join(sorted(state_keys))})."
                        )
                else:
                    cr_code = (cr.get("code") or "").strip()
                    if not cr_code:
                        errors.append(f"Model '{m_name}', cron '{cr_name or cr_idx}': cần nhập Python code cho action_type='custom'.")
                    else:
                        indented = "\n".join("    " + ln for ln in cr_code.splitlines())
                        try:
                            ast.parse(f"def _chk(self):\n{indented}\n")
                        except SyntaxError as exc:
                            errors.append(
                                f"Model '{m_name}', cron '{cr_name or cr_idx}': lỗi cú pháp Python ({exc.msg})."
                            )

            # Tier 2: Smart Buttons (oe_button_box)
            seen_sbs: set[str] = set()
            for sb_idx, sb in enumerate(m.get("smart_buttons") or [], start=1):
                sb_name = (sb.get("name") or "").strip()
                if not sb_name or not VALID_TECH_NAME_RE.match(sb_name):
                    errors.append(f"Model '{m_name}', smart button #{sb_idx}: tên '{sb_name}' không hợp lệ.")
                elif sb_name in seen_sbs:
                    errors.append(f"Model '{m_name}': smart button '{sb_name}' bị trùng lặp.")
                elif f"{sb_name}_count" in seen_fields:
                    errors.append(f"Model '{m_name}': smart button '{sb_name}' tạo field '{sb_name}_count' bị trùng với field có sẵn.")
                seen_sbs.add(sb_name)
                sb_co = (sb.get("comodel") or "").strip()
                sb_inv = (sb.get("inverse_field") or "").strip()
                if not sb_co or not VALID_MODEL_NAME_RE.match(sb_co):
                    errors.append(f"Model '{m_name}', smart button '{sb_name or sb_idx}': comodel '{sb_co}' không hợp lệ.")
                if not sb_inv or not VALID_TECH_NAME_RE.match(sb_inv):
                    errors.append(f"Model '{m_name}', smart button '{sb_name or sb_idx}': inverse_field '{sb_inv}' không hợp lệ.")

        if m_mode == "transient":
            wtm = (m.get("wizard_target_model") or "").strip()
            wdf = (m.get("wizard_date_field") or "").strip()
            if wtm and not VALID_MODEL_NAME_RE.match(wtm):
                errors.append(f"Model '{m_name}': wizard_target_model '{wtm}' không hợp lệ.")
            if wdf and not VALID_TECH_NAME_RE.match(wdf):
                errors.append(f"Model '{m_name}': wizard_date_field '{wdf}' không hợp lệ.")

        for f in fields:
            dep = (f.get("depends_on") or "").strip()
            if dep and dep not in seen_fields:
                errors.append(f"Model '{m_name}', field '{f.get('name')}': trường phụ thuộc '{dep}' không tồn tại.")

        # Validate demo_rows (types, selection keys, dates, duplicate unique values, missing required values)
        seen_unique_vals: dict[str, dict[str, int]] = {}
        seq_prefix = (m.get("sequence_prefix") or "").strip() if m_mode == "new" else ""
        seq_field = (m.get("sequence_field") or "name").strip()
        for r_idx, row in enumerate(m.get("demo_rows") or [], start=1):
            has_any_val = any(
                v is not None and str(v).strip() != ""
                for fn, v in row.items()
                if fn in fields_map
            )
            if has_any_val and m_mode == "new":
                for f_req in fields:
                    rfn = (f_req.get("name") or "").strip()
                    rft = f_req.get("type") or "Char"
                    if not f_req.get("required") or rft in ("Boolean", "One2many", "Many2many"):
                        continue
                    if (f_req.get("compute_expr") or "").strip() or (f_req.get("default") or "").strip():
                        continue
                    if seq_prefix and rfn == seq_field:
                        continue
                    rv = row.get(rfn)
                    if rv is None or str(rv).strip() == "":
                        errors.append(
                            f"Model '{m_name}', demo dòng #{r_idx}: thiếu giá trị cho field bắt buộc '{rfn}'."
                        )

            for fn, val in row.items():
                if val is None or str(val).strip() == "" or fn not in fields_map:
                    continue
                f_meta = fields_map[fn]
                ft = f_meta.get("type")
                v_str = str(val).strip()
                if f_meta.get("unique"):
                    bucket = seen_unique_vals.setdefault(fn, {})
                    if v_str in bucket:
                        first_idx = bucket[v_str]
                        errors.append(
                            f"Model '{m_name}', demo dòng #{r_idx}: giá trị '{v_str}' của field duy nhất '{fn}' bị trùng với dòng #{first_idx} (sẽ gây lỗi UniqueViolation khi cài)."
                        )
                    else:
                        bucket[v_str] = r_idx
                if ft == "Integer":
                    try:
                        int(v_str)
                    except ValueError:
                        errors.append(
                            f"Model '{m_name}', demo dòng #{r_idx}, field '{fn}': '{val}' không phải số nguyên (Integer)."
                        )
                elif ft in ("Float", "Monetary"):
                    try:
                        float(v_str)
                    except ValueError:
                        errors.append(
                            f"Model '{m_name}', demo dòng #{r_idx}, field '{fn}': '{val}' không phải số thực ({ft})."
                        )
                elif ft == "Selection":
                    valid_keys = {k for k, _ in _parse_selection_options(f_meta.get("options", ""))}
                    if valid_keys and v_str not in valid_keys:
                        errors.append(
                            f"Model '{m_name}', demo dòng #{r_idx}, field '{fn}': giá trị '{v_str}' không nằm trong Selection ({', '.join(sorted(valid_keys))})."
                        )
                elif ft == "Date":
                    if not VALID_DATE_RE.match(v_str):
                        errors.append(
                            f"Model '{m_name}', demo dòng #{r_idx}, field '{fn}': '{v_str}' không đúng định dạng ngày YYYY-MM-DD."
                        )
                elif ft == "Many2one":
                    if not VALID_XMLID_RE.match(v_str):
                        co_slug = _to_file_name((f_meta.get("options") or "model").strip())
                        errors.append(
                            f"Model '{m_name}', demo dòng #{r_idx}, field '{fn}': giá trị Many2one '{v_str}' phải là XML ID (không dấu/khoảng trắng, vd: demo_{co_slug}_1)."
                        )

    # Validate custom record rules (ir.rule)
    own_model_names = {
        (m.get("name") or "").strip()
        for m in models
        if _get_model_mode(m) != "inherit" and (m.get("name") or "").strip()
    }
    for cr_idx, rule in enumerate(spec.get("record_rules") or [], start=1):
        r_model = (rule.get("model") or "").strip()
        r_dom = (rule.get("domain") or "").strip()
        r_role = (rule.get("role_key") or "").strip()
        if not r_model or r_model not in own_model_names:
            errors.append(f"Record Rule #{cr_idx}: model '{r_model}' không thuộc danh sách model mới của module.")
        if r_role:
            _validate_group_refs(spec, r_role, f"Record Rule #{cr_idx}", role_keys, errors)
        if not r_dom:
            errors.append(f"Record Rule #{cr_idx}: cần nhập biểu thức domain (vd: [('create_uid', '=', user.id)]).")
        else:
            try:
                ast.parse(f"_d = ({r_dom})")
            except SyntaxError as exc:
                errors.append(f"Record Rule #{cr_idx}: cú pháp domain '{r_dom}' không hợp lệ ({exc.msg}).")

    # Validate Tier 3 OWL Dashboard
    dash = spec.get("dashboard") or {}
    if dash.get("enabled"):
        own_models_map: dict[str, dict[str, dict]] = {}
        for m in models:
            if _get_model_mode(m) == "new":
                mn = (m.get("name") or "").strip()
                if mn:
                    own_models_map[mn] = {
                        (f.get("name") or "").strip(): f
                        for f in (m.get("fields") or [])
                        if (f.get("name") or "").strip()
                    }
        if not own_models_map:
            errors.append("Dashboard OWL yêu cầu module có ít nhất 1 model mới (_name).")

        for k_idx, kpi in enumerate(dash.get("kpis") or [], start=1):
            k_model = (kpi.get("model") or "").strip()
            k_agg = (kpi.get("aggregate") or "count").strip().lower()
            k_field = (kpi.get("field") or "").strip()
            k_dom = (kpi.get("domain") or "").strip()
            k_col = (kpi.get("color") or "primary").strip()
            if k_model not in own_models_map:
                errors.append(f"Dashboard KPI #{k_idx}: model '{k_model}' không thuộc các model mới của module.")
            if k_agg not in VALID_KPI_AGGREGATES:
                errors.append(f"Dashboard KPI #{k_idx}: aggregate '{k_agg}' không hợp lệ (count/sum/avg).")
            elif k_agg in ("sum", "avg"):
                mf_map = own_models_map.get(k_model) or {}
                if not k_field or k_field not in mf_map:
                    errors.append(f"Dashboard KPI #{k_idx}: aggregate '{k_agg}' cần chọn field số hợp lệ trong '{k_model}'.")
                elif mf_map[k_field].get("type") not in NUMERIC_FIELD_TYPES:
                    errors.append(f"Dashboard KPI #{k_idx}: field '{k_field}' phải có kiểu Integer/Float/Monetary.")
            if k_col and k_col not in VALID_KPI_COLORS:
                errors.append(f"Dashboard KPI #{k_idx}: color '{k_col}' không hợp lệ.")
            if k_dom:
                try:
                    parsed_dom = ast.literal_eval(k_dom)
                    if not isinstance(parsed_dom, list):
                        errors.append(f"Dashboard KPI #{k_idx}: domain '{k_dom}' phải là Python list (vd: [('state', '=', 'done')]).")
                except Exception as exc:
                    errors.append(f"Dashboard KPI #{k_idx}: cú pháp domain '{k_dom}' không hợp lệ ({exc}).")

        for c_idx, ch in enumerate(dash.get("charts") or [], start=1):
            c_model = (ch.get("model") or "").strip()
            c_type = (ch.get("type") or "bar").strip()
            c_iv = (ch.get("interval") or "").strip().lower()
            c_agg = (ch.get("aggregate") or "sum").strip().lower()
            mf_map = own_models_map.get(c_model) or {}
            if c_model not in own_models_map:
                errors.append(f"Dashboard biểu đồ #{c_idx}: model '{c_model}' không thuộc các model mới của module.")
            if c_type not in VALID_DASHBOARD_CHART_TYPES:
                errors.append(
                    f"Dashboard biểu đồ #{c_idx}: loại '{c_type}' không hợp lệ "
                    f"(chọn: {', '.join(sorted(VALID_DASHBOARD_CHART_TYPES))})."
                )
            if c_iv not in VALID_INTERVALS:
                errors.append(f"Dashboard biểu đồ #{c_idx}: interval '{c_iv}' không hợp lệ.")
            if c_agg not in VALID_KPI_AGGREGATES:
                errors.append(f"Dashboard biểu đồ #{c_idx}: aggregate '{c_agg}' không hợp lệ (count/sum/avg).")
            if c_model in own_models_map:
                if c_type == "scatter":
                    xf = (ch.get("x_field") or ch.get("group_by") or "").strip()
                    yf = (ch.get("y_field") or ch.get("measure_field") or "").strip()
                    if not xf or xf not in mf_map or mf_map[xf].get("type") not in NUMERIC_FIELD_TYPES:
                        errors.append(f"Dashboard biểu đồ #{c_idx} (scatter): x_field '{xf}' phải là field số trong '{c_model}'.")
                    if not yf or yf not in mf_map or mf_map[yf].get("type") not in NUMERIC_FIELD_TYPES:
                        errors.append(f"Dashboard biểu đồ #{c_idx} (scatter): y_field '{yf}' phải là field số trong '{c_model}'.")
                else:
                    gb = (ch.get("group_by") or "").strip()
                    mf = (ch.get("measure_field") or "").strip()
                    cf = (ch.get("col_field") or "").strip()
                    mf2 = (ch.get("measure_field_2") or "").strip()
                    if not gb or gb not in mf_map:
                        errors.append(f"Dashboard biểu đồ #{c_idx}: group_by '{gb}' không tồn tại trong '{c_model}'.")
                    if mf:
                        if mf not in mf_map or mf_map[mf].get("type") not in NUMERIC_FIELD_TYPES:
                            errors.append(f"Dashboard biểu đồ #{c_idx}: measure_field '{mf}' phải là field số trong '{c_model}'.")
                    elif c_agg in ("sum", "avg") and c_type not in ("mixed",):
                        # count fallback is allowed only if aggregate=='count'
                        pass
                    if c_type == "stacked_bar":
                        if not cf or cf not in mf_map:
                            errors.append(f"Dashboard biểu đồ #{c_idx} (stacked_bar): cần chọn col_field hợp lệ trong '{c_model}'.")
                        elif cf == gb:
                            errors.append(f"Dashboard biểu đồ #{c_idx} (stacked_bar): col_field không được trùng group_by.")
                    if c_type == "mixed":
                        if not mf or mf not in mf_map or mf_map[mf].get("type") not in NUMERIC_FIELD_TYPES:
                            errors.append(f"Dashboard biểu đồ #{c_idx} (mixed): cần measure_field (số) trong '{c_model}'.")
                        if not mf2 or mf2 not in mf_map or mf_map[mf2].get("type") not in NUMERIC_FIELD_TYPES:
                            errors.append(f"Dashboard biểu đồ #{c_idx} (mixed): cần measure_field_2 (số) trong '{c_model}'.")

        tl = dash.get("timeline") or {}
        if tl.get("enabled"):
            t_model = (tl.get("model") or "").strip()
            t_start = (tl.get("date_start") or "").strip()
            t_stop = (tl.get("date_stop") or "").strip()
            t_prog = (tl.get("progress_field") or "").strip()
            t_state = (tl.get("state_field") or "").strip()
            if t_model not in own_models_map:
                errors.append(f"Dashboard Timeline: model '{t_model}' không thuộc các model mới của module.")
            else:
                tf_map = own_models_map[t_model]
                if not t_start or t_start not in tf_map or tf_map[t_start].get("type") not in DATE_FIELD_TYPES:
                    errors.append(f"Dashboard Timeline: date_start '{t_start}' phải là field Date/Datetime.")
                if not t_stop or t_stop not in tf_map or tf_map[t_stop].get("type") not in DATE_FIELD_TYPES:
                    errors.append(f"Dashboard Timeline: date_stop '{t_stop}' phải là field Date/Datetime.")
                if t_prog and (t_prog not in tf_map or tf_map[t_prog].get("type") not in NUMERIC_FIELD_TYPES):
                    errors.append(f"Dashboard Timeline: progress_field '{t_prog}' phải là field số.")
                if t_state and t_state not in tf_map:
                    errors.append(f"Dashboard Timeline: state_field '{t_state}' không tồn tại trong '{t_model}'.")

    return errors


COMMON_ODOO_MODELS = {
    "res.partner", "res.users", "res.company", "res.currency", "res.country",
    "res.country.state", "product.product", "product.template", "uom.uom",
    "sale.order", "sale.order.line", "account.move", "account.tax",
    "hr.employee", "hr.department", "stock.picking", "stock.location",
    "crm.lead", "purchase.order", "project.project", "project.task",
    "mail.thread", "ir.attachment",
}

INHERIT_DEPEND_HINTS = {
    "sale.": "sale",
    "hr.": "hr",
    "product.": "product",
    "account.": "account",
    "stock.": "stock",
    "crm.": "crm",
    "purchase.": "purchase",
    "project.": "project",
}


def analyze_spec_warnings(spec: dict) -> list[dict]:
    """Static preflight warnings to catch collision/dependency/comodel pitfalls before installing."""
    warnings: list[dict] = []
    tech_name = (spec.get("technical_name") or "").strip()
    depends_set = {d.strip() for d in (spec.get("depends") or "base").split(",") if d.strip()}
    depends_set.add("base")
    models = spec.get("models") or []
    spec_model_names = {(m.get("name") or "").strip() for m in models if (m.get("name") or "").strip()}
    prefix_ok = bool(tech_name and VALID_TECH_NAME_RE.match(tech_name))

    for m in models:
        m_name = (m.get("name") or "").strip()
        m_mode = _get_model_mode(m)
        if not m_name:
            continue
        if m_mode == "new" and "." not in m_name:
            suggestion = f"{tech_name}.{m_name}" if prefix_ok else ""
            warnings.append({
                "level": "warning",
                "code": "BARE_MODEL_NAME",
                "model": m_name,
                "field": "",
                "message": (
                    f"Model '{m_name}' không có tiền tố namespace (dễ đụng bảng/module khác trên cùng database Odoo)."
                    + (f" Gợi ý đổi thành '{suggestion}'." if suggestion else "")
                ),
                "suggestion": suggestion,
            })
        if m_mode == "inherit":
            for pref, dep_mod in INHERIT_DEPEND_HINTS.items():
                if m_name.startswith(pref) and dep_mod not in depends_set:
                    warnings.append({
                        "level": "warning",
                        "code": "INHERIT_MISSING_DEPEND",
                        "model": m_name,
                        "field": "",
                        "message": f"Model kế thừa '{m_name}' thường cần thêm '{dep_mod}' vào depends trong Manifest.",
                        "suggestion": dep_mod,
                    })
                    break
        seq_prefix = (m.get("sequence_prefix") or "").strip() if m_mode == "new" else ""
        seq_field = (m.get("sequence_field") or "name").strip()
        for f in m.get("fields") or []:
            f_name = (f.get("name") or "").strip()
            f_type = f.get("type") or "Char"
            if (f.get("groups") or "").strip() and f.get("required") and not (f.get("default") or "").strip() and not (seq_prefix and f_name == seq_field):
                warnings.append({
                    "level": "warning",
                    "code": "SENSITIVE_REQUIRED_FIELD",
                    "model": m_name,
                    "field": f_name,
                    "message": (
                        f"Model '{m_name}', field '{f_name}' đang giới hạn groups='{f.get('groups')}' nhưng lại bắt buộc "
                        "(required=True) và không có giá trị mặc định — user ngoài nhóm sẽ không thể tạo bản ghi mới."
                    ),
                    "suggestion": "",
                })
            if (f.get("compute_expr") or "").strip() and f.get("compute_store", True) and not (f.get("compute_depends") or "").strip():
                warnings.append({
                    "level": "warning",
                    "code": "COMPUTE_MISSING_DEPENDS",
                    "model": m_name,
                    "field": f_name,
                    "message": (
                        f"Model '{m_name}', field tính toán '{f_name}' đang bật store=True nhưng thiếu compute_depends — "
                        "Odoo sẽ không tự tính lại khi dữ liệu thay đổi."
                    ),
                    "suggestion": "",
                })
            if f_type == "Integer" and any(k in f_name.lower() for k in ("phone", "sdt", "dien_thoai", "mobile")):
                warnings.append({
                    "level": "warning",
                    "code": "PHONE_AS_INTEGER",
                    "model": m_name,
                    "field": f_name,
                    "message": (
                        f"Model '{m_name}', field '{f_name}': số điện thoại để kiểu Integer sẽ mất số 0 ở đầu "
                        "và không dùng được widget='phone'. Khuyên đổi sang kiểu Char."
                    ),
                    "suggestion": "",
                })
            if f_type not in ("Many2one", "One2many", "Many2many"):
                continue
            opts = (f.get("options") or "").strip()
            comodel = opts.split(",", 1)[0].strip() if f_type == "One2many" else opts
            if comodel and comodel not in spec_model_names and comodel not in COMMON_ODOO_MODELS:
                warnings.append({
                    "level": "warning",
                    "code": "UNKNOWN_COMODEL",
                    "model": m_name,
                    "field": f_name,
                    "message": (
                        f"Model '{m_name}', field '{f_name}' ({f_type}) trỏ tới '{comodel}' "
                        "không có trong module này hoặc danh sách model Odoo phổ biến — hãy kiểm tra tên model/depends."
                    ),
                    "suggestion": "",
                })
    return warnings


def _build_manifest(
    spec: dict,
    model_files: list[str],
    sequence_files: list[str],
    report_files: list[str],
    demo_files: list[str],
    has_own_models: bool,
    has_chatter: bool,
    has_roles: bool,
    cron_files: list[str] | None = None,
    has_dashboard: bool = False,
) -> str:
    tech_name = (spec.get("technical_name") or "").strip()
    odoo_target = spec.get("odoo_target", "18.0")
    raw_version, _ = normalize_version(spec.get("version") or "", odoo_target)
    depends = [d.strip() for d in (spec.get("depends") or "base").split(",") if d.strip()]
    if "base" not in depends:
        depends.insert(0, "base")
    if has_dashboard and "web" not in depends:
        depends.append("web")
    if has_chatter and "mail" not in depends:
        depends.append("mail")

    # Strict Odoo load order: security.xml -> ir.model.access.csv -> sequences -> crons -> views -> dashboard -> menu -> reports -> data demos
    data_entries: list[str] = []
    if has_roles and has_own_models:
        data_entries.append("security/security.xml")
    if has_own_models:
        data_entries.append("security/ir.model.access.csv")
    data_entries.extend(sequence_files)
    if cron_files:
        data_entries.extend(cron_files)
    for mf in model_files:
        data_entries.append(f"views/{mf}_views.xml")
    if has_dashboard and has_own_models:
        data_entries.append("views/dashboard_action.xml")
    if has_own_models:
        data_entries.append("views/menu.xml")
    data_entries.extend(report_files)

    demo_mode = spec.get("demo_mode", "demo")
    demo_entries: list[str] = []
    if demo_files:
        if demo_mode == "data":
            data_entries.extend(demo_files)
        else:
            demo_entries.extend(demo_files)

    lines = [
        "# -*- coding: utf-8 -*-",
        "{",
        f"    'name': {_py_str(spec.get('display_name') or spec.get('technical_name'))},",
        f"    'version': {_py_str(raw_version)},",
        f"    'category': {_py_str(spec.get('category') or 'Uncategorized')},",
        f"    'summary': {_py_str(spec.get('summary') or '')},",
        f"    'description': {_py_str(spec.get('description') or '')},",
        f"    'author': {_py_str(spec.get('author') or '')},",
        f"    'website': {_py_str(spec.get('website') or '')},",
        f"    'license': {_py_str(spec.get('license') or 'LGPL-3')},",
        f"    'depends': {depends!r},",
        "    'data': [",
    ]
    for d in data_entries:
        lines.append(f"        {_py_str(d)},")
    lines.append("    ],")
    if demo_entries:
        lines.append("    'demo': [")
        for d in demo_entries:
            lines.append(f"        {_py_str(d)},")
        lines.append("    ],")
    if has_dashboard and has_own_models:
        lines.extend([
            "    'assets': {",
            "        'web.assets_backend': [",
            f"            {_py_str(f'{tech_name}/static/src/dashboard/dashboard.css')},",
            f"            {_py_str(f'{tech_name}/static/src/dashboard/dashboard.js')},",
            f"            {_py_str(f'{tech_name}/static/src/dashboard/dashboard.xml')},",
            "        ],",
            "    },",
        ])
    app_flag = bool(spec.get("application", True))
    lines.extend([
        "    'installable': True,",
        f"    'application': {app_flag!r},",
        "}",
        "",
    ])
    return "\n".join(lines)


def _collect_transitive_children(direct_map: dict[str, list[str]], parent: str) -> list[str]:
    """Return ordered transitive descendants of parent without cycles."""
    ordered: list[str] = []
    visited: set[str] = {parent}
    queue = list(direct_map.get(parent, []))
    while queue:
        node = queue.pop(0)
        if node in visited:
            continue
        visited.add(node)
        ordered.append(node)
        queue.extend(direct_map.get(node, []))
    return ordered


def _build_model_py(model: dict, spec: dict | None = None, odoo_target: str = "18.0") -> str:
    m_name = model["name"].strip()
    m_mode = _get_model_mode(model)
    m_desc = (model.get("description") or m_name).strip()
    cls_name = _to_class_name(m_name)
    if m_mode == "inherit":
        cls_name = f"{cls_name}Inherit"
    rec_name = (model.get("rec_name") or "").strip()
    order = (model.get("order") or "").strip()
    enable_chatter = (m_mode == "new") and bool(model.get("enable_chatter"))
    seq_prefix = (model.get("sequence_prefix") or "").strip() if m_mode == "new" else ""
    seq_field = (model.get("sequence_field") or "name").strip()
    constraints = model.get("constraints") or []
    smart_buttons = (model.get("smart_buttons") or []) if m_mode == "new" else []
    crons = (model.get("crons") or []) if m_mode == "new" else []

    fields = model.get("fields", [])
    fields_map = {(f.get("name") or "").strip(): f for f in fields if (f.get("name") or "").strip()}
    computed_fields = [f for f in fields if (f.get("compute_expr") or "").strip()]
    dependent_fields = [f for f in fields if (f.get("depends_on") or "").strip()]
    buttons = model.get("buttons") or []
    needs_api = bool(computed_fields or dependent_fields or seq_prefix or constraints or smart_buttons)

    base_class = "models.TransientModel" if m_mode == "transient" else "models.Model"

    lines = [
        "# -*- coding: utf-8 -*-",
        f"from odoo import models, fields{', api' if needs_api else ''}",
    ]
    if constraints:
        lines.append("from odoo.exceptions import ValidationError")
    lines.extend([
        "",
        "",
        f"class {cls_name}({base_class}):",
    ])

    if m_mode == "inherit":
        lines.append(f"    _inherit = {_py_str(m_name)}")
    else:
        lines.append(f"    _name = {_py_str(m_name)}")
        lines.append(f"    _description = {_py_str(m_desc)}")
        if enable_chatter:
            lines.append("    _inherit = ['mail.thread', 'mail.activity.mixin']")
        if rec_name:
            lines.append(f"    _rec_name = {_py_str(rec_name)}")
        if order:
            lines.append(f"    _order = {_py_str(order)}")

    unique_fields = [f for f in fields if f.get("unique")]
    if unique_fields and m_mode != "transient":
        lines.append("")
        lines.append("    _sql_constraints = [")
        for uf in unique_fields:
            uf_name = uf["name"].strip()
            uf_label = (uf.get("string") or uf_name).strip()
            lines.append(
                f"        ('{_to_file_name(m_name)}_{uf_name}_uniq', 'unique({uf_name})', "
                f"{_py_str(f'{uf_label} đã tồn tại, vui lòng nhập giá trị khác!')}),"
            )
        lines.append("    ]")

    lines.append("")

    if _needs_auto_currency(model):
        lines.append(
            "    currency_id = fields.Many2one('res.currency', string='Tiền tệ', "
            "default=lambda self: self.env.company.currency_id)"
        )
    if _needs_auto_company(model):
        lines.append(
            "    company_id = fields.Many2one('res.company', string='Công ty', "
            "default=lambda self: self.env.company)"
        )

    for f in fields:
        f_name = f["name"].strip()
        f_label = (f.get("string") or f_name).strip()
        f_type = f.get("type") or "Char"
        options_raw = (f.get("options") or "").strip()
        compute_expr = (f.get("compute_expr") or "").strip()

        args = [f"string={_py_str(f_label)}"]
        if f_type == "Selection":
            args.insert(0, repr(_parse_selection_options(options_raw)))
        elif f_type in ("Many2one", "Many2many"):
            args.insert(0, _py_str(options_raw))
        elif f_type == "One2many":
            comodel, inverse = [p.strip() for p in options_raw.split(",", 1)]
            args.insert(0, _py_str(inverse))
            args.insert(0, _py_str(comodel))

        if compute_expr:
            args.append(f"compute='_compute_{f_name}'")
            if f.get("compute_store", True):
                args.append("store=True")
        if f.get("required"):
            args.append("required=True")
        if f.get("readonly"):
            args.append("readonly=True")

        default_expr = _format_default(f_type, f.get("default", ""))
        if default_expr is not None:
            args.append(f"default={default_expr}")
        elif seq_prefix and f_name == seq_field:
            args.append("default='Mới'")
            args.append("copy=False")

        if (f.get("help") or "").strip():
            args.append(f"help={_py_str(f['help'].strip())}")

        if enable_chatter and f_type not in NON_TRACKABLE_TYPES and (f.get("required") or f_name == "state"):
            args.append("tracking=True")
        if spec and (f.get("groups") or "").strip():
            resolved_fg = _resolve_groups_attr(spec, f["groups"])
            if resolved_fg:
                args.append(f"groups={_py_str(resolved_fg)}")

        lines.append(f"    {f_name} = fields.{f_type}({', '.join(args)})")

    for sb in smart_buttons:
        sb_name = sb["name"].strip()
        sb_label = (sb.get("label") or sb_name).strip()
        lines.append(
            f"    {sb_name}_count = fields.Integer(string={_py_str(f'Số {sb_label}')}, compute='_compute_{sb_name}_count')"
        )

    if seq_prefix:
        lines.extend([
            "",
            "    @api.model_create_multi",
            "    def create(self, vals_list):",
            "        for vals in vals_list:",
            f"            if not vals.get({_py_str(seq_field)}) or vals.get({_py_str(seq_field)}) == 'Mới':",
            f"                vals[{_py_str(seq_field)}] = self.env['ir.sequence'].next_by_code({_py_str(f'{m_name}.sequence')}) or 'Mới'",
            "        return super().create(vals_list)",
        ])

    for cf in computed_fields:
        f_name = cf["name"].strip()
        deps = [d.strip() for d in (cf.get("compute_depends") or "").split(",") if d.strip()]
        expr = (cf.get("compute_expr") or "0").strip()
        lines.append("")
        if deps:
            deps_args = ", ".join(_py_str(d) for d in deps)
            lines.append(f"    @api.depends({deps_args})")
        lines.append(f"    def _compute_{f_name}(self):")
        lines.append("        for rec in self:")
        lines.append(f"            rec.{f_name} = {expr}")

    for c_idx, c in enumerate(constraints, start=1):
        c_field = c["field"].strip()
        c_cond = c["condition"].strip()
        c_msg = (c.get("message") or f"Giá trị trường '{c_field}' không hợp lệ!").strip()
        lines.extend([
            "",
            f"    @api.constrains({_py_str(c_field)})",
            f"    def _check_{c_field}_{c_idx}(self):",
            "        for rec in self:",
            f"            if {c_cond}:",
            f"                raise ValidationError({_py_str(c_msg)})",
        ])

    # Generate transitive @api.onchange to reset child & grandchild fields when parent changes
    parent_to_direct_children: dict[str, list[str]] = {}
    for df in dependent_fields:
        p = df["depends_on"].strip()
        parent_to_direct_children.setdefault(p, []).append(df["name"].strip())
    for p_field in parent_to_direct_children:
        all_children = _collect_transitive_children(parent_to_direct_children, p_field)
        lines.append("")
        lines.append(f"    @api.onchange({_py_str(p_field)})")
        lines.append(f"    def _onchange_{p_field}(self):")
        for ch in all_children:
            lines.append(f"        self.{ch} = False")

    def _build_wizard_filter_lines(target_model: str) -> list[str]:
        list_tag = "list" if odoo_target == "18.0" else "tree"
        raw_vm = (model.get("wizard_view_mode") or f"pivot,graph,{list_tag},form").strip()
        vm_tokens = [
            (list_tag if tok.strip() in ("list", "tree") else tok.strip())
            for tok in raw_vm.split(",")
            if tok.strip()
        ]
        vm_str = ",".join(vm_tokens) or f"{list_tag},form"
        date_field = (model.get("wizard_date_field") or "date").strip()
        target_field_names: set[str] = set()
        if spec:
            for tm in spec.get("models") or []:
                if (tm.get("name") or "").strip() == target_model:
                    target_field_names = {
                        (tf.get("name") or "").strip()
                        for tf in (tm.get("fields") or [])
                        if (tf.get("name") or "").strip()
                    }
                    break
        w_lines = [
            "        self.ensure_one()",
            "        domain = []",
        ]
        if "date_from" in fields_map:
            w_lines.append("        if self.date_from:")
            w_lines.append(f"            domain.append(({_py_str(date_field)}, '>=', self.date_from))")
        if "date_to" in fields_map:
            w_lines.append("        if self.date_to:")
            w_lines.append(f"            domain.append(({_py_str(date_field)}, '<=', self.date_to))")
        for wf in fields:
            wfn = (wf.get("name") or "").strip()
            if wf.get("type") == "Many2one" and wfn and (not target_field_names or wfn in target_field_names):
                w_lines.append(f"        if self.{wfn}:")
                w_lines.append(f"            domain.append(({_py_str(wfn)}, '=', self.{wfn}.id))")
        w_lines.extend([
            "        return {",
            "            'type': 'ir.actions.act_window',",
            f"            'name': {_py_str(m_desc)},",
            f"            'res_model': {_py_str(target_model)},",
            f"            'view_mode': {_py_str(vm_str)},",
            "            'domain': domain,",
            "            'target': 'current',",
            "        }",
        ])
        return w_lines

    for sb in smart_buttons:
        sb_name = sb["name"].strip()
        sb_label = (sb.get("label") or sb_name).strip()
        sb_co = sb["comodel"].strip()
        sb_inv = sb["inverse_field"].strip()
        o2m_match = next(
            (
                f["name"].strip()
                for f in fields
                if f.get("type") == "One2many"
                and "," in (f.get("options") or "")
                and [p.strip() for p in f["options"].split(",", 1)] == [sb_co, sb_inv]
            ),
            None,
        )
        lines.append("")
        if o2m_match:
            lines.append(f"    @api.depends({_py_str(o2m_match)})")
        lines.append(f"    def _compute_{sb_name}_count(self):")
        lines.append("        for rec in self:")
        lines.append(
            f"            rec.{sb_name}_count = self.env[{_py_str(sb_co)}].search_count([({_py_str(sb_inv)}, '=', rec.id)])"
        )
        list_tag = "list" if odoo_target == "18.0" else "tree"
        lines.extend([
            "",
            f"    def action_open_{sb_name}(self):",
            "        self.ensure_one()",
            "        return {",
            "            'type': 'ir.actions.act_window',",
            f"            'name': {_py_str(sb_label)},",
            f"            'res_model': {_py_str(sb_co)},",
            f"            'view_mode': '{list_tag},form',",
            f"            'domain': [({_py_str(sb_inv)}, '=', self.id)],",
            f"            'context': {{'default_{sb_inv}': self.id}},",
            "        }",
        ])

    state_field = fields_map.get("state")
    state_keys = (
        [k for k, _ in _parse_selection_options(state_field.get("options", ""))]
        if state_field and state_field.get("type") == "Selection"
        else []
    )
    for cr in crons:
        cr_name = cr["name"].strip()
        act_type = (cr.get("action_type") or "mark_overdue").strip().lower()
        lines.append("")
        lines.append(f"    def _cron_{cr_name}(self):")
        if act_type == "mark_overdue":
            df_name = (cr.get("deadline_field") or "").strip()
            df_type = (fields_map.get(df_name) or {}).get("type") or "Date"
            t_state = (cr.get("target_state") or "").strip()
            raw_excl = cr.get("exclude_states")
            if isinstance(raw_excl, str) and raw_excl.strip():
                excl_list = [x.strip() for x in raw_excl.split(",") if x.strip()]
            else:
                excl_list = [s for s in ("done", "cancel", "approved", "paid", t_state) if s in state_keys]
            if t_state and t_state not in excl_list:
                excl_list.append(t_state)
            now_expr = "fields.Datetime.now()" if df_type == "Datetime" else "fields.Date.context_today(self)"
            lines.append(f"        today = {now_expr}")
            lines.append(
                f"        overdue_recs = self.search([({_py_str(df_name)}, '<', today), ('state', 'not in', {excl_list!r})])"
            )
            lines.append("        for rec in overdue_recs:")
            lines.append(f"            rec.state = {_py_str(t_state)}")
            if enable_chatter:
                cr_lbl = (cr.get("label") or f"Tự động chuyển sang {t_state}").strip()
                lines.append(f"            rec.message_post(body={_py_str(f'Cron: {cr_lbl} (quá hạn).')})")
        else:
            cr_code = (cr.get("code") or "pass").strip()
            for ln in cr_code.splitlines():
                lines.append(f"        {ln}")

    wizard_target = (model.get("wizard_target_model") or "").strip() if m_mode == "transient" else ""
    if m_mode == "transient" and not buttons:
        lines.append("")
        lines.append("    def action_confirm(self):")
        if wizard_target:
            lines.extend(_build_wizard_filter_lines(wizard_target))
        else:
            lines.append("        return {'type': 'ir.actions.act_window_close'}")

    for b in buttons:
        b_name = b["name"].strip()
        target_state = (b.get("target_state") or "").strip()
        b_act_type = (b.get("action_type") or "").strip().lower()
        lines.append("")
        lines.append(f"    def action_{b_name}(self):")
        if m_mode == "transient" and wizard_target and (b_act_type == "filter_view" or not target_state):
            lines.extend(_build_wizard_filter_lines(wizard_target))
        else:
            lines.append("        for rec in self:")
            if target_state:
                lines.append(f"            rec.state = {_py_str(target_state)}")
            else:
                lines.append("            pass")

    lines.append("")
    return "\n".join(lines)


def _build_security_xml(spec: dict) -> str:
    tech_name = spec["technical_name"].strip()
    display_name = (spec.get("display_name") or tech_name).strip()
    roles = _get_effective_roles(spec)
    group_records: list[str] = []

    if roles:
        group_records.append(
            f'    <record id="module_category_{xml_escape(tech_name)}" model="ir.module.category">\n'
            f'        <field name="name">{xml_escape(display_name)}</field>\n'
            '        <field name="sequence">50</field>\n'
            '    </record>'
        )
        for r in roles:
            rk = r["key"]
            rn = r["name"]
            imp_keys = r.get("implied_keys") or []
            if imp_keys:
                imp_eval = ", ".join(f"(4, ref('group_{xml_escape(tech_name)}_{xml_escape(ik)}'))" for ik in imp_keys)
            else:
                imp_eval = "(4, ref('base.group_user'))"
            users_line = (
                "\n        <field name=\"users\" eval=\"[(4, ref('base.user_root')), (4, ref('base.user_admin'))]\"/>"
                if r.get("assign_admin")
                else ""
            )
            group_records.append(
                f'    <record id="group_{xml_escape(tech_name)}_{xml_escape(rk)}" model="res.groups">\n'
                f'        <field name="name">{xml_escape(rn)}</field>\n'
                f'        <field name="category_id" ref="module_category_{xml_escape(tech_name)}"/>\n'
                f'        <field name="implied_ids" eval="[{imp_eval}]"/>{users_line}\n'
                '    </record>'
            )

    # Record Rules (ir.rule)
    rule_records: list[str] = []
    if roles:
        non_admin = [r for r in roles if not r.get("assign_admin")]
        user_group_ref = f"group_{tech_name}_{(non_admin[0]['key'] if non_admin else roles[0]['key'])}"
        admin_roles = [r for r in roles if r.get("assign_admin")]
        manager_group_ref = f"group_{tech_name}_{(admin_roles[0]['key'] if admin_roles else roles[-1]['key'])}"
    else:
        user_group_ref = "base.group_user"
        manager_group_ref = "base.group_system"

    for m in spec.get("models") or []:
        if _get_model_mode(m) != "new":
            continue
        rmode = (m.get("record_rule_mode") or "none").strip().lower()
        if rmode in ("", "none"):
            continue
        m_name = m["name"].strip()
        m_file = _to_file_name(m_name)
        m_desc = (m.get("description") or m_name).strip()
        has_user_m2o = any(
            (f.get("name") or "").strip() == "user_id"
            and f.get("type") == "Many2one"
            and (f.get("options") or "").strip() == "res.users"
            for f in (m.get("fields") or [])
        )
        owner_dom = "['|', ('user_id', '=', user.id), ('user_id', '=', False)]" if has_user_m2o else "[('create_uid', '=', user.id)]"

        if rmode == "own_only":
            rule_records.append(
                f'        <record id="rule_{xml_escape(m_file)}_own_user" model="ir.rule">\n'
                f'            <field name="name">{xml_escape(m_desc)}: chỉ xem/sửa bản ghi của mình</field>\n'
                f'            <field name="model_id" ref="model_{xml_escape(m_file)}"/>\n'
                f'            <field name="domain_force">{xml_escape(owner_dom)}</field>\n'
                f'            <field name="groups" eval="[(4, ref(\'{xml_escape(user_group_ref)}\'))]"/>\n'
                '        </record>'
            )
            rule_records.append(
                f'        <record id="rule_{xml_escape(m_file)}_own_manager" model="ir.rule">\n'
                f'            <field name="name">{xml_escape(m_desc)}: quản lý xem tất cả</field>\n'
                f'            <field name="model_id" ref="model_{xml_escape(m_file)}"/>\n'
                '            <field name="domain_force">[(1, \'=\', 1)]</field>\n'
                f'            <field name="groups" eval="[(4, ref(\'{xml_escape(manager_group_ref)}\'))]"/>\n'
                '        </record>'
            )
        elif rmode == "read_all_write_own":
            rule_records.append(
                f'        <record id="rule_{xml_escape(m_file)}_read_all_user" model="ir.rule">\n'
                f'            <field name="name">{xml_escape(m_desc)}: xem tất cả &amp; tạo mới</field>\n'
                f'            <field name="model_id" ref="model_{xml_escape(m_file)}"/>\n'
                '            <field name="domain_force">[(1, \'=\', 1)]</field>\n'
                f'            <field name="groups" eval="[(4, ref(\'{xml_escape(user_group_ref)}\'))]"/>\n'
                '            <field name="perm_read" eval="True"/>\n'
                '            <field name="perm_write" eval="False"/>\n'
                '            <field name="perm_create" eval="True"/>\n'
                '            <field name="perm_unlink" eval="False"/>\n'
                '        </record>'
            )
            rule_records.append(
                f'        <record id="rule_{xml_escape(m_file)}_write_own_user" model="ir.rule">\n'
                f'            <field name="name">{xml_escape(m_desc)}: chỉ sửa/xóa bản ghi của mình</field>\n'
                f'            <field name="model_id" ref="model_{xml_escape(m_file)}"/>\n'
                f'            <field name="domain_force">{xml_escape(owner_dom)}</field>\n'
                f'            <field name="groups" eval="[(4, ref(\'{xml_escape(user_group_ref)}\'))]"/>\n'
                '            <field name="perm_read" eval="False"/>\n'
                '            <field name="perm_write" eval="True"/>\n'
                '            <field name="perm_create" eval="False"/>\n'
                '            <field name="perm_unlink" eval="True"/>\n'
                '        </record>'
            )
            rule_records.append(
                f'        <record id="rule_{xml_escape(m_file)}_write_all_manager" model="ir.rule">\n'
                f'            <field name="name">{xml_escape(m_desc)}: quản lý toàn quyền</field>\n'
                f'            <field name="model_id" ref="model_{xml_escape(m_file)}"/>\n'
                '            <field name="domain_force">[(1, \'=\', 1)]</field>\n'
                f'            <field name="groups" eval="[(4, ref(\'{xml_escape(manager_group_ref)}\'))]"/>\n'
                '        </record>'
            )
        elif rmode == "multi_company":
            rule_records.append(
                f'        <record id="rule_{xml_escape(m_file)}_multi_company" model="ir.rule">\n'
                f'            <field name="name">{xml_escape(m_desc)}: cô lập đa công ty</field>\n'
                f'            <field name="model_id" ref="model_{xml_escape(m_file)}"/>\n'
                '            <field name="domain_force">[\'|\', (\'company_id\', \'=\', False), (\'company_id\', \'in\', company_ids)]</field>\n'
                '        </record>'
            )

    for cr_idx, rule in enumerate(spec.get("record_rules") or [], start=1):
        r_model = (rule.get("model") or "").strip()
        m_file = _to_file_name(r_model)
        r_name = (rule.get("name") or f"{r_model} custom rule #{cr_idx}").strip()
        r_dom = (rule.get("domain") or "").strip()
        r_role = (rule.get("role_key") or "").strip()
        groups_line = ""
        if r_role:
            ref_id = r_role if "." in r_role else f"group_{tech_name}_{r_role}"
            groups_line = f'\n            <field name="groups" eval="[(4, ref(\'{xml_escape(ref_id)}\'))]"/>'
        pr = "True" if rule.get("r", True) else "False"
        pw = "True" if rule.get("w", True) else "False"
        pc = "True" if rule.get("c", True) else "False"
        pd = "True" if rule.get("d", False) else "False"
        rule_records.append(
            f'        <record id="rule_{xml_escape(m_file)}_custom_{cr_idx}" model="ir.rule">\n'
            f'            <field name="name">{xml_escape(r_name)}</field>\n'
            f'            <field name="model_id" ref="model_{xml_escape(m_file)}"/>\n'
            f'            <field name="domain_force">{xml_escape(r_dom)}</field>{groups_line}\n'
            f'            <field name="perm_read" eval="{pr}"/>\n'
            f'            <field name="perm_write" eval="{pw}"/>\n'
            f'            <field name="perm_create" eval="{pc}"/>\n'
            f'            <field name="perm_unlink" eval="{pd}"/>\n'
            '        </record>'
        )

    parts = ['<?xml version="1.0" encoding="utf-8"?>', "<odoo>"]
    if group_records:
        parts.append("\n\n".join(group_records))
    if rule_records:
        if group_records:
            parts.append("")
        parts.append('    <data noupdate="1">')
        parts.append("\n\n".join(rule_records))
        parts.append("    </data>")
    parts.append("</odoo>")
    parts.append("")
    return "\n".join(parts)


def _build_access_csv(spec: dict) -> str:
    tech_name = spec["technical_name"].strip()
    roles = _get_effective_roles(spec)
    acl_overrides = spec.get("security_acl") or {}
    lines = ["id,name,model_id:id,group_id:id,perm_read,perm_write,perm_create,perm_unlink"]
    for m in spec.get("models") or []:
        if _get_model_mode(m) == "inherit":
            continue
        m_name = m["name"].strip()
        m_file = _to_file_name(m_name)
        if roles:
            m_acl = acl_overrides.get(m_name) or {}
            for r in roles:
                rk = r["key"]
                ov = m_acl.get(rk)
                if isinstance(ov, dict):
                    pr = 1 if ov.get("r", True) else 0
                    pw = 1 if ov.get("w", False) else 0
                    pc = 1 if ov.get("c", False) else 0
                    pd = 1 if ov.get("d", False) else 0
                else:
                    pr, pw, pc, pd = r["default_acl"]
                lines.append(
                    f"access_{m_file}_{rk},access_{m_file}_{rk},model_{m_file},group_{tech_name}_{rk},{pr},{pw},{pc},{pd}"
                )
        else:
            access_mode = m.get("access_mode", "full")
            perms = "1,0,0,0" if access_mode == "read_only" else "1,1,1,1"
            lines.append(f"access_{m_file},access_{m_file},model_{m_file},base.group_user,{perms}")
            if access_mode == "read_only":
                lines.append(f"access_{m_file}_admin,access_{m_file}_admin,model_{m_file},base.group_system,1,1,1,1")
    lines.append("")
    return "\n".join(lines)


def _build_sequence_xml(model: dict) -> str:
    m_name = model["name"].strip()
    m_file = _to_file_name(m_name)
    m_desc = (model.get("description") or m_name).strip()
    prefix = (model.get("sequence_prefix") or f"{m_file.upper()}/").strip()
    try:
        padding = max(1, min(12, int(model.get("sequence_padding") or 4)))
    except (TypeError, ValueError):
        padding = 4
    return f"""<?xml version="1.0" encoding="utf-8"?>
<odoo>
    <data noupdate="1">
        <record id="seq_{m_file}" model="ir.sequence">
            <field name="name">{xml_escape(m_desc)} Sequence</field>
            <field name="code">{xml_escape(m_name)}.sequence</field>
            <field name="prefix">{xml_escape(prefix)}</field>
            <field name="padding">{padding}</field>
            <field name="company_id" eval="False"/>
        </record>
    </data>
</odoo>
"""


def _build_cron_xml(model: dict, odoo_target: str = "18.0") -> str:
    m_name = model["name"].strip()
    m_file = _to_file_name(m_name)
    m_desc = (model.get("description") or m_name).strip()
    records = []
    for cr in model.get("crons") or []:
        cr_name = cr["name"].strip()
        cr_label = (cr.get("label") or f"{m_desc}: {cr_name}").strip()
        try:
            iv_num = max(1, int(cr.get("interval_number") or 1))
        except (TypeError, ValueError):
            iv_num = 1
        iv_type = (cr.get("interval_type") or "days").strip().lower()
        numbercall_line = '\n            <field name="numbercall">-1</field>' if odoo_target == "16.0" else ""
        records.append(
            f'        <record id="ir_cron_{xml_escape(m_file)}_{xml_escape(cr_name)}" model="ir.cron">\n'
            f'            <field name="name">{xml_escape(cr_label)}</field>\n'
            f'            <field name="model_id" ref="model_{xml_escape(m_file)}"/>\n'
            f'            <field name="state">code</field>\n'
            f'            <field name="code">model._cron_{xml_escape(cr_name)}()</field>\n'
            f'            <field name="interval_number">{iv_num}</field>\n'
            f'            <field name="interval_type">{xml_escape(iv_type)}</field>{numbercall_line}\n'
            f'            <field name="active" eval="True"/>\n'
            f'        </record>'
        )
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<odoo>\n"
        '    <data noupdate="1">\n'
        + "\n".join(records)
        + "\n    </data>\n</odoo>\n"
    )


def _build_report_xml(spec: dict, model: dict) -> str:
    tech_name = spec["technical_name"].strip()
    m_name = model["name"].strip()
    m_file = _to_file_name(m_name)
    m_desc = (model.get("description") or m_name).strip()
    fields = model.get("fields") or []
    rec_name = (model.get("rec_name") or "name").strip()
    scalar_fields = [f for f in fields if f.get("type") not in ("One2many", "Many2many", "Binary")]
    o2m_fields = [f for f in fields if f.get("type") == "One2many"]

    title_expr = f"o.{rec_name}" if any(f["name"].strip() == rec_name for f in fields) else f"o.display_name"
    rows_xml = "\n".join(
        f'                                <tr>\n'
        f'                                    <th style="width:35%;">{xml_escape((f.get("string") or f["name"]).strip())}</th>\n'
        f'                                    <td><span t-field="o.{xml_escape(f["name"].strip())}"/></td>\n'
        f'                                </tr>'
        for f in scalar_fields
    )

    o2m_xml = ""
    for nf in o2m_fields:
        nf_name = xml_escape(nf["name"].strip())
        nf_label = xml_escape((nf.get("string") or nf["name"]).strip())
        o2m_xml += f"""
                        <h4 class="mt-4">{nf_label}</h4>
                        <table class="table table-sm table-bordered">
                            <thead><tr><th>Chi tiết</th></tr></thead>
                            <tbody>
                                <tr t-foreach="o.{nf_name}" t-as="line">
                                    <td><span t-esc="line.display_name"/></td>
                                </tr>
                            </tbody>
                        </table>"""

    return f"""<?xml version="1.0" encoding="utf-8"?>
<odoo>
    <record id="action_report_{m_file}" model="ir.actions.report">
        <field name="name">In {xml_escape(m_desc)}</field>
        <field name="model">{xml_escape(m_name)}</field>
        <field name="report_type">qweb-pdf</field>
        <field name="report_name">{xml_escape(tech_name)}.report_{m_file}_document</field>
        <field name="report_file">{xml_escape(tech_name)}.report_{m_file}_document</field>
        <field name="print_report_name">'{xml_escape(m_desc)} - %s' % (object.display_name)</field>
        <field name="binding_model_id" ref="model_{m_file}"/>
        <field name="binding_type">report</field>
    </record>

    <template id="report_{m_file}_document">
        <t t-call="web.html_container">
            <t t-foreach="docs" t-as="o">
                <t t-call="web.external_layout">
                    <div class="page">
                        <h2>{xml_escape(m_desc)}: <span t-esc="{title_expr}"/></h2>
                        <table class="table table-sm table-bordered mt-3">
                            <tbody>
{rows_xml}
                            </tbody>
                        </table>{o2m_xml}
                    </div>
                </t>
            </t>
        </t>
    </template>
</odoo>
"""


def _smart_field_widget(f: dict, for_list: bool = False) -> str:
    ft = f.get("type") or "Char"
    custom_widget = (f.get("widget") or "").strip()
    if custom_widget in WIDGET_ALLOWED_TYPES and ft not in WIDGET_ALLOWED_TYPES[custom_widget]:
        custom_widget = ""
    if for_list and custom_widget in LIST_FORBIDDEN_WIDGETS:
        custom_widget = "badge" if (custom_widget in ("radio", "statusbar") and ft == "Selection") else ""
    if custom_widget:
        if custom_widget == "radio":
            return ' widget="radio" options="{\'horizontal\': true}"'
        if custom_widget == "badge":
            return ' widget="badge" decoration-info="True"'
        if custom_widget == "image":
            return ' widget="image" class="oe_avatar"'
        return f' widget="{xml_escape(custom_widget)}"'
    fn = f["name"].strip().lower()
    if ft == "Many2many":
        return ' widget="many2many_tags"'
    if ft == "Boolean":
        return ' widget="boolean_toggle"'
    if ft == "Monetary":
        return ' widget="monetary"'
    if ft == "Selection":
        if for_list:
            return ' widget="badge" decoration-info="True"'
        opts = _parse_selection_options(f.get("options", ""))
        if fn != "state" and 1 <= len(opts) <= 3:
            return ' widget="radio" options="{\'horizontal\': true}"'
    if ft == "Char":
        if any(k in fn for k in ("phone", "sdt", "dien_thoai", "mobile")):
            return ' widget="phone"'
        if "email" in fn:
            return ' widget="email"'
        if any(k in fn for k in ("website", "url", "link")):
            return ' widget="url"'
    return ""


def _build_state_decorations(state_field: dict | None) -> str:
    if not state_field:
        return ""
    keys = {k for k, _ in _parse_selection_options(state_field.get("options", ""))}
    parts = []
    success_k = next((k for k in ("done", "confirmed", "approved", "paid") if k in keys), None)
    if success_k:
        parts.append(f'decoration-success="state == \'{xml_escape(success_k)}\'"')
    if "cancel" in keys:
        parts.append('decoration-danger="state == \'cancel\'"')
    if "draft" in keys:
        parts.append('decoration-muted="state == \'draft\'"')
    return (" " + " ".join(parts)) if parts else ""


def _build_model_views_xml(model: dict, odoo_target: str, spec: dict | None = None) -> str:
    m_name = model["name"].strip()
    m_mode = _get_model_mode(model)
    m_file = _to_file_name(m_name)
    m_desc = (model.get("description") or m_name).strip()
    fields = model.get("fields", [])

    # 1. INHERIT MODE: generate XPath extension view only
    if m_mode == "inherit":
        inh_ref = (model.get("inherit_view_ref") or "").strip() or DEFAULT_INHERIT_VIEWS.get(m_name, "")
        xpath_expr = (model.get("inherit_xpath_expr") or "//sheet").strip()
        xpath_pos = (model.get("inherit_xpath_pos") or "inside").strip().lower()
        inherit_ref_xml = f'\n        <field name="inherit_id" ref="{xml_escape(inh_ref)}"/>' if inh_ref else ""

        f_lines = "\n".join(
            f'                    <field name="{xml_escape(f["name"].strip())}"{_smart_field_widget(f, for_list=False)}/>'
            for f in fields
        )
        if xpath_expr == "//sheet" and xpath_pos == "inside":
            inner_xml = f"""                <group string="{xml_escape(m_desc)}">
{f_lines}
                </group>"""
        else:
            inner_xml = f_lines

        return f"""<?xml version="1.0" encoding="utf-8"?>
<odoo>
    <record id="view_{m_file}_form_inherit" model="ir.ui.view">
        <field name="name">{xml_escape(m_name)}.form.inherit</field>
        <field name="model">{xml_escape(m_name)}</field>{inherit_ref_xml}
        <field name="arch" type="xml">
            <xpath expr="{xml_escape(xpath_expr)}" position="{xml_escape(xpath_pos)}">
{inner_xml}
            </xpath>
        </field>
    </record>
</odoo>
"""

    # 2. TRANSIENT WIZARD MODE: popup form + footer + target="new"
    if m_mode == "transient":
        f_lines = "\n".join(
            f'                        <field name="{xml_escape(f["name"].strip())}"{_smart_field_widget(f, for_list=False)}/>'
            for f in fields
        )
        buttons = model.get("buttons") or []
        if buttons:
            btn_lines = "\n".join(
                f'                    <button name="action_{xml_escape(b["name"].strip())}" string="{xml_escape((b.get("label") or b["name"]).strip())}" type="object" class="btn-primary"/>'
                for b in buttons
            )
        else:
            btn_lines = '                    <button name="action_confirm" string="Xác nhận" type="object" class="btn-primary"/>'

        curr_wiz_xml = '                    <field name="currency_id" invisible="1"/>\n' if _needs_auto_currency(model) else ""
        return f"""<?xml version="1.0" encoding="utf-8"?>
<odoo>
    <record id="view_{m_file}_wizard_form" model="ir.ui.view">
        <field name="name">{xml_escape(m_name)}.wizard.form</field>
        <field name="model">{xml_escape(m_name)}</field>
        <field name="arch" type="xml">
            <form string="{xml_escape(m_desc)}">
                <sheet>
{curr_wiz_xml}                    <group>
{f_lines}
                    </group>
                </sheet>
                <footer>
{btn_lines}
                    <button string="Hủy" class="btn-secondary" special="cancel"/>
                </footer>
            </form>
        </field>
    </record>

    <record id="action_{m_file}" model="ir.actions.act_window">
        <field name="name">{xml_escape(m_desc)}</field>
        <field name="res_model">{xml_escape(m_name)}</field>
        <field name="view_mode">form</field>
        <field name="target">new</field>
    </record>
</odoo>
"""

    # 3. NEW MODEL MODE
    list_tag = "list" if odoo_target == "18.0" else "tree"
    editable = (model.get("editable_list") or "").strip()
    editable_attr = f' editable="{xml_escape(editable)}"' if editable in ("bottom", "top") else ""
    auto_curr = _needs_auto_currency(model)
    enable_chatter = bool(model.get("enable_chatter"))

    list_fields = [
        f for f in fields
        if f.get("show_in_list", True) is not False and f.get("type") not in ("Text", "Html", "One2many", "Binary")
    ]
    if not list_fields:
        list_fields = [f for f in fields if f.get("show_in_list", True) is not False] or fields

    def _fmt_list_field(f: dict) -> str:
        fn = f["name"].strip()
        f_type = f.get("type") or "Char"
        f_label = (f.get("string") or fn).strip()
        attrs = _smart_field_widget(f, for_list=True)
        agg = (f.get("list_aggregate") or "").strip().lower()
        if agg == "sum" and f_type in NUMERIC_FIELD_TYPES:
            attrs += f' sum="Tổng {xml_escape(f_label)}"'
        elif agg == "avg" and f_type in NUMERIC_FIELD_TYPES:
            attrs += f' avg="TB {xml_escape(f_label)}"'
        opt = (f.get("list_optional") or "").strip().lower()
        if opt in ("show", "hide"):
            attrs += f' optional="{opt}"'
        return f'                <field name="{xml_escape(fn)}"{attrs}/>'

    list_field_lines = [_fmt_list_field(f) for f in list_fields]
    if auto_curr:
        list_field_lines.append('                <field name="currency_id" column_invisible="True"/>' if odoo_target == "18.0" else '                <field name="currency_id" invisible="1"/>')
    state_field = next((f for f in fields if f["name"].strip() == "state" and f.get("type") == "Selection"), None)
    list_decor_attr = _build_state_decorations(state_field)
    if state_field and list_decor_attr and state_field not in list_fields:
        list_field_lines.append('                <field name="state" column_invisible="True"/>' if odoo_target == "18.0" else '                <field name="state" invisible="1"/>')
    list_fields_xml = "\n".join(list_field_lines)

    buttons = model.get("buttons") or []
    header_items = []
    for b in buttons:
        b_name = xml_escape(b["name"].strip())
        b_label = xml_escape((b.get("label") or b_name).strip())
        vis = (b.get("visible_states") or "").strip()
        vis_attr = ""
        if vis:
            vis_list = [s.strip() for s in vis.split(",") if s.strip()]
            if odoo_target == "18.0":
                if len(vis_list) == 1:
                    vis_attr = f' invisible="state != \'{xml_escape(vis_list[0])}\'"'
                else:
                    quoted = ", ".join(f"'{xml_escape(s)}'" for s in vis_list)
                    vis_attr = f' invisible="state not in ({quoted})"'
            else:
                vis_attr = f' states="{xml_escape(",".join(vis_list))}"'
        grp_attr = ""
        if spec and (b.get("groups") or "").strip():
            resolved_bg = _resolve_groups_attr(spec, b["groups"])
            if resolved_bg:
                grp_attr = f' groups="{xml_escape(resolved_bg)}"'
        header_items.append(
            f'                    <button name="action_{b_name}" string="{b_label}" type="object" class="oe_highlight"{vis_attr}{grp_attr}/>'
        )
    if state_field:
        header_items.append('                    <field name="state" widget="statusbar" options="{\'clickable\': \'1\'}"/>')

    header_xml = ""
    if header_items:
        header_xml = "                <header>\n" + "\n".join(header_items) + "\n                </header>\n"

    rec_name = (model.get("rec_name") or "name").strip()
    has_custom_layout = any(f.get("layout_zone") for f in fields)
    avatar_field = next(
        (f for f in fields if f.get("type") == "Binary" and any(k in f["name"].lower() for k in ("image", "anh", "avatar", "photo"))),
        None,
    )

    if has_custom_layout:
        title_fields = [f for f in fields if f.get("layout_zone") == "title" and f is not state_field and f is not avatar_field]
        left_fields = [f for f in fields if f.get("layout_zone") == "left" and f is not state_field and f is not avatar_field]
        right_fields = [f for f in fields if f.get("layout_zone") == "right" and f is not state_field and f is not avatar_field]
        notebook_fields = [f for f in fields if f.get("layout_zone") == "notebook" and f is not state_field and f is not avatar_field]
        for f in fields:
            if not f.get("layout_zone") and f is not state_field and f is not avatar_field:
                left_fields.append(f)
        title_field = title_fields[0] if title_fields else None
        group_fields = left_fields + right_fields
    else:
        title_field = next((f for f in fields if f["name"].strip() == rec_name), None)
        notebook_fields = [f for f in fields if f.get("type") in ("One2many", "Text", "Html")]
        group_fields = [
            f for f in fields
            if f is not title_field and f is not state_field and f is not avatar_field and f not in notebook_fields
        ]
        mid = (len(group_fields) + 1) // 2
        left_fields = group_fields[:mid]
        right_fields = group_fields[mid:]

    smart_buttons = model.get("smart_buttons") or []
    button_box_xml = ""
    if smart_buttons:
        sb_lines = []
        for sb in smart_buttons:
            sb_name = xml_escape(sb["name"].strip())
            sb_label = xml_escape((sb.get("label") or sb["name"]).strip())
            sb_icon = xml_escape((sb.get("icon") or "fa-list").strip())
            sb_lines.append(
                f'                        <button name="action_open_{sb_name}" type="object" class="oe_stat_button" icon="{sb_icon}">\n'
                f'                            <field name="{sb_name}_count" widget="statinfo" string="{sb_label}"/>\n'
                '                        </button>'
            )
        button_box_xml = (
            '                    <div class="oe_button_box" name="button_box">\n'
            + "\n".join(sb_lines)
            + "\n                    </div>\n"
        )

    avatar_xml = ""
    if avatar_field:
        av_name = xml_escape(avatar_field["name"].strip())
        avatar_xml = f'                    <field name="{av_name}" widget="image" class="oe_avatar"/>\n'

    curr_form_xml = '                    <field name="currency_id" invisible="1"/>\n' if auto_curr else ""
    if _needs_auto_company(model):
        curr_form_xml += '                    <field name="company_id" groups="base.group_multi_company"/>\n'
    rendered_form_names = {
        f["name"].strip()
        for f in (
            ([title_field] if title_field else [])
            + left_fields
            + right_fields
            + notebook_fields
            + ([state_field] if state_field else [])
            + ([avatar_field] if avatar_field else [])
        )
    }
    hidden_dep_parents = []
    for f in left_fields + right_fields:
        dp = (f.get("depends_on") or "").strip()
        if dp and dp not in rendered_form_names and dp != "currency_id" and dp not in hidden_dep_parents:
            hidden_dep_parents.append(dp)
    if hidden_dep_parents:
        curr_form_xml += "".join(
            f'                    <field name="{xml_escape(dp)}" invisible="1"/>\n'
            for dp in hidden_dep_parents
        )

    title_xml = ""
    if title_field:
        t_name = xml_escape(title_field["name"].strip())
        t_label = xml_escape((title_field.get("string") or title_field["name"]).strip())
        title_xml = (
            '                    <div class="oe_title">\n'
            f'                        <label for="{t_name}" class="o_form_label"/>\n'
            f'                        <h1><field name="{t_name}" placeholder="Nhập {t_label}..."/></h1>\n'
            '                    </div>\n'
        )

    def _fmt_form_field(f: dict) -> str:
        fn = xml_escape(f["name"].strip())
        f_type = f.get("type") or "Char"
        extra = _smart_field_widget(f, for_list=False)
        if (f.get("placeholder") or "").strip():
            extra += f' placeholder="{xml_escape(f["placeholder"].strip())}"'
        dep_parent = (f.get("depends_on") or "").strip()
        if dep_parent:
            dp_esc = xml_escape(dep_parent)
            if f_type in ("Many2one", "Many2many"):
                dep_target = (f.get("depends_target_field") or dep_parent).strip()
                dom = f"[('{dep_target}', '=', {dep_parent})]"
                extra += f' domain="{xml_escape(dom)}"'
            if odoo_target == "18.0":
                extra += f' invisible="not {dp_esc}"'
            else:
                extra += f' attrs="{{\'invisible\': [(\'{dp_esc}\', \'=\', False)]}}"'
        return f'                            <field name="{fn}"{extra}/>'

    group_xml = ""
    if left_fields and right_fields:
        left_xml = "\n".join(_fmt_form_field(f) for f in left_fields)
        right_xml = "\n".join(_fmt_form_field(f) for f in right_fields)
        group_xml = (
            "                    <group>\n"
            '                        <group string="Thông tin chung">\n'
            f"{left_xml}\n"
            "                        </group>\n"
            '                        <group string="Thông tin chi tiết">\n'
            f"{right_xml}\n"
            "                        </group>\n"
            "                    </group>\n"
        )
    elif left_fields or right_fields:
        single_fields = left_fields or right_fields
        single_xml = "\n".join(_fmt_form_field(f) for f in single_fields)
        group_xml = (
            '                    <group string="Thông tin chi tiết">\n'
            f"{single_xml}\n"
            "                    </group>\n"
        )

    notebook_xml = ""
    if notebook_fields:
        pages = []
        for nf in notebook_fields:
            nf_name = xml_escape(nf["name"].strip())
            nf_label = xml_escape((nf.get("string") or nf["name"]).strip())
            pages.append(
                f'                        <page string="{nf_label}">\n'
                f'                            <field name="{nf_name}"/>\n'
                "                        </page>"
            )
        notebook_xml = (
            "                    <notebook>\n"
            + "\n".join(pages)
            + "\n                    </notebook>\n"
        )

    chatter_xml = ""
    if enable_chatter:
        if odoo_target == "18.0":
            chatter_xml = "                <chatter/>\n"
        else:
            chatter_xml = (
                '                <div class="oe_chatter">\n'
                '                    <field name="message_follower_ids"/>\n'
                '                    <field name="activity_ids"/>\n'
                '                    <field name="message_ids"/>\n'
                '                </div>\n'
            )

    # Search view with quick filters + group by
    search_fields = [
        f for f in fields if f.get("type") in ("Char", "Integer", "Float", "Monetary", "Selection", "Many2one")
    ]
    search_fields_xml = "\n".join(
        f'                <field name="{xml_escape(f["name"].strip())}"/>' for f in search_fields
    )

    quick_filters = []
    for f in fields:
        fn = f["name"].strip()
        flabel = (f.get("string") or fn).strip()
        ft = f.get("type") or "Char"
        if ft == "Boolean":
            quick_filters.append(
                f'                <filter string="{xml_escape(flabel)}" '
                f'name="filter_{xml_escape(fn)}" '
                f'domain="[(\'{xml_escape(fn)}\', \'=\', True)]"/>'
            )
        elif ft == "Selection":
            opts = _parse_selection_options(f.get("options", ""))
            if 1 <= len(opts) <= 4:
                for opt_idx, (opt_k, opt_l) in enumerate(opts, start=1):
                    slug = _xml_id_slug(opt_k)
                    quick_filters.append(
                        f'                <filter string="{xml_escape(flabel)}: {xml_escape(opt_l)}" '
                        f'name="filter_{xml_escape(fn)}_{slug}_{opt_idx}" '
                        f'domain="[(\'{xml_escape(fn)}\', \'=\', \'{xml_escape(opt_k)}\')]"/>'
                    )
        elif ft in DATE_FIELD_TYPES:
            quick_filters.append(
                f'                <filter string="Theo ngày: {xml_escape(flabel)}" '
                f'name="date_{xml_escape(fn)}" '
                f'date="{xml_escape(fn)}"/>'
            )
    quick_filters_xml = ""
    if quick_filters:
        quick_filters_xml = "\n                <separator/>\n" + "\n".join(quick_filters)

    groupby_fields = [f for f in fields if f.get("type") in ("Selection", "Many2one", "Boolean")]
    groupby_xml = ""
    if groupby_fields:
        filters = "\n".join(
            f'                    <filter string="{xml_escape((f.get("string") or f["name"]).strip())}" '
            f'name="group_by_{xml_escape(f["name"].strip())}" '
            f'context="{{\'group_by\': \'{xml_escape(f["name"].strip())}\'}}"/>'
            for f in groupby_fields
        )
        groupby_xml = (
            '\n                <group expand="0" string="Nhóm theo">\n'
            f"{filters}\n"
            "                </group>"
        )

    view_modes_list = [list_tag, "form"]
    extra_views_xml = ""
    extra_actions_xml = ""
    fields_map = {(f.get("name") or "").strip(): f for f in fields if (f.get("name") or "").strip()}

    if model.get("enable_kanban"):
        view_modes_list.insert(0, "kanban")
        k_fields = list_fields[:4]
        kb_grp = (model.get("kanban_group_by") or "").strip()
        kb_prog = bool(model.get("kanban_progressbar")) and state_field is not None
        k_decl_names: list[str] = []
        k_decl_lines: list[str] = []
        for f in k_fields:
            fn = f["name"].strip()
            if fn not in k_decl_names:
                k_decl_names.append(fn)
                k_decl_lines.append(f'                <field name="{xml_escape(fn)}"/>')
        if kb_grp and kb_grp not in k_decl_names:
            k_decl_names.append(kb_grp)
            k_decl_lines.append(f'                <field name="{xml_escape(kb_grp)}"/>')
        if kb_prog and "state" not in k_decl_names:
            k_decl_names.append("state")
            k_decl_lines.append('                <field name="state"/>')
        if any(f.get("type") == "Monetary" for f in k_fields) and "currency_id" not in k_decl_names:
            k_decl_lines.append('                <field name="currency_id"/>')
        k_decl = "\n".join(k_decl_lines)
        kb_grp_attr = f' default_group_by="{xml_escape(kb_grp)}"' if kb_grp else ""
        prog_xml = ""
        if kb_prog and state_field:
            st_keys = [k for k, _ in _parse_selection_options(state_field.get("options", ""))]
            color_map = {}
            for sk in st_keys:
                sk_l = sk.lower()
                if sk_l in ("done", "approved", "confirmed", "paid", "completed"):
                    color_map[sk] = "success"
                elif sk_l in ("in_progress", "active", "open", "doing"):
                    color_map[sk] = "info"
                elif sk_l in ("overdue", "cancel", "cancelled", "rejected", "late"):
                    color_map[sk] = "danger"
                elif sk_l in ("draft", "planned", "new", "pending"):
                    color_map[sk] = "warning"
            if color_map:
                import json as _json
                prog_xml = f"\n                <progressbar field=\"state\" colors='{_json.dumps(color_map)}'/>"
        k_body = "\n".join(
            f'                                <div><strong>{xml_escape((f.get("string") or f["name"]).strip())}:</strong> <field name="{xml_escape(f["name"].strip())}"/></div>'
            for f in k_fields
        )
        t_name = "card" if odoo_target == "18.0" else "kanban-box"
        extra_views_xml += f"""
    <record id="view_{m_file}_kanban" model="ir.ui.view">
        <field name="name">{xml_escape(m_name)}.kanban</field>
        <field name="model">{xml_escape(m_name)}</field>
        <field name="arch" type="xml">
            <kanban{kb_grp_attr}>
{k_decl}{prog_xml}
                <templates>
                    <t t-name="{t_name}">
                        <div class="oe_kanban_global_click o_kanban_record">
                            <div class="o_kanban_record_body">
{k_body}
                            </div>
                        </div>
                    </t>
                </templates>
            </kanban>
        </field>
    </record>
"""

    cal_field = (model.get("calendar_date_field") or "").strip()
    if cal_field:
        view_modes_list.append("calendar")
        cal_title = xml_escape(rec_name if any(f["name"].strip() == rec_name for f in fields) else fields[0]["name"].strip())
        cal_attrs = f' date_start="{xml_escape(cal_field)}"'
        cal_stop = (model.get("calendar_date_stop") or "").strip()
        cal_color = (model.get("calendar_color_field") or "").strip()
        cal_mode = (model.get("calendar_mode") or "").strip().lower()
        if cal_stop:
            cal_attrs += f' date_stop="{xml_escape(cal_stop)}"'
        if cal_color:
            cal_attrs += f' color="{xml_escape(cal_color)}"'
        if cal_mode:
            cal_attrs += f' mode="{xml_escape(cal_mode)}"'
        extra_views_xml += f"""
    <record id="view_{m_file}_calendar" model="ir.ui.view">
        <field name="name">{xml_escape(m_name)}.calendar</field>
        <field name="model">{xml_escape(m_name)}</field>
        <field name="arch" type="xml">
            <calendar string="{xml_escape(m_desc)}"{cal_attrs}>
                <field name="{cal_title}"/>
            </calendar>
        </field>
    </record>
"""

    if model.get("enable_activity") and enable_chatter:
        view_modes_list.append("activity")
        act_title = xml_escape(rec_name if rec_name in fields_map else fields[0]["name"].strip())
        act_state_decl = '\n                <field name="state"/>' if "state" in fields_map else ""
        extra_views_xml += f"""
    <record id="view_{m_file}_activity" model="ir.ui.view">
        <field name="name">{xml_escape(m_name)}.activity</field>
        <field name="model">{xml_escape(m_name)}</field>
        <field name="arch" type="xml">
            <activity string="{xml_escape(m_desc)}">
                <field name="{act_title}"/>{act_state_decl}
                <templates>
                    <div t-name="activity-box">
                        <div class="flex-grow-1">
                            <field name="{act_title}" display="full" class="o_text_block o_text_bold"/>
                        </div>
                    </div>
                </templates>
            </activity>
        </field>
    </record>
"""

    measure_fields = [f for f in fields if f.get("type") in NUMERIC_FIELD_TYPES]
    dim_field = next((f for f in fields if f.get("type") in ("Selection", "Many2one", "Date", "Datetime")), None)
    if not dim_field and fields:
        dim_field = fields[0]

    if model.get("enable_pivot"):
        view_modes_list.append("pivot")
        p_row = (model.get("pivot_row_field") or "").strip() or (dim_field["name"].strip() if dim_field else "")
        p_col = (model.get("pivot_col_field") or "").strip()
        p_iv = (model.get("pivot_interval") or "").strip().lower()
        p_disp_qty = ' display_quantity="1"' if model.get("pivot_display_quantity") else ""
        p_measures_raw = (model.get("pivot_measure_fields") or "").strip()
        p_measures = (
            [x.strip() for x in p_measures_raw.split(",") if x.strip()]
            if p_measures_raw
            else [mf["name"].strip() for mf in measure_fields[:2]]
        )
        p_lines = []
        if p_row:
            iv_attr = f' interval="{p_iv}"' if (p_iv and (fields_map.get(p_row) or {}).get("type") in DATE_FIELD_TYPES) else ""
            p_lines.append(f'                <field name="{xml_escape(p_row)}"{iv_attr} type="row"/>')
        if p_col:
            iv_attr = f' interval="{p_iv}"' if (p_iv and (fields_map.get(p_col) or {}).get("type") in DATE_FIELD_TYPES) else ""
            p_lines.append(f'                <field name="{xml_escape(p_col)}"{iv_attr} type="col"/>')
        for pm in p_measures:
            p_lines.append(f'                <field name="{xml_escape(pm)}" type="measure"/>')
        extra_views_xml += f"""
    <record id="view_{m_file}_pivot" model="ir.ui.view">
        <field name="name">{xml_escape(m_name)}.pivot</field>
        <field name="model">{xml_escape(m_name)}</field>
        <field name="arch" type="xml">
            <pivot string="{xml_escape(m_desc)}" sample="1"{p_disp_qty}>
{chr(10).join(p_lines)}
            </pivot>
        </field>
    </record>
"""

    def _render_graph_arch(title: str, g_cfg: dict) -> str:
        g_type = (g_cfg.get("type") or "bar").strip().lower()
        g_iv = (g_cfg.get("interval") or "").strip().lower()
        g_row = (g_cfg.get("row_field") or "").strip() or (dim_field["name"].strip() if dim_field else "")
        g_col = (g_cfg.get("col_field") or "").strip()
        g_meas = (g_cfg.get("measure_field") or "").strip() or (measure_fields[0]["name"].strip() if measure_fields else "")
        stacked_attr = ""
        if g_type in ("bar", "line"):
            stacked_attr = ' stacked="1"' if g_cfg.get("stacked") else ' stacked="0"'
        g_lines = []
        if g_row:
            iv_attr = f' interval="{g_iv}"' if (g_iv and (fields_map.get(g_row) or {}).get("type") in DATE_FIELD_TYPES) else ""
            g_lines.append(f'                <field name="{xml_escape(g_row)}"{iv_attr} type="row"/>')
        if g_col and g_col != g_row:
            iv_attr = f' interval="{g_iv}"' if (g_iv and (fields_map.get(g_col) or {}).get("type") in DATE_FIELD_TYPES) else ""
            g_lines.append(f'                <field name="{xml_escape(g_col)}"{iv_attr} type="row"/>')
        if g_meas:
            g_lines.append(f'                <field name="{xml_escape(g_meas)}" type="measure"/>')
        return (
            f'            <graph string="{xml_escape(title)}" type="{xml_escape(g_type)}"{stacked_attr} sample="1">\n'
            + "\n".join(g_lines)
            + "\n            </graph>"
        )

    if model.get("enable_graph"):
        view_modes_list.append("graph")
        g_arch = _render_graph_arch(
            m_desc,
            {
                "type": model.get("graph_type") or "bar",
                "stacked": model.get("graph_stacked", False),
                "row_field": model.get("graph_row_field") or "",
                "col_field": model.get("graph_col_field") or "",
                "interval": model.get("graph_interval") or "",
                "measure_field": model.get("graph_measure_field") or "",
            },
        )
        extra_views_xml += f"""
    <record id="view_{m_file}_graph" model="ir.ui.view">
        <field name="name">{xml_escape(m_name)}.graph</field>
        <field name="model">{xml_escape(m_name)}</field>
        <field name="arch" type="xml">
{g_arch}
        </field>
    </record>
"""

    for eg_idx, eg in enumerate(model.get("extra_graphs") or [], start=1):
        eg_label = (eg.get("label") or f"{m_desc} ({(eg.get('type') or 'bar').upper()})").strip()
        eg_arch = _render_graph_arch(eg_label, eg)
        extra_views_xml += f"""
    <record id="view_{m_file}_graph_extra_{eg_idx}" model="ir.ui.view">
        <field name="name">{xml_escape(m_name)}.graph.extra.{eg_idx}</field>
        <field name="model">{xml_escape(m_name)}</field>
        <field name="arch" type="xml">
{eg_arch}
        </field>
    </record>
"""
        extra_actions_xml += f"""
    <record id="action_{m_file}_graph_extra_{eg_idx}" model="ir.actions.act_window">
        <field name="name">{xml_escape(eg_label)}</field>
        <field name="res_model">{xml_escape(m_name)}</field>
        <field name="view_mode">graph,pivot,{list_tag},form</field>
        <field name="view_id" ref="view_{m_file}_graph_extra_{eg_idx}"/>
        <field name="search_view_id" ref="view_{m_file}_search"/>
    </record>
"""

    view_modes = ",".join(view_modes_list)
    return f"""<?xml version="1.0" encoding="utf-8"?>
<odoo>
    <record id="view_{m_file}_list" model="ir.ui.view">
        <field name="name">{xml_escape(m_name)}.{list_tag}</field>
        <field name="model">{xml_escape(m_name)}</field>
        <field name="arch" type="xml">
            <{list_tag}{editable_attr}{list_decor_attr} sample="1" multi_edit="1">
{list_fields_xml}
            </{list_tag}>
        </field>
    </record>

    <record id="view_{m_file}_form" model="ir.ui.view">
        <field name="name">{xml_escape(m_name)}.form</field>
        <field name="model">{xml_escape(m_name)}</field>
        <field name="arch" type="xml">
            <form>
{header_xml}                <sheet>
{button_box_xml}{curr_form_xml}{avatar_xml}{title_xml}{group_xml}{notebook_xml}                </sheet>
{chatter_xml}            </form>
        </field>
    </record>
{extra_views_xml}
    <record id="view_{m_file}_search" model="ir.ui.view">
        <field name="name">{xml_escape(m_name)}.search</field>
        <field name="model">{xml_escape(m_name)}</field>
        <field name="arch" type="xml">
            <search>
{search_fields_xml}{quick_filters_xml}{groupby_xml}
            </search>
        </field>
    </record>

    <record id="action_{m_file}" model="ir.actions.act_window">
        <field name="name">{xml_escape(m_desc)}</field>
        <field name="res_model">{xml_escape(m_name)}</field>
        <field name="view_mode">{view_modes}</field>
        <field name="search_view_id" ref="view_{m_file}_search"/>
    </record>{extra_actions_xml}
</odoo>
"""


def _build_menu_xml(spec: dict) -> str:
    tech_name = spec["technical_name"].strip()
    root_name = (spec.get("root_menu_name") or spec.get("display_name") or tech_name).strip()
    root_grp_attr = ""
    if (spec.get("root_menu_groups") or "").strip():
        resolved_rg = _resolve_groups_attr(spec, spec["root_menu_groups"])
        if resolved_rg:
            root_grp_attr = f' groups="{xml_escape(resolved_rg)}"'

    submenus = []
    has_own = any(_get_model_mode(m) != "inherit" for m in spec.get("models", []))
    if _has_dashboard(spec, has_own):
        dash = spec.get("dashboard") or {}
        d_label = (dash.get("menu_name") or dash.get("title") or "Dashboard Tổng quan").strip()
        submenus.append(
            f'    <menuitem id="menu_{tech_name}_dashboard" name="{xml_escape(d_label)}" '
            f'parent="menu_{tech_name}_root" action="action_{tech_name}_dashboard" sequence="5"/>'
        )
    idx = 0
    for m in spec.get("models", []):
        if _get_model_mode(m) == "inherit":
            continue
        idx += 1
        m_name = m["name"].strip()
        m_file = _to_file_name(m_name)
        menu_name = (m.get("menu_name") or m.get("description") or m_name).strip()
        m_grp_attr = ""
        if (m.get("menu_groups") or "").strip():
            resolved_mg = _resolve_groups_attr(spec, m["menu_groups"])
            if resolved_mg:
                m_grp_attr = f' groups="{xml_escape(resolved_mg)}"'
        submenus.append(
            f'    <menuitem id="menu_{tech_name}_{m_file}" name="{xml_escape(menu_name)}" '
            f'parent="menu_{tech_name}_root" action="action_{m_file}" sequence="{idx * 10}"{m_grp_attr}/>'
        )
        if _get_model_mode(m) == "new":
            for eg_idx, eg in enumerate(m.get("extra_graphs") or [], start=1):
                eg_label = (eg.get("label") or f"{menu_name} ({(eg.get('type') or 'bar').upper()})").strip()
                submenus.append(
                    f'    <menuitem id="menu_{tech_name}_{m_file}_graph_{eg_idx}" name="{xml_escape(eg_label)}" '
                    f'parent="menu_{tech_name}_root" action="action_{m_file}_graph_extra_{eg_idx}" '
                    f'sequence="{idx * 10 + eg_idx}"{m_grp_attr}/>'
                )

    return f"""<?xml version="1.0" encoding="utf-8"?>
<odoo>
    <menuitem id="menu_{tech_name}_root" name="{xml_escape(root_name)}" sequence="10"{root_grp_attr}/>
{chr(10).join(submenus)}
</odoo>
"""


def _build_dashboard_action_xml(spec: dict) -> str:
    tech_name = spec["technical_name"].strip()
    dash = spec.get("dashboard") or {}
    title = (dash.get("title") or dash.get("menu_name") or f"Dashboard {spec.get('display_name') or tech_name}").strip()
    return f"""<?xml version="1.0" encoding="utf-8"?>
<odoo>
    <record id="action_{xml_escape(tech_name)}_dashboard" model="ir.actions.client">
        <field name="name">{xml_escape(title)}</field>
        <field name="tag">{xml_escape(tech_name)}.dashboard</field>
    </record>
</odoo>
"""


def _build_dashboard_css() -> str:
    return """.oms_dashboard {
    height: 100%;
    overflow-y: auto;
    padding: 18px 22px 36px;
    background: #f6f7fb;
    color: #212529;
}
.oms_dash_header {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 16px;
}
.oms_dash_title {
    margin: 0;
    font-size: 20px;
    font-weight: 700;
    color: #714b67;
}
.oms_dash_subtitle {
    font-size: 12px;
    color: #6c757d;
}
.oms_dash_filters {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
}
.oms_dash_filters input[type="date"] {
    padding: 5px 8px;
    border: 1px solid #ced4da;
    border-radius: 6px;
    font-size: 12.5px;
    background: #fff;
}
.oms_kpi_grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
    gap: 14px;
    margin-bottom: 18px;
}
.oms_kpi_card {
    background: #fff;
    border: 1px solid #e5e7eb;
    border-left: 4px solid #714b67;
    border-radius: 10px;
    padding: 14px 16px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    cursor: pointer;
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.04);
    transition: transform 0.12s ease, box-shadow 0.12s ease;
}
.oms_kpi_card:hover {
    transform: translateY(-2px);
    box-shadow: 0 6px 16px rgba(113, 75, 103, 0.12);
}
.oms_kpi_primary { border-left-color: #714b67; }
.oms_kpi_teal { border-left-color: #017e84; }
.oms_kpi_success { border-left-color: #198754; }
.oms_kpi_warning { border-left-color: #d97706; }
.oms_kpi_danger { border-left-color: #dc3545; }
.oms_kpi_info { border-left-color: #0d6efd; }
.oms_kpi_label {
    font-size: 12px;
    font-weight: 600;
    color: #6c757d;
    margin-bottom: 4px;
}
.oms_kpi_value {
    font-size: 24px;
    font-weight: 700;
    color: #212529;
    line-height: 1.15;
}
.oms_kpi_icon {
    width: 40px;
    height: 40px;
    border-radius: 10px;
    background: #f3ebf1;
    color: #714b67;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 18px;
}
.oms_charts_grid {
    display: grid;
    grid-template-columns: repeat(12, 1fr);
    gap: 14px;
    margin-bottom: 18px;
}
.oms_chart_card {
    background: #fff;
    border: 1px solid #e5e7eb;
    border-radius: 10px;
    padding: 14px 16px;
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.04);
    min-width: 0;
}
.oms_col_6 { grid-column: span 6; }
.oms_col_12 { grid-column: span 12; }
.oms_chart_head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 10px;
}
.oms_chart_title {
    margin: 0;
    font-size: 14px;
    font-weight: 700;
    color: #2c2f36;
}
.oms_chart_actions {
    display: flex;
    align-items: center;
    gap: 6px;
}
.oms_chart_select {
    padding: 3px 6px;
    font-size: 11.5px;
    border: 1px solid #ced4da;
    border-radius: 5px;
    background: #fff;
}
.oms_chart_canvas_wrap {
    position: relative;
    height: 280px;
    width: 100%;
}
.oms_chart_empty {
    position: absolute;
    inset: 0;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 12.5px;
    color: #868e96;
}
.oms_timeline_card {
    background: #fff;
    border: 1px solid #e5e7eb;
    border-radius: 10px;
    padding: 14px 16px;
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.04);
}
.oms_tl_table {
    width: 100%;
    border-collapse: collapse;
    font-size: 12.5px;
}
.oms_tl_table th, .oms_tl_table td {
    padding: 8px 10px;
    border-bottom: 1px solid #edf0f2;
    vertical-align: middle;
}
.oms_tl_table tr.oms_tl_row {
    cursor: pointer;
}
.oms_tl_table tr.oms_tl_row:hover {
    background: #f8f5f7;
}
.oms_tl_track {
    position: relative;
    height: 12px;
    background: #eceef2;
    border-radius: 999px;
    min-width: 180px;
    overflow: hidden;
}
.oms_tl_bar {
    position: absolute;
    top: 0;
    bottom: 0;
    border-radius: 999px;
    background: #017e84;
}
.oms_tl_bar_done { background: #198754; }
.oms_tl_bar_overdue { background: #dc3545; }
.oms_tl_bar_planned { background: #714b67; }
.oms_tl_badge {
    display: inline-block;
    padding: 2px 8px;
    border-radius: 999px;
    font-size: 11px;
    font-weight: 600;
    background: #f1f3f5;
    color: #495057;
}
@media (max-width: 900px) {
    .oms_col_6 { grid-column: span 12; }
}
"""


def _build_dashboard_xml(spec: dict) -> str:
    tech_name = spec["technical_name"].strip()
    tpl_name = f"{tech_name}.Dashboard"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<templates xml:space="preserve">
    <t t-name="{xml_escape(tpl_name)}">
        <div class="o_action oms_dashboard">
            <div class="oms_dash_header">
                <div>
                    <h2 class="oms_dash_title"><t t-esc="state.title"/></h2>
                    <div class="oms_dash_subtitle">Cập nhật: <t t-esc="state.lastUpdated || '...'"/></div>
                </div>
                <div class="oms_dash_filters">
                    <t t-if="state.hasDateFilter">
                        <span class="oms_dash_subtitle">Từ:</span>
                        <input type="date" t-model="state.dateFrom" t-on-change="onRefresh"/>
                        <span class="oms_dash_subtitle">Đến:</span>
                        <input type="date" t-model="state.dateTo" t-on-change="onRefresh"/>
                    </t>
                    <button type="button" class="btn btn-primary btn-sm" t-on-click="onRefresh">
                        <i class="fa fa-refresh me-1"/>Làm mới
                    </button>
                </div>
            </div>

            <div class="oms_kpi_grid" t-if="state.kpis.length">
                <t t-foreach="state.kpis" t-as="kpi" t-key="kpi.idx">
                    <div t-att-class="'oms_kpi_card oms_kpi_' + (kpi.color || 'primary')"
                         t-on-click="() => this.openKpi(kpi)">
                        <div>
                            <div class="oms_kpi_label"><t t-esc="kpi.label"/></div>
                            <div class="oms_kpi_value"><t t-esc="kpi.displayValue"/></div>
                        </div>
                        <div class="oms_kpi_icon">
                            <i t-att-class="'fa ' + (kpi.icon || 'fa-bar-chart')"/>
                        </div>
                    </div>
                </t>
            </div>

            <div class="oms_charts_grid" t-ref="chartsGrid" t-if="state.charts.length">
                <t t-foreach="state.charts" t-as="ch" t-key="ch.idx">
                    <div t-att-class="'oms_chart_card oms_col_' + (ch.col_span === 12 ? '12' : '6')">
                        <div class="oms_chart_head">
                            <h3 class="oms_chart_title"><t t-esc="ch.title"/></h3>
                            <div class="oms_chart_actions">
                                <select t-if="ch.switchable"
                                        class="oms_chart_select"
                                        t-on-change="(ev) => this.onChangeChartType(ch.idx, ev)">
                                    <option value="bar" t-att-selected="ch.activeType === 'bar'">Cột (Bar)</option>
                                    <option value="horizontal_bar" t-att-selected="ch.activeType === 'horizontal_bar'">Cột ngang</option>
                                    <option value="line" t-att-selected="ch.activeType === 'line'">Đường (Line)</option>
                                    <option value="area" t-att-selected="ch.activeType === 'area'">Miền (Area)</option>
                                    <option value="pie" t-att-selected="ch.activeType === 'pie'">Tròn (Pie)</option>
                                    <option value="doughnut" t-att-selected="ch.activeType === 'doughnut'">Vành khuyên</option>
                                    <option value="polarArea" t-att-selected="ch.activeType === 'polarArea'">Cực (Polar)</option>
                                    <option value="radar" t-att-selected="ch.activeType === 'radar'">Radar</option>
                                </select>
                                <button type="button" class="btn btn-light btn-sm" title="Mở danh sách"
                                        t-on-click="() => this.openChartModel(ch)">
                                    <i class="fa fa-external-link"/>
                                </button>
                            </div>
                        </div>
                        <div class="oms_chart_canvas_wrap">
                            <canvas t-att-data-chart-idx="ch.idx"/>
                            <div t-if="!ch.hasData" class="oms_chart_empty">Chưa có dữ liệu</div>
                        </div>
                    </div>
                </t>
            </div>

            <div class="oms_timeline_card" t-if="state.timelineEnabled">
                <div class="oms_chart_head">
                    <h3 class="oms_chart_title"><t t-esc="state.timelineTitle"/></h3>
                    <span class="oms_dash_subtitle"><t t-esc="state.timelineRows.length"/> mốc</span>
                </div>
                <div class="table-responsive" t-if="state.timelineRows.length">
                    <table class="oms_tl_table">
                        <thead>
                            <tr>
                                <th>Tên mốc</th>
                                <th t-if="state.timelineHasState">Trạng thái</th>
                                <th>Thời gian</th>
                                <th t-if="state.timelineHasProgress">Tiến độ</th>
                                <th>Lộ trình</th>
                            </tr>
                        </thead>
                        <tbody>
                            <t t-foreach="state.timelineRows" t-as="row" t-key="row.id">
                                <tr class="oms_tl_row" t-on-click="() => this.openTimelineRecord(row)">
                                    <td><strong><t t-esc="row.name"/></strong></td>
                                    <td t-if="state.timelineHasState">
                                        <span class="oms_tl_badge"><t t-esc="row.stateLabel"/></span>
                                    </td>
                                    <td><t t-esc="row.dateStart"/> → <t t-esc="row.dateStop"/></td>
                                    <td t-if="state.timelineHasProgress"><t t-esc="row.progress"/>%</td>
                                    <td>
                                        <div class="oms_tl_track">
                                            <div t-att-class="'oms_tl_bar ' + row.barClass"
                                                 t-att-style="'left:' + row.leftPct + '%;width:' + row.widthPct + '%;'"/>
                                        </div>
                                    </td>
                                </tr>
                            </t>
                        </tbody>
                    </table>
                </div>
                <div t-else="" class="oms_dash_subtitle">Chưa có dữ liệu mốc tiến độ.</div>
            </div>
        </div>
    </t>
</templates>
"""


def _build_dashboard_js(spec: dict, odoo_target: str = "18.0") -> str:
    tech_name = spec["technical_name"].strip()
    cls_name = f"{_to_class_name(tech_name)}Dashboard"
    dash = spec.get("dashboard") or {}
    list_view_type = "list" if odoo_target == "18.0" else "tree"

    models_fields: dict[str, dict[str, dict]] = {}
    selection_labels: dict[str, dict[str, dict[str, str]]] = {}
    for m in spec.get("models") or []:
        if _get_model_mode(m) != "new":
            continue
        mn = (m.get("name") or "").strip()
        if not mn:
            continue
        models_fields[mn] = {}
        selection_labels[mn] = {}
        for f in m.get("fields") or []:
            fn = (f.get("name") or "").strip()
            if not fn:
                continue
            models_fields[mn][fn] = {
                "type": f.get("type") or "Char",
                "string": (f.get("string") or fn).strip(),
            }
            if f.get("type") == "Selection":
                selection_labels[mn][fn] = {k: lbl for k, lbl in _parse_selection_options(f.get("options", ""))}

    def _safe_domain_list(raw_dom: str) -> list:
        txt = (raw_dom or "").strip()
        if not txt:
            return []
        try:
            val = ast.literal_eval(txt)
            return val if isinstance(val, list) else []
        except Exception:
            return []

    kpis_cfg = []
    for idx, k in enumerate(dash.get("kpis") or []):
        kpis_cfg.append({
            "idx": idx,
            "label": (k.get("label") or f"KPI #{idx + 1}").strip(),
            "model": (k.get("model") or "").strip(),
            "aggregate": (k.get("aggregate") or "count").strip().lower(),
            "field": (k.get("field") or "").strip(),
            "domain": _safe_domain_list(k.get("domain") or ""),
            "color": (k.get("color") or "primary").strip(),
            "icon": (k.get("icon") or "fa-bar-chart").strip(),
            "date_field": (k.get("date_field") or "").strip(),
        })

    charts_cfg = []
    has_date_filter = False
    for idx, ch in enumerate(dash.get("charts") or []):
        cm = (ch.get("model") or "").strip()
        ct = (ch.get("type") or "bar").strip()
        gb = (ch.get("group_by") or "").strip()
        cf = (ch.get("col_field") or "").strip()
        iv = (ch.get("interval") or "").strip().lower()
        mf = (ch.get("measure_field") or "").strip()
        mf2 = (ch.get("measure_field_2") or "").strip()
        xf = (ch.get("x_field") or gb).strip()
        yf = (ch.get("y_field") or mf).strip()
        agg = (ch.get("aggregate") or ("sum" if mf else "count")).strip().lower()
        f_meta = models_fields.get(cm) or {}
        gb_type = (f_meta.get(gb) or {}).get("type") or "Char"
        cf_type = (f_meta.get(cf) or {}).get("type") or "Char"
        date_field = (ch.get("date_field") or (gb if gb_type in DATE_FIELD_TYPES else "")).strip()
        if date_field:
            has_date_filter = True
        charts_cfg.append({
            "idx": idx,
            "title": (ch.get("title") or f"Biểu đồ #{idx + 1}").strip(),
            "model": cm,
            "type": ct,
            "group_by": gb,
            "group_by_type": gb_type,
            "col_field": cf,
            "col_field_type": cf_type,
            "interval": iv if gb_type in DATE_FIELD_TYPES else "",
            "measure_field": mf,
            "measure_label": (f_meta.get(mf) or {}).get("string") or mf or "Số lượng",
            "measure_field_2": mf2,
            "measure_label_2": (f_meta.get(mf2) or {}).get("string") or mf2,
            "x_field": xf,
            "x_label": (f_meta.get(xf) or {}).get("string") or xf,
            "y_field": yf,
            "y_label": (f_meta.get(yf) or {}).get("string") or yf,
            "aggregate": agg,
            "col_span": 12 if str(ch.get("col_span") or 6) == "12" else 6,
            "date_field": date_field,
            "switchable": ct not in ("stacked_bar", "scatter", "mixed"),
        })

    tl_raw = dash.get("timeline") or {}
    tl_enabled = bool(tl_raw.get("enabled"))
    tl_model = (tl_raw.get("model") or "").strip()
    tl_start = (tl_raw.get("date_start") or "").strip()
    tl_stop = (tl_raw.get("date_stop") or "").strip()
    tl_prog = (tl_raw.get("progress_field") or "").strip()
    tl_state = (tl_raw.get("state_field") or "").strip()
    if tl_enabled and (tl_start or tl_stop):
        has_date_filter = True

    config_obj = {
        "title": (dash.get("title") or dash.get("menu_name") or f"Dashboard {spec.get('display_name') or tech_name}").strip(),
        "listViewType": list_view_type,
        "hasDateFilter": has_date_filter,
        "kpis": kpis_cfg,
        "charts": charts_cfg,
        "timeline": {
            "enabled": tl_enabled,
            "title": (tl_raw.get("title") or "Lộ trình Mốc tiến độ").strip(),
            "model": tl_model,
            "date_start": tl_start,
            "date_stop": tl_stop,
            "progress_field": tl_prog,
            "state_field": tl_state,
        },
        "selectionLabels": selection_labels,
    }
    config_json = json.dumps(config_obj, ensure_ascii=False, indent=2)

    if odoo_target == "18.0":
        asset_import = 'import { loadBundle } from "@web/core/assets";'
        asset_load = '            await loadBundle("web.chartjs_lib");'
    else:
        asset_import = 'import { loadJS } from "@web/core/assets";'
        asset_load = '            await loadJS("/web/static/lib/Chart/Chart.js");'

    return f"""/** @odoo-module **/

import {{ Component, useState, useRef, onWillStart, onMounted, onWillUnmount }} from "@odoo/owl";
import {{ registry }} from "@web/core/registry";
import {{ useService }} from "@web/core/utils/hooks";
import {{ standardActionServiceProps }} from "@web/webclient/actions/action_service";
{asset_import}

const DASHBOARD_CONFIG = {config_json};

const PALETTE = [
    "#714b67", "#017e84", "#e07a5f", "#3d405b", "#81b29a",
    "#f2cc8f", "#457b9d", "#c06c84", "#6c5ce7", "#00b894",
];

function hexToRgba(hex, alpha) {{
    const h = hex.replace("#", "");
    const r = parseInt(h.substring(0, 2), 16);
    const g = parseInt(h.substring(2, 4), 16);
    const b = parseInt(h.substring(4, 6), 16);
    return `rgba(${{r}}, ${{g}}, ${{b}}, ${{alpha}})`;
}}

function formatNumber(val) {{
    if (val === null || val === undefined || isNaN(Number(val))) return "0";
    const num = Number(val);
    if (Math.abs(num) >= 1000000000) return (num / 1000000000).toFixed(2) + "B";
    if (Math.abs(num) >= 1000000) return (num / 1000000).toFixed(2) + "M";
    if (Math.abs(num) >= 1000 && Number.isInteger(num)) return num.toLocaleString("vi-VN");
    return Number.isInteger(num) ? String(num) : num.toFixed(1);
}}

function formatGroupLabel(model, fieldName, rawVal) {{
    if (rawVal === false || rawVal === null || rawVal === undefined) return "(Trống)";
    if (Array.isArray(rawVal)) return rawVal[1] || String(rawVal[0]);
    const selMap = (DASHBOARD_CONFIG.selectionLabels[model] || {{}})[fieldName];
    if (selMap && selMap[String(rawVal)]) return selMap[String(rawVal)];
    return String(rawVal);
}}

export class {cls_name} extends Component {{
    static template = "{tech_name}.Dashboard";
    static props = {{ ...standardActionServiceProps }};

    setup() {{
        this.orm = useService("orm");
        this.action = useService("action");
        this.chartsGridRef = useRef("chartsGrid");
        this.chartInstances = {{}};
        this.rawChartData = {{}};
        this.state = useState({{
            title: DASHBOARD_CONFIG.title,
            hasDateFilter: DASHBOARD_CONFIG.hasDateFilter,
            dateFrom: "",
            dateTo: "",
            lastUpdated: "",
            kpis: DASHBOARD_CONFIG.kpis.map((k) => ({{ ...k, displayValue: "..." }})),
            charts: DASHBOARD_CONFIG.charts.map((c) => ({{ ...c, activeType: c.type, hasData: true }})),
            timelineEnabled: DASHBOARD_CONFIG.timeline.enabled,
            timelineTitle: DASHBOARD_CONFIG.timeline.title,
            timelineHasState: Boolean(DASHBOARD_CONFIG.timeline.state_field),
            timelineHasProgress: Boolean(DASHBOARD_CONFIG.timeline.progress_field),
            timelineRows: [],
        }});

        onWillStart(async () => {{
{asset_load}
            await this.loadAllData();
        }});

        onMounted(() => {{
            this.renderAllCharts();
        }});

        onWillUnmount(() => {{
            this.destroyAllCharts();
        }});
    }}

    buildDateDomain(baseDomain, dateField) {{
        const dom = [...(baseDomain || [])];
        if (!dateField) return dom;
        if (this.state.dateFrom) dom.push([dateField, ">=", this.state.dateFrom]);
        if (this.state.dateTo) dom.push([dateField, "<=", this.state.dateTo]);
        return dom;
    }}

    async loadAllData() {{
        const kpiTasks = this.state.kpis.map((kpi) => this.loadKpi(kpi));
        const chartTasks = this.state.charts.map((ch) => this.loadChart(ch));
        const tasks = [...kpiTasks, ...chartTasks];
        if (this.state.timelineEnabled) {{
            tasks.push(this.loadTimeline());
        }}
        await Promise.all(tasks);
        const now = new Date();
        this.state.lastUpdated = now.toLocaleTimeString("vi-VN");
    }}

    async loadKpi(kpi) {{
        const dom = this.buildDateDomain(kpi.domain, kpi.date_field);
        try {{
            if (kpi.aggregate === "count") {{
                const cnt = await this.orm.searchCount(kpi.model, dom);
                kpi.displayValue = formatNumber(cnt);
            }} else {{
                const aggSpec = `val:${{kpi.aggregate}}(${{kpi.field}})`;
                const rows = await this.orm.readGroup(kpi.model, dom, [aggSpec], [], {{ lazy: false }});
                const val = rows.length ? (rows[0].val || 0) : 0;
                kpi.displayValue = formatNumber(val);
            }}
        }} catch (_err) {{
            kpi.displayValue = "—";
        }}
    }}

    async loadChart(ch) {{
        const dom = this.buildDateDomain([], ch.date_field);
        try {{
            if (ch.type === "scatter") {{
                const recs = await this.orm.searchRead(ch.model, dom, ["display_name", ch.x_field, ch.y_field], {{ limit: 200 }});
                this.rawChartData[ch.idx] = {{ kind: "scatter", recs }};
                ch.hasData = recs.length > 0;
            }} else if (ch.type === "stacked_bar") {{
                const gb1 = ch.interval ? `${{ch.group_by}}:${{ch.interval}}` : ch.group_by;
                const gb2 = ch.col_field;
                const valField = ch.measure_field && ch.aggregate !== "count"
                    ? `val:${{ch.aggregate}}(${{ch.measure_field}})`
                    : null;
                const readFields = valField ? [valField] : [];
                const rows = await this.orm.readGroup(ch.model, dom, readFields, [gb1, gb2], {{ lazy: false }});
                this.rawChartData[ch.idx] = {{ kind: "stacked", rows, gb1, gb2, hasVal: Boolean(valField) }};
                ch.hasData = rows.length > 0;
            }} else if (ch.type === "mixed") {{
                const gb1 = ch.interval ? `${{ch.group_by}}:${{ch.interval}}` : ch.group_by;
                const rows = await this.orm.readGroup(
                    ch.model,
                    dom,
                    [`v1:sum(${{ch.measure_field}})`, `v2:avg(${{ch.measure_field_2}})`],
                    [gb1],
                    {{ lazy: false }}
                );
                this.rawChartData[ch.idx] = {{ kind: "mixed", rows, gb1 }};
                ch.hasData = rows.length > 0;
            }} else {{
                const gb1 = ch.interval ? `${{ch.group_by}}:${{ch.interval}}` : ch.group_by;
                const valField = ch.measure_field && ch.aggregate !== "count"
                    ? `val:${{ch.aggregate}}(${{ch.measure_field}})`
                    : null;
                const readFields = valField ? [valField] : [];
                const rows = await this.orm.readGroup(ch.model, dom, readFields, [gb1], {{ lazy: false }});
                this.rawChartData[ch.idx] = {{ kind: "single", rows, gb1, hasVal: Boolean(valField) }};
                ch.hasData = rows.length > 0;
            }}
        }} catch (_err) {{
            this.rawChartData[ch.idx] = {{ kind: "single", rows: [], gb1: ch.group_by, hasVal: false }};
            ch.hasData = false;
        }}
    }}

    async loadTimeline() {{
        const tl = DASHBOARD_CONFIG.timeline;
        const fields = ["display_name", tl.date_start, tl.date_stop];
        if (tl.state_field) fields.push(tl.state_field);
        if (tl.progress_field) fields.push(tl.progress_field);
        const dom = this.buildDateDomain([[tl.date_start, "!=", false], [tl.date_stop, "!=", false]], tl.date_stop);
        try {{
            const recs = await this.orm.searchRead(tl.model, dom, fields, {{ limit: 50, order: `${{tl.date_start}} asc` }});
            if (!recs.length) {{
                this.state.timelineRows = [];
                return;
            }}
            const parsed = recs.map((r) => ({{
                r,
                sMs: new Date(r[tl.date_start]).getTime(),
                eMs: new Date(r[tl.date_stop]).getTime(),
            }}));
            const minMs = Math.min(...parsed.map((p) => p.sMs));
            const maxMs = Math.max(...parsed.map((p) => p.eMs));
            const span = Math.max(maxMs - minMs, 86400000);
            this.state.timelineRows = parsed.map(({{ r, sMs, eMs }}) => {{
                const stVal = tl.state_field ? r[tl.state_field] : "";
                const stKey = String(stVal || "").toLowerCase();
                let barClass = "oms_tl_bar_planned";
                if (["done", "approved", "confirmed", "paid", "completed"].includes(stKey)) barClass = "oms_tl_bar_done";
                else if (["overdue", "cancel", "cancelled", "rejected", "late"].includes(stKey)) barClass = "oms_tl_bar_overdue";
                const leftPct = Math.max(0, Math.min(96, ((sMs - minMs) / span) * 100));
                const widthPct = Math.max(4, Math.min(100 - leftPct, ((Math.max(eMs, sMs) - sMs) / span) * 100));
                return {{
                    id: r.id,
                    name: r.display_name,
                    dateStart: String(r[tl.date_start]).slice(0, 10),
                    dateStop: String(r[tl.date_stop]).slice(0, 10),
                    stateLabel: tl.state_field ? formatGroupLabel(tl.model, tl.state_field, stVal) : "",
                    progress: tl.progress_field ? Math.round(Number(r[tl.progress_field] || 0)) : 0,
                    barClass,
                    leftPct: leftPct.toFixed(1),
                    widthPct: widthPct.toFixed(1),
                }};
            }});
        }} catch (_err) {{
            this.state.timelineRows = [];
        }}
    }}

    destroyAllCharts() {{
        Object.values(this.chartInstances).forEach((inst) => {{
            try {{ inst.destroy(); }} catch (_e) {{}}
        }});
        this.chartInstances = {{}};
    }}

    renderAllCharts() {{
        this.state.charts.forEach((ch) => this.renderChart(ch.idx));
    }}

    renderChart(idx) {{
        const ChartLib = window.Chart;
        const gridEl = this.chartsGridRef.el;
        if (!ChartLib || !gridEl) return;
        const canvas = gridEl.querySelector(`canvas[data-chart-idx="${{idx}}"]`);
        if (!canvas) return;
        if (this.chartInstances[idx]) {{
            this.chartInstances[idx].destroy();
            delete this.chartInstances[idx];
        }}
        const ch = this.state.charts[idx];
        const raw = this.rawChartData[idx];
        if (!ch || !raw || !ch.hasData) return;

        let config = null;
        if (raw.kind === "scatter") {{
            const points = raw.recs.map((r) => ({{
                x: Number(r[ch.x_field] || 0),
                y: Number(r[ch.y_field] || 0),
                label: r.display_name,
            }}));
            config = {{
                type: "scatter",
                data: {{
                    datasets: [{{
                        label: `${{ch.x_label}} vs ${{ch.y_label}}`,
                        data: points,
                        backgroundColor: hexToRgba(PALETTE[0], 0.72),
                        borderColor: PALETTE[0],
                        pointRadius: 5,
                    }}],
                }},
                options: {{
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {{
                        tooltip: {{
                            callbacks: {{
                                label: (ctx) => `${{ctx.raw.label || ""}}: (${{ctx.raw.x}}, ${{ctx.raw.y}})`,
                            }},
                        }},
                    }},
                    scales: {{
                        x: {{ title: {{ display: true, text: ch.x_label }} }},
                        y: {{ title: {{ display: true, text: ch.y_label }} }},
                    }},
                }},
            }};
        }} else if (raw.kind === "stacked") {{
            const xLabels = [];
            const sLabels = [];
            const bucket = {{}};
            raw.rows.forEach((r) => {{
                const xk = formatGroupLabel(ch.model, ch.group_by, r[raw.gb1]);
                const sk = formatGroupLabel(ch.model, ch.col_field, r[raw.gb2]);
                if (!xLabels.includes(xk)) xLabels.push(xk);
                if (!sLabels.includes(sk)) sLabels.push(sk);
                bucket[`${{xk}}__${{sk}}`] = Number(raw.hasVal ? (r.val || 0) : (r.__count || 0));
            }});
            config = {{
                type: "bar",
                data: {{
                    labels: xLabels,
                    datasets: sLabels.map((sk, sIdx) => ({{
                        label: sk,
                        data: xLabels.map((xk) => bucket[`${{xk}}__${{sk}}`] || 0),
                        backgroundColor: PALETTE[sIdx % PALETTE.length],
                        borderRadius: 4,
                    }})),
                }},
                options: {{
                    responsive: true,
                    maintainAspectRatio: false,
                    scales: {{ x: {{ stacked: true }}, y: {{ stacked: true, beginAtZero: true }} }},
                }},
            }};
        }} else if (raw.kind === "mixed") {{
            const labels = raw.rows.map((r) => formatGroupLabel(ch.model, ch.group_by, r[raw.gb1]));
            const d1 = raw.rows.map((r) => Number(r.v1 || 0));
            const d2 = raw.rows.map((r) => Number(r.v2 || 0));
            config = {{
                type: "bar",
                data: {{
                    labels,
                    datasets: [
                        {{
                            type: "bar",
                            label: ch.measure_label,
                            data: d1,
                            backgroundColor: hexToRgba(PALETTE[0], 0.8),
                            borderRadius: 4,
                            yAxisID: "y",
                        }},
                        {{
                            type: "line",
                            label: `${{ch.measure_label_2}} (TB)`,
                            data: d2,
                            borderColor: PALETTE[1],
                            backgroundColor: hexToRgba(PALETTE[1], 0.15),
                            tension: 0.35,
                            fill: false,
                            yAxisID: "y1",
                        }},
                    ],
                }},
                options: {{
                    responsive: true,
                    maintainAspectRatio: false,
                    scales: {{
                        y: {{ type: "linear", display: true, position: "left", beginAtZero: true }},
                        y1: {{ type: "linear", display: true, position: "right", beginAtZero: true, grid: {{ drawOnChartArea: false }} }},
                    }},
                }},
            }};
        }} else {{
            const labels = raw.rows.map((r) => formatGroupLabel(ch.model, ch.group_by, r[raw.gb1]));
            const values = raw.rows.map((r) => Number(raw.hasVal ? (r.val || 0) : (r.__count || 0)));
            const colors = labels.map((_, i) => PALETTE[i % PALETTE.length]);
            const t = ch.activeType;
            const isMultiColor = ["pie", "doughnut", "polarArea", "bar", "horizontal_bar"].includes(t);
            const chartJsType = t === "horizontal_bar" ? "bar" : (t === "area" ? "line" : t);
            const ds = {{
                label: ch.measure_label,
                data: values,
                backgroundColor: isMultiColor ? colors : hexToRgba(PALETTE[idx % PALETTE.length], 0.25),
                borderColor: isMultiColor ? "#ffffff" : PALETTE[idx % PALETTE.length],
                borderWidth: t === "pie" || t === "doughnut" ? 2 : 2,
            }};
            if (t === "line") {{
                ds.tension = 0.3;
                ds.fill = false;
            }} else if (t === "area") {{
                ds.tension = 0.35;
                ds.fill = true;
            }} else if (t === "radar") {{
                ds.fill = true;
                ds.backgroundColor = hexToRgba(PALETTE[1], 0.25);
                ds.borderColor = PALETTE[1];
            }} else if (t === "bar" || t === "horizontal_bar") {{
                ds.borderRadius = 4;
                ds.borderColor = colors;
                ds.borderWidth = 0;
            }}
            const opts = {{
                responsive: true,
                maintainAspectRatio: false,
                plugins: {{ legend: {{ display: ["pie", "doughnut", "polarArea", "radar"].includes(t) }} }},
            }};
            if (t === "horizontal_bar") {{
                opts.indexAxis = "y";
                opts.scales = {{ x: {{ beginAtZero: true }} }};
            }} else if (t === "bar" || t === "line" || t === "area") {{
                opts.scales = {{ y: {{ beginAtZero: true }} }};
            }} else if (t === "doughnut") {{
                opts.cutout = "58%";
            }}
            config = {{ type: chartJsType, data: {{ labels, datasets: [ds] }}, options: opts }};
        }}
        config = this.adaptConfigForChartV2(ChartLib, config);
        this.chartInstances[idx] = new ChartLib(canvas, config);
    }}

    adaptConfigForChartV2(ChartLib, config) {{
        const verStr = String((ChartLib && ChartLib.version) || "4.0.0");
        const major = parseInt(verStr.split(".")[0], 10);
        if (!major || major >= 3) return config;
        const opts = config.options || {{}};
        const outOpts = {{ ...opts }};
        if (config.type === "bar" && outOpts.indexAxis === "y") {{
            config.type = "horizontalBar";
            delete outOpts.indexAxis;
        }}
        if (outOpts.plugins) {{
            if (outOpts.plugins.legend) outOpts.legend = outOpts.plugins.legend;
            if (outOpts.plugins.tooltip && outOpts.plugins.tooltip.callbacks && outOpts.plugins.tooltip.callbacks.label) {{
                const v4Cb = outOpts.plugins.tooltip.callbacks.label;
                outOpts.tooltips = {{
                    callbacks: {{
                        label: (item, data) => {{
                            const ds = (data.datasets || [])[item.datasetIndex] || {{}};
                            const raw = (ds.data || [])[item.index] || item;
                            return v4Cb({{ raw }});
                        }},
                    }},
                }};
            }}
            delete outOpts.plugins;
        }}
        if (outOpts.cutout) {{
            outOpts.cutoutPercentage = parseInt(String(outOpts.cutout), 10) || 58;
            delete outOpts.cutout;
        }}
        if (outOpts.scales) {{
            const xAxes = [];
            const yAxes = [];
            Object.entries(outOpts.scales).forEach(([k, sc]) => {{
                const axis = {{}};
                if (k !== "x" && k !== "y") axis.id = k;
                if (sc.stacked) axis.stacked = true;
                if (sc.position) axis.position = sc.position;
                if (sc.beginAtZero) axis.ticks = {{ beginAtZero: true }};
                if (sc.title && sc.title.display) axis.scaleLabel = {{ display: true, labelString: sc.title.text }};
                if (sc.grid && sc.grid.drawOnChartArea === false) axis.gridLines = {{ drawOnChartArea: false }};
                if (k.startsWith("x")) xAxes.push(axis);
                else yAxes.push(axis);
            }});
            outOpts.scales = {{}};
            if (xAxes.length) outOpts.scales.xAxes = xAxes;
            if (yAxes.length) outOpts.scales.yAxes = yAxes;
        }}
        config.options = outOpts;
        return config;
    }}

    onChangeChartType(idx, ev) {{
        const ch = this.state.charts[idx];
        if (!ch) return;
        ch.activeType = ev.target.value;
        this.renderChart(idx);
    }}

    async onRefresh() {{
        await this.loadAllData();
        this.renderAllCharts();
    }}

    openKpi(kpi) {{
        this.action.doAction({{
            type: "ir.actions.act_window",
            name: kpi.label,
            res_model: kpi.model,
            view_mode: `${{DASHBOARD_CONFIG.listViewType}},form`,
            views: [[false, DASHBOARD_CONFIG.listViewType], [false, "form"]],
            domain: this.buildDateDomain(kpi.domain, kpi.date_field),
            target: "current",
        }});
    }}

    openChartModel(ch) {{
        this.action.doAction({{
            type: "ir.actions.act_window",
            name: ch.title,
            res_model: ch.model,
            view_mode: `graph,pivot,${{DASHBOARD_CONFIG.listViewType}},form`,
            views: [[false, "graph"], [false, "pivot"], [false, DASHBOARD_CONFIG.listViewType], [false, "form"]],
            domain: this.buildDateDomain([], ch.date_field),
            target: "current",
        }});
    }}

    openTimelineRecord(row) {{
        this.action.doAction({{
            type: "ir.actions.act_window",
            res_model: DASHBOARD_CONFIG.timeline.model,
            res_id: row.id,
            view_mode: "form",
            views: [[false, "form"]],
            target: "current",
        }});
    }}
}}

registry.category("actions").add("{tech_name}.dashboard", {cls_name});
"""


def _build_demo_xml(model: dict) -> str | None:
    if _get_model_mode(model) != "new":
        return None
    rows = model.get("demo_rows") or []
    if not rows:
        return None

    m_name = model["name"].strip()
    m_file = _to_file_name(m_name)
    fields_by_name = {f["name"].strip(): f for f in model.get("fields", [])}

    records_xml = []
    for idx, row in enumerate(rows, start=1):
        field_lines = []
        has_value = False
        for f_name, f_meta in fields_by_name.items():
            val = row.get(f_name)
            if val is None or str(val).strip() == "":
                continue
            has_value = True
            f_type = f_meta.get("type") or "Char"
            val_str = str(val).strip()
            if f_type == "Boolean":
                bool_val = "True" if val_str.lower() in ("1", "true", "yes", "có") else "False"
                field_lines.append(f'            <field name="{xml_escape(f_name)}" eval="{bool_val}"/>')
            elif f_type in ("Integer", "Float", "Monetary"):
                field_lines.append(f'            <field name="{xml_escape(f_name)}">{xml_escape(val_str)}</field>')
            elif f_type == "Many2one":
                field_lines.append(f'            <field name="{xml_escape(f_name)}" ref="{xml_escape(val_str)}"/>')
            else:
                field_lines.append(f'            <field name="{xml_escape(f_name)}">{xml_escape(val_str)}</field>')

        if has_value:
            records_xml.append(
                f'        <record id="demo_{m_file}_{idx}" model="{xml_escape(m_name)}">\n'
                + "\n".join(field_lines)
                + "\n        </record>"
            )

    if not records_xml:
        return None

    return f"""<?xml version="1.0" encoding="utf-8"?>
<odoo>
    <data noupdate="1">
{chr(10).join(records_xml)}
    </data>
</odoo>
"""


def parse_quick_dsl(text: str) -> list[dict]:
    """
    Parse compact text into models list:
      phong | Phòng ban | Quản lý phòng
      - name: Tên phòng: Char*
      - depid: Mã phòng: Integer*!
    """
    models = []
    current = None
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("-"):
            if current is None:
                continue
            body = line[1:].strip()
            parts = [p.strip() for p in body.split(":", 2)]
            f_name = parts[0] if len(parts) > 0 else ""
            f_label = parts[1] if len(parts) > 1 else f_name
            type_spec = parts[2] if len(parts) > 2 else "Char"

            required = "*" in type_spec
            unique = "!" in type_spec
            type_clean = type_spec.replace("*", "").replace("!", "").strip()

            options = ""
            m_paren = re.match(r"^([A-Za-z0-9_]+)\((.+)\)$", type_clean)
            if m_paren:
                f_type = m_paren.group(1)
                options = m_paren.group(2).strip()
            else:
                f_type = type_clean or "Char"

            current["fields"].append(
                {
                    "name": f_name,
                    "string": f_label,
                    "type": f_type,
                    "required": required,
                    "unique": unique,
                    "readonly": False,
                    "default": "",
                    "help": "",
                    "options": options,
                }
            )
        else:
            parts = [p.strip() for p in line.split("|")]
            m_name = parts[0]
            m_desc = parts[1] if len(parts) > 1 else m_name
            m_menu = parts[2] if len(parts) > 2 else f"Quản lý {m_desc}"
            current = {
                "name": m_name,
                "model_mode": "new",
                "description": m_desc,
                "menu_name": m_menu,
                "rec_name": "name",
                "order": "",
                "editable_list": "",
                "access_mode": "full",
                "enable_kanban": False,
                "enable_chatter": False,
                "enable_pivot": False,
                "enable_graph": False,
                "enable_pdf_report": False,
                "calendar_date_field": "",
                "sequence_prefix": "",
                "sequence_padding": 4,
                "sequence_field": "name",
                "constraints": [],
                "fields": [],
                "buttons": [],
                "demo_rows": [],
            }
            models.append(current)
    return models


def _verify_generated_files(files: dict[str, bytes]) -> None:
    """Self-verification gate: parse every generated .py, __manifest__.py, and .xml before returning."""
    for rel_path, content in sorted(files.items()):
        if rel_path.endswith(".py"):
            text = content.decode("utf-8")
            try:
                ast.parse(text, filename=rel_path)
            except SyntaxError as exc:
                raise ValueError(f"Lỗi cú pháp Python tự kiểm tra tại '{rel_path}' dòng {exc.lineno}: {exc.msg}") from exc
            if rel_path == "__manifest__.py":
                try:
                    ast.literal_eval(text)
                except Exception as exc:
                    raise ValueError(f"Lỗi cấu trúc '__manifest__.py': {exc}") from exc
        elif rel_path.endswith(".xml"):
            text = content.decode("utf-8")
            try:
                root = ET.fromstring(text)
            except ET.ParseError as exc:
                raise ValueError(f"Lỗi cú pháp XML tự kiểm tra tại '{rel_path}': {exc}") from exc
            if rel_path.startswith("views/"):
                all_ids = {rec.get("id") for rec in root.iter("record") if rec.get("id")}
                seen_ids: set[str] = set()
                for rec in root.iter("record"):
                    rid = rec.get("id") or ""
                    for f_el in rec.findall("field"):
                        ref_id = (f_el.get("ref") or "").strip()
                        if ref_id and ref_id in all_ids and ref_id not in seen_ids:
                            raise ValueError(
                                f"Lỗi thứ tự tải XML tại '{rel_path}': record '{rid}' tham chiếu ref='{ref_id}' trước khi được khai báo."
                            )
                    if rid:
                        seen_ids.add(rid)


def generate_module_files(spec: dict) -> dict[str, bytes]:
    errors = validate_spec(spec)
    if errors:
        raise ValueError("\n".join(errors))

    odoo_target = spec.get("odoo_target", "18.0")
    models = spec["models"]
    files: dict[str, bytes] = {}

    files["__init__.py"] = b"# -*- coding: utf-8 -*-\nfrom . import models\n"

    model_files: list[str] = []
    model_imports: list[str] = []
    sequence_files: list[str] = []
    cron_files: list[str] = []
    report_files: list[str] = []
    demo_files: list[str] = []
    demo_folder = "data" if spec.get("demo_mode") == "data" else "demo"

    has_own_models = any(_get_model_mode(m) != "inherit" for m in models)
    has_chatter = any(_get_model_mode(m) == "new" and bool(m.get("enable_chatter")) for m in models)
    has_security_xml = _has_security_xml(spec, has_own_models)
    has_dashboard = _has_dashboard(spec, has_own_models)

    used_py_names: set[str] = set()
    demo_by_model: dict[str, str] = {}
    demo_order: list[str] = []
    model_m2o_deps: dict[str, list[str]] = {}
    for m in models:
        m_mode = _get_model_mode(m)
        m_name = m["name"].strip()
        m_file = _to_file_name(m_name)
        py_base = f"{m_file}_inherit" if (m_mode == "inherit" and m_file in used_py_names) else m_file
        used_py_names.add(py_base)

        model_files.append(py_base)
        model_imports.append(f"from . import {py_base}")
        files[f"models/{py_base}.py"] = _build_model_py(m, spec, odoo_target).encode("utf-8")
        files[f"views/{py_base}_views.xml"] = _build_model_views_xml(m, odoo_target, spec).encode("utf-8")

        if m_mode == "new" and (m.get("sequence_prefix") or "").strip():
            seq_rel = f"data/{m_file}_sequence.xml"
            sequence_files.append(seq_rel)
            files[seq_rel] = _build_sequence_xml(m).encode("utf-8")

        if m_mode == "new" and (m.get("crons") or []):
            cron_rel = f"data/{m_file}_cron.xml"
            cron_files.append(cron_rel)
            files[cron_rel] = _build_cron_xml(m, odoo_target).encode("utf-8")

        if m_mode == "new" and m.get("enable_pdf_report"):
            rep_rel = f"report/{m_file}_report.xml"
            report_files.append(rep_rel)
            files[rep_rel] = _build_report_xml(spec, m).encode("utf-8")

        demo_xml = _build_demo_xml(m)
        if demo_xml:
            demo_rel = f"{demo_folder}/{m_file}_demo.xml"
            demo_by_model[m_name] = demo_rel
            demo_order.append(m_name)
            model_m2o_deps[m_name] = [
                (f.get("options") or "").strip()
                for f in (m.get("fields") or [])
                if f.get("type") == "Many2one" and (f.get("options") or "").strip() != m_name
            ]
            files[demo_rel] = demo_xml.encode("utf-8")

    # Topologically sort demo XML files so parent models load before child models referencing them
    visited_demo: set[str] = set()
    in_stack_demo: set[str] = set()

    def _visit_demo(mn: str):
        if mn in visited_demo or mn in in_stack_demo or mn not in demo_by_model:
            return
        in_stack_demo.add(mn)
        for dep in model_m2o_deps.get(mn, []):
            if dep in demo_by_model:
                _visit_demo(dep)
        in_stack_demo.remove(mn)
        visited_demo.add(mn)
        demo_files.append(demo_by_model[mn])

    for mn in demo_order:
        _visit_demo(mn)

    files["models/__init__.py"] = ("# -*- coding: utf-8 -*-\n" + "\n".join(model_imports) + "\n").encode("utf-8")

    if has_security_xml and has_own_models:
        files["security/security.xml"] = _build_security_xml(spec).encode("utf-8")
    if has_own_models:
        files["security/ir.model.access.csv"] = _build_access_csv(spec).encode("utf-8")
        files["views/menu.xml"] = _build_menu_xml(spec).encode("utf-8")
    if has_dashboard:
        files["views/dashboard_action.xml"] = _build_dashboard_action_xml(spec).encode("utf-8")
        files["static/src/dashboard/dashboard.css"] = _build_dashboard_css().encode("utf-8")
        files["static/src/dashboard/dashboard.js"] = _build_dashboard_js(spec, odoo_target).encode("utf-8")
        files["static/src/dashboard/dashboard.xml"] = _build_dashboard_xml(spec).encode("utf-8")

    files["__manifest__.py"] = _build_manifest(
        spec, model_files, sequence_files, report_files, demo_files, has_own_models, has_chatter, has_security_xml, cron_files=cron_files, has_dashboard=has_dashboard
    ).encode("utf-8")

    icon_b64 = (spec.get("icon_base64") or "").strip()
    if icon_b64:
        if "," in icon_b64:
            icon_b64 = icon_b64.split(",", 1)[1]
        files["static/description/icon.png"] = base64.b64decode(icon_b64)
    else:
        files["static/description/icon.png"] = _generate_default_icon_png()

    _verify_generated_files(files)
    return files


def preview_module_files(spec: dict) -> dict[str, str]:
    files = generate_module_files(spec)
    out = {}
    for k in sorted(files.keys()):
        if k.endswith(".png"):
            out[k] = f"[Binary image: {len(files[k])} bytes]"
        else:
            out[k] = files[k].decode("utf-8")
    return out


def _cleanup_stale_files(target_dir: str, generated_rel_paths: set[str]) -> None:
    """Remove stale .py/.xml/.csv/.js/.css files in managed subfolders when regenerating an existing module."""
    managed = ("models", "views", "data", "demo", "report", "security", "static/src/dashboard")
    for sub in managed:
        sub_dir = os.path.join(target_dir, sub.replace("/", os.sep))
        if not os.path.isdir(sub_dir):
            continue
        for fn in os.listdir(sub_dir):
            if not fn.endswith((".py", ".xml", ".csv", ".js", ".css")):
                continue
            rel_posix = f"{sub}/{fn}"
            if rel_posix not in generated_rel_paths:
                try:
                    os.remove(os.path.join(sub_dir, fn))
                except OSError:
                    pass


def write_module_to_dir(spec: dict, base_addons_dir: str, overwrite: bool = False) -> tuple[str, list[str]]:
    tech_name = spec["technical_name"].strip()
    target_dir = os.path.join(base_addons_dir, tech_name)
    if os.path.exists(target_dir) and not overwrite:
        raise FileExistsError(
            f"Thư mục '{target_dir}' đã tồn tại. Hãy bật tùy chọn ghi đè nếu muốn cập nhật."
        )

    files = generate_module_files(spec)
    os.makedirs(target_dir, exist_ok=True)
    if overwrite:
        _cleanup_stale_files(target_dir, set(files.keys()))

    created = []
    for rel_path, content in files.items():
        full_path = os.path.join(target_dir, rel_path.replace("/", os.sep))
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "wb") as f:
            f.write(content)
        created.append(rel_path)
    return target_dir, sorted(created)


def build_module_zip(spec: dict) -> bytes:
    tech_name = spec["technical_name"].strip()
    files = generate_module_files(spec)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel_path, content in files.items():
            zf.writestr(f"{tech_name}/{rel_path}", content)
    return buf.getvalue()
