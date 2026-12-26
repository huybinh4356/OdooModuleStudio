import ast
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from unittest import mock

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import db
import docker_ops
import generator
import presets
import relocate
import server


class TestGenerator(unittest.TestCase):
    def _base_spec(self, odoo_target="18.0", version="18.0.0.1"):
        spec = json.loads(json.dumps(server.KIEMTRA2_PRESET))
        spec["odoo_target"] = odoo_target
        spec["version"] = version
        return spec

    def test_odoo18_generation_and_odoo16_locked(self):
        spec = self._base_spec(odoo_target="18.0", version="18.0.0.1")
        spec["models"][0]["enable_kanban"] = True
        files = generator.generate_module_files(spec)
        self.assertIn("static/description/icon.png", files)
        self.assertTrue(files["static/description/icon.png"].startswith(b"\x89PNG"))
        phong_xml = files["views/phong_views.xml"].decode("utf-8")
        self.assertIn("<list", phong_xml)
        self.assertIn('t-name="card"', phong_xml)
        manifest = ast.literal_eval(files["__manifest__.py"].decode("utf-8"))
        self.assertEqual(manifest["version"], "18.0.0.1")
        for k, v in files.items():
            if k.endswith(".py"):
                ast.parse(v.decode("utf-8"))
            elif k.endswith(".xml"):
                ET.fromstring(v.decode("utf-8"))

        # Odoo 16.0 is explicitly locked until verified on a real odoo:16.0 container
        spec16 = self._base_spec(odoo_target="16.0", version="16.0.0.1")
        errs16 = generator.validate_spec(spec16)
        self.assertTrue(any("tạm khóa" in e and "16.0" in e for e in errs16), errs16)
        with self.assertRaises(ValueError):
            generator.generate_module_files(spec16)

    def test_version_normalization_and_rejection(self):
        self.assertEqual(generator.normalize_version("16.0.0.1", "18.0"), ("18.0.0.1", None))
        self.assertEqual(generator.normalize_version("17.0.2.0", "18.0"), ("18.0.2.0", None))
        self.assertEqual(generator.normalize_version("1.0", "18.0"), ("1.0", None))
        self.assertEqual(generator.normalize_version("0.1.2", "16.0"), ("0.1.2", None))
        self.assertEqual(generator.normalize_version("", "18.0"), ("18.0.0.1", None))
        _, err = generator.normalize_version("abc", "18.0")
        self.assertIsNotNone(err)
        bad_spec = self._base_spec(version="abc")
        self.assertTrue(any("Version" in e for e in generator.validate_spec(bad_spec)))

    def test_transitive_onchange_and_xml_domain(self):
        spec = {
            "technical_name": "cascade_mod",
            "display_name": "Cascade",
            "odoo_target": "18.0",
            "version": "18.0.0.1",
            "models": [
                {
                    "name": "loc.rec",
                    "description": "Location",
                    "rec_name": "name",
                    "fields": [
                        {"name": "name", "string": "Tên", "type": "Char", "required": True},
                        {"name": "a_id", "string": "Cấp A", "type": "Many2one", "options": "model.a"},
                        {"name": "b_id", "string": "Cấp B", "type": "Many2one", "options": "model.b", "depends_on": "a_id", "depends_target_field": "a_id"},
                        {"name": "c_id", "string": "Cấp C", "type": "Many2one", "options": "model.c", "depends_on": "b_id", "depends_target_field": "b_id"},
                    ],
                }
            ],
        }
        files = generator.generate_module_files(spec)
        py = files["models/loc_rec.py"].decode("utf-8")
        xml = files["views/loc_rec_views.xml"].decode("utf-8")
        # domain must NOT appear on Python field definition, MUST appear on XML <field>
        self.assertNotIn("domain=", py)
        self.assertIn('domain="[(\'a_id\', \'=\', a_id)]"', xml)
        self.assertIn('domain="[(\'b_id\', \'=\', b_id)]"', xml)
        self.assertIn('invisible="not a_id"', xml)
        self.assertIn('invisible="not b_id"', xml)
        # changing a_id resets BOTH b_id and c_id
        self.assertIn("@api.onchange('a_id')", py)
        onchange_a = py.split("@api.onchange('a_id')", 1)[1].split("@api.onchange", 1)[0]
        self.assertIn("self.b_id = False", onchange_a)
        self.assertIn("self.c_id = False", onchange_a)

    def test_odoo16_attrs_blocked_by_lock(self):
        spec = {
            "technical_name": "cascade16",
            "display_name": "Cascade 16",
            "odoo_target": "16.0",
            "version": "16.0.0.1",
            "models": [
                {
                    "name": "loc16",
                    "description": "Loc 16",
                    "rec_name": "name",
                    "fields": [
                        {"name": "name", "string": "Tên", "type": "Char", "required": True},
                        {"name": "a_id", "string": "A", "type": "Many2one", "options": "model.a"},
                        {"name": "b_id", "string": "B", "type": "Many2one", "options": "model.b", "depends_on": "a_id", "depends_target_field": "a_id"},
                    ],
                }
            ],
        }
        errs = generator.validate_spec(spec)
        self.assertTrue(any("tạm khóa" in e and "16.0" in e for e in errs), errs)

    def test_strict_validation_catches_all_errors(self):
        spec = {
            "technical_name": "bad_mod",
            "display_name": "Bad",
            "odoo_target": "18.0",
            "version": "18.0.0.1",
            "models": [
                {
                    "name": "m1",
                    "description": "M1",
                    "rec_name": "missing_rec",
                    "order": "missing_ord asc",
                    "fields": [
                        {"name": "name", "string": "Name", "type": "Char"},
                        {"name": "create_uid", "string": "Reserved", "type": "Char"},
                        {"name": "total", "string": "Total", "type": "Float", "compute_depends": "nope", "compute_expr": "1 +"},
                        {"name": "status", "string": "Status", "type": "Selection", "options": "a:A, b:B", "default": "z"},
                        {"name": "dt", "string": "Date", "type": "Date"},
                        {"name": "num", "string": "Num", "type": "Integer"},
                    ],
                    "buttons": [
                        {"name": "go", "label": "Go", "target_state": "done", "visible_states": "draft"},
                    ],
                    "demo_rows": [
                        {"status": "bad_sel", "dt": "26-12-2026", "num": "not_int"},
                    ],
                }
            ],
        }
        errs = "\n".join(generator.validate_spec(spec))
        self.assertIn("create_uid", errs)
        self.assertIn("compute_depends", errs)
        self.assertIn("compute_expr", errs)
        self.assertIn("target_state", errs)
        self.assertIn("missing_rec", errs)
        self.assertIn("missing_ord", errs)
        self.assertIn("bad_sel", errs)
        self.assertIn("YYYY-MM-DD", errs)
        self.assertIn("not_int", errs)

    def test_search_quick_filters_and_single_side_custom_layout(self):
        spec = {
            "technical_name": "layout_mod",
            "display_name": "Layout",
            "odoo_target": "18.0",
            "version": "18.0.0.1",
            "models": [
                {
                    "name": "item",
                    "description": "Item",
                    "rec_name": "name",
                    "fields": [
                        {"name": "name", "string": "Tên", "type": "Char", "layout_zone": "title"},
                        {"name": "active_flag", "string": "Hoạt động", "type": "Boolean", "layout_zone": "right"},
                        {"name": "kind", "string": "Loại", "type": "Selection", "options": "a:Loại A, b:Loại B", "layout_zone": "right"},
                    ],
                }
            ],
        }
        files = generator.generate_module_files(spec)
        xml = files["views/item_views.xml"].decode("utf-8")
        # Must NOT emit empty Thông tin chung group when only right_fields has items
        self.assertNotIn('string="Thông tin chung"', xml)
        self.assertIn('string="Thông tin chi tiết"', xml)
        # Must emit quick filters in search view
        self.assertIn('name="filter_active_flag"', xml)
        self.assertIn('name="filter_kind_a_1"', xml)
        self.assertIn("<separator/>", xml)

    def test_write_module_cleans_stale_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = self._base_spec()
            target_dir, created = generator.write_module_to_dir(spec, tmp, overwrite=True)
            self.assertTrue(os.path.isfile(os.path.join(target_dir, "models", "nhanvien.py")))
            self.assertTrue(os.path.isfile(os.path.join(target_dir, "views", "nhanvien_views.xml")))
            self.assertTrue(os.path.isfile(os.path.join(target_dir, "data", "nhanvien_demo.xml")))

            # Remove second model and overwrite
            spec["models"] = [spec["models"][0]]
            generator.write_module_to_dir(spec, tmp, overwrite=True)
            self.assertFalse(os.path.isfile(os.path.join(target_dir, "models", "nhanvien.py")))
            self.assertFalse(os.path.isfile(os.path.join(target_dir, "views", "nhanvien_views.xml")))
            self.assertFalse(os.path.isfile(os.path.join(target_dir, "data", "nhanvien_demo.xml")))
            self.assertTrue(os.path.isfile(os.path.join(target_dir, "models", "phong.py")))

    def test_application_manifest_toggle(self):
        spec = self._base_spec()
        spec["application"] = False
        files = generator.generate_module_files(spec)
        manifest = ast.literal_eval(files["__manifest__.py"].decode("utf-8"))
        self.assertIs(manifest["application"], False)

        spec["application"] = True
        files_true = generator.generate_module_files(spec)
        manifest_true = ast.literal_eval(files_true["__manifest__.py"].decode("utf-8"))
        self.assertIs(manifest_true["application"], True)

    def test_inherit_model_and_xpath_view(self):
        spec = {
            "technical_name": "partner_ext",
            "display_name": "Partner Ext",
            "odoo_target": "18.0",
            "version": "18.0.0.1",
            "models": [
                {
                    "name": "res.partner",
                    "model_mode": "inherit",
                    "description": "Thông tin bổ sung",
                    "inherit_view_ref": "base.view_partner_form",
                    "inherit_xpath_expr": "//field[@name='phone']",
                    "inherit_xpath_pos": "after",
                    "fields": [
                        {"name": "zalo_id", "string": "Zalo", "type": "Char"},
                    ],
                }
            ],
        }
        files = generator.generate_module_files(spec)
        py = files["models/res_partner.py"].decode("utf-8")
        xml = files["views/res_partner_views.xml"].decode("utf-8")
        self.assertIn("_inherit = 'res.partner'", py)
        self.assertNotIn("_name =", py)
        self.assertIn('ref="base.view_partner_form"', xml)
        self.assertIn('position="after"', xml)
        self.assertNotIn("security/ir.model.access.csv", files)
        self.assertNotIn("views/menu.xml", files)

    def test_transient_wizard_model(self):
        spec = {
            "technical_name": "wiz_mod",
            "display_name": "Wizard Mod",
            "odoo_target": "18.0",
            "version": "18.0.0.1",
            "models": [
                {
                    "name": "my.wizard",
                    "model_mode": "transient",
                    "description": "Hộp thoại xác nhận",
                    "menu_name": "Mở Wizard",
                    "fields": [
                        {"name": "note", "string": "Ghi chú", "type": "Char", "required": True},
                    ],
                }
            ],
        }
        files = generator.generate_module_files(spec)
        py = files["models/my_wizard.py"].decode("utf-8")
        xml = files["views/my_wizard_views.xml"].decode("utf-8")
        self.assertIn("models.TransientModel", py)
        self.assertIn("def action_confirm", py)
        self.assertIn("<footer>", xml)
        self.assertIn('<field name="target">new</field>', xml)
        self.assertIn("security/ir.model.access.csv", files)

    def test_chatter_sequence_constraints_monetary_views_roles_report(self):
        for target, chatter_snip in [("18.0", "<chatter/>")]:
            spec = {
                "technical_name": "erp_full",
                "display_name": "ERP Full",
                "odoo_target": target,
                "version": f"{target}.0.1",
                "security_mode": "roles",
                "models": [
                    {
                        "name": "hop_dong",
                        "model_mode": "new",
                        "description": "Hợp đồng",
                        "menu_name": "Hợp đồng",
                        "rec_name": "name",
                        "enable_chatter": True,
                        "enable_kanban": True,
                        "enable_pivot": True,
                        "enable_graph": True,
                        "enable_pdf_report": True,
                        "calendar_date_field": "ngay_ky",
                        "sequence_prefix": "HD/%(year)s/",
                        "sequence_padding": 4,
                        "sequence_field": "name",
                        "constraints": [
                            {"field": "gia_tri", "condition": "rec.gia_tri < 0", "message": "Giá trị không được âm!"},
                        ],
                        "fields": [
                            {"name": "name", "string": "Mã HĐ", "type": "Char", "required": True},
                            {"name": "ngay_ky", "string": "Ngày ký", "type": "Date", "required": True},
                            {"name": "gia_tri", "string": "Giá trị", "type": "Monetary"},
                            {"name": "state", "string": "Trạng thái", "type": "Selection", "options": "draft:Nháp, done:Hoàn thành, cancel:Hủy", "default": "draft"},
                        ],
                    }
                ],
            }
            files = generator.generate_module_files(spec)
            manifest = ast.literal_eval(files["__manifest__.py"].decode("utf-8"))
            self.assertIn("mail", manifest["depends"])
            # security.xml MUST load before ir.model.access.csv
            self.assertLess(manifest["data"].index("security/security.xml"), manifest["data"].index("security/ir.model.access.csv"))
            self.assertIn("data/hop_dong_sequence.xml", manifest["data"])
            self.assertIn("report/hop_dong_report.xml", manifest["data"])

            py = files["models/hop_dong.py"].decode("utf-8")
            self.assertIn("mail.thread", py)
            self.assertIn("tracking=True", py)
            self.assertIn("currency_id = fields.Many2one('res.currency'", py)
            self.assertIn("@api.model_create_multi", py)
            self.assertIn("ValidationError", py)
            self.assertIn("@api.constrains('gia_tri')", py)

            xml = files["views/hop_dong_views.xml"].decode("utf-8")
            self.assertIn(chatter_snip, xml)
            self.assertIn("<calendar ", xml)
            self.assertIn("<pivot ", xml)
            self.assertIn("<graph ", xml)
            self.assertIn("decoration-success", xml)
            self.assertIn("decoration-danger", xml)
            self.assertIn("decoration-muted", xml)

            csv_txt = files["security/ir.model.access.csv"].decode("utf-8")
            self.assertIn("group_erp_full_user", csv_txt)
            self.assertIn("group_erp_full_manager", csv_txt)

    def test_constraint_and_calendar_validation_errors(self):
        spec = {
            "technical_name": "err_adv",
            "display_name": "Err Adv",
            "odoo_target": "18.0",
            "version": "18.0.0.1",
            "models": [
                {
                    "name": "m1",
                    "description": "M1",
                    "calendar_date_field": "name",
                    "constraints": [{"field": "name", "condition": "rec.name ==", "message": "Bad"}],
                    "fields": [{"name": "name", "string": "Name", "type": "Char"}],
                }
            ],
        }
        errs = "\n".join(generator.validate_spec(spec))
        self.assertIn("Date", errs)
        self.assertIn("không hợp lệ", errs)


class TestDockerOpsAndSync(unittest.TestCase):
    def test_normalize_docker_host_path(self):
        self.assertEqual(
            docker_ops.normalize_docker_host_path("/run/desktop/mnt/host/c/Odoo-Docker/addons", is_windows=True),
            os.path.normpath("C:\\Odoo-Docker\\addons"),
        )
        self.assertEqual(
            docker_ops.normalize_docker_host_path("/host_mnt/d/foo/addons", is_windows=True),
            os.path.normpath("D:\\foo\\addons"),
        )
        self.assertEqual(
            docker_ops.normalize_docker_host_path("/e/addons", is_windows=True),
            os.path.normpath("E:\\addons"),
        )
        self.assertEqual(
            docker_ops.normalize_docker_host_path("/opt/odoo/addons", is_windows=False),
            os.path.normpath("/opt/odoo/addons"),
        )

    def test_discover_addons_dirs_from_mocked_docker_mounts(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_addons = os.path.join(tmp, "addons")
            os.makedirs(fake_addons, exist_ok=True)
            fake_status = {
                "docker_running": True,
                "server_version": "29.0",
                "odoo_containers": [{"name": "my-odoo", "running": True}],
                "db_containers": [],
                "default_odoo_container": "my-odoo",
                "default_db_container": "",
            }
            fake_mounts = json.dumps([
                {"Type": "bind", "Source": fake_addons, "Destination": "/mnt/extra-addons"},
                {"Type": "volume", "Source": "/var/lib/docker/vol", "Destination": "/var/lib/odoo"},
            ])
            with mock.patch.object(docker_ops, "get_docker_status", return_value=fake_status), \
                 mock.patch.object(docker_ops, "_run", return_value=(0, fake_mounts)):
                found = docker_ops.discover_addons_dirs([])
            self.assertTrue(any(os.path.normcase(c["path"]) == os.path.normcase(os.path.abspath(fake_addons)) and c["priority"] == 1 for c in found))

    def test_sync_module_dir_skips_cache_and_cleans_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            src_mod = os.path.join(tmp, "vault", "demo_mod")
            dest_addons = os.path.join(tmp, "addons")
            os.makedirs(os.path.join(src_mod, "models"), exist_ok=True)
            os.makedirs(os.path.join(src_mod, "models", "__pycache__"), exist_ok=True)
            with open(os.path.join(src_mod, "__manifest__.py"), "w", encoding="utf-8") as f:
                f.write("{'name': 'Demo'}\n")
            with open(os.path.join(src_mod, "models", "a.py"), "w", encoding="utf-8") as f:
                f.write("x = 1\n")
            with open(os.path.join(src_mod, "models", "__pycache__", "a.cpython-311.pyc"), "wb") as f:
                f.write(b"pyc")

            # Seed stale file in destination
            dest_models = os.path.join(dest_addons, "demo_mod", "models")
            os.makedirs(dest_models, exist_ok=True)
            stale = os.path.join(dest_models, "old_model.py")
            with open(stale, "w", encoding="utf-8") as f:
                f.write("stale = True\n")

            dest_target, copied = docker_ops.sync_module_dir(src_mod, dest_addons)
            self.assertEqual(copied, 2)
            self.assertTrue(os.path.isfile(os.path.join(dest_target, "__manifest__.py")))
            self.assertTrue(os.path.isfile(os.path.join(dest_target, "models", "a.py")))
            self.assertFalse(os.path.exists(stale))
            self.assertFalse(os.path.exists(os.path.join(dest_target, "models", "__pycache__")))


class TestRelocate(unittest.TestCase):
    def test_relocate_runs_cleanly_in_isolated_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest_dir = os.path.join(tmp, "IsolatedStudio")
            actual_dest, copied = relocate.relocate(dest_dir, move_db=False)
            self.assertIn("server.py", copied)
            self.assertIn("index.html", copied)
            self.assertFalse(os.path.exists(os.path.join(actual_dest, "db_config.json")))
            self.assertFalse(os.path.exists(os.path.join(actual_dest, "app_settings.json")))

            proc = subprocess.Popen(
                [sys.executable, os.path.join(actual_dest, "server.py"), "--port", "8793", "--no-browser"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                ok = False
                for _ in range(30):
                    try:
                        with urllib.request.urlopen("http://127.0.0.1:8793/api/health", timeout=2) as r:
                            if r.status == 200:
                                ok = True
                                break
                    except Exception:
                        time.sleep(0.15)
                self.assertTrue(ok, "Relocated server did not become healthy")
                with urllib.request.urlopen("http://127.0.0.1:8793/api/addons/discover", timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    data = json.loads(r.read().decode("utf-8"))
                    self.assertIn("candidates", data)
                # Graceful shutdown endpoint
                sd_req = urllib.request.Request(
                    "http://127.0.0.1:8793/api/shutdown",
                    data=b"{}",
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(sd_req, timeout=3) as r:
                    self.assertEqual(r.status, 200)
                proc.wait(timeout=5)
                self.assertEqual(proc.returncode, 0)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()


class TestDatabaseSQLite(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.orig_data_dir = db.DATA_DIR
        self.orig_cfg_path = db.CONFIG_PATH
        db.DATA_DIR = self.tmp.name
        db.CONFIG_PATH = os.path.join(self.tmp.name, "db_config.json")
        db.save_db_config({"backend": "sqlite", "sqlite_path": "test.db"})

    def tearDown(self):
        db.DATA_DIR = self.orig_data_dir
        db.CONFIG_PATH = self.orig_cfg_path
        self.tmp.cleanup()

    def test_sqlite_full_crud_and_backup_restore(self):
        st = db.check_status()
        self.assertTrue(st["connected"])
        self.assertEqual(st["backend"], "sqlite")

        spec = json.loads(json.dumps(server.KIEMTRA2_PRESET))
        saved = db.save_template(spec)
        self.assertEqual(saved["technical_name"], "kiemtra2")

        # Upsert
        spec["author"] = "Updated Author"
        saved2 = db.save_template(spec)
        self.assertEqual(saved2["id"], saved["id"])
        self.assertEqual(saved2["author"], "Updated Author")

        tpls = db.list_templates()
        self.assertEqual(len(tpls), 1)

        got = db.get_template(saved["id"])
        self.assertEqual(got["spec_json"]["author"], "Updated Author")

        # Export & delete & restore
        exported = db.export_all_templates()
        self.assertEqual(len(exported), 1)
        self.assertTrue(db.delete_template(saved["id"]))
        self.assertEqual(len(db.list_templates()), 0)
        restored = db.import_templates(exported)
        self.assertEqual(restored, 1)
        self.assertEqual(len(db.list_templates()), 1)

        # History
        db.log_generation("kiemtra2", "Test", "/tmp/kiemtra2", 11)
        hist = db.list_history()
        self.assertEqual(len(hist), 1)
        self.assertEqual(hist[0]["files_count"], 11)

    def test_missing_psycopg2_handled_gracefully(self):
        db.save_db_config({"backend": "postgres", "host": "127.0.0.1", "port": 5432, "dbname": "postgres", "user": "postgres", "password": ""})
        with mock.patch.object(db, "psycopg2", None):
            st = db.check_status()
            self.assertFalse(st["connected"])
            self.assertEqual(st["backend"], "postgres")
            self.assertIn("psycopg2-binary", st["error"])


class TestServerIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addons_dir = os.path.join(cls.tmp.name, "addons")
        os.makedirs(cls.addons_dir, exist_ok=True)
        cls.port = 8791
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.proc = subprocess.Popen(
            [sys.executable, os.path.join(BASE_DIR, "server.py"), "--port", str(cls.port), "--no-browser", "--addons-dir", cls.addons_dir],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        # Wait until healthy
        for _ in range(30):
            try:
                with urllib.request.urlopen(cls.base + "/api/health", timeout=2) as r:
                    if r.status == 200:
                        return
            except Exception:
                time.sleep(0.15)
        cls.proc.terminate()
        raise RuntimeError("Server failed to start for integration test")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        try:
            cls.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            cls.proc.kill()
        cls.tmp.cleanup()

    def _req(self, path, data=None, method=None):
        req = urllib.request.Request(
            self.base + path,
            data=(json.dumps(data).encode("utf-8") if data is not None else None),
            headers={"Content-Type": "application/json"} if data is not None else {},
            method=method,
        )
        with urllib.request.urlopen(req, timeout=8) as r:
            return r.status, r.read()

    def test_endpoints_end_to_end(self):
        st, html = self._req("/")
        self.assertEqual(st, 200)
        self.assertIn(b"Odoo Module Studio", html)
        self.assertIn(b"#714b67", html)
        self.assertIn(b"manifestDetails", html)
        self.assertIn(b"cmdPaletteModal", html)
        self.assertIn(b"backupModal", html)
        self.assertIn(b"addons_discover_select", html)

        st, body = self._req("/api/health")
        self.assertTrue(json.loads(body)["ok"])

        st, body = self._req("/api/addons/discover")
        self.assertEqual(st, 200)
        self.assertIn("candidates", json.loads(body))

        st, body = self._req("/api/settings")
        self.assertEqual(os.path.abspath(json.loads(body)["addons_dir"]), os.path.abspath(self.addons_dir))

        st, body = self._req("/api/db/status")
        db_st = json.loads(body)
        self.assertTrue(db_st["connected"])
        self.assertIn(db_st["backend"], ("sqlite", "postgres"))

        _, preset_raw = self._req("/api/preset/kiemtra2")
        preset = json.loads(preset_raw)

        # Save, export, cleanup template
        _, saved_raw = self._req("/api/templates", preset)
        tpl_id = json.loads(saved_raw)["template"]["id"]
        _, exp_raw = self._req("/api/templates/export")
        self.assertTrue(any(t["technical_name"] == "kiemtra2" for t in json.loads(exp_raw)["templates"]))
        self._req(f"/api/templates/{tpl_id}", method="DELETE")

        # Preview & validate-file
        _, prev_raw = self._req("/api/preview", preset)
        files = json.loads(prev_raw)["files"]
        self.assertIn("views/phong_views.xml", files)
        for rel in ("__manifest__.py", "models/phong.py", "views/phong_views.xml", "security/ir.model.access.csv"):
            st, val_raw = self._req("/api/validate-file", {"rel_path": rel, "content": files[rel]})
            self.assertTrue(json.loads(val_raw)["valid"], rel)

        # Invalid CSV caught
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._req("/api/validate-file", {"rel_path": "security/ir.model.access.csv", "content": "bad,header\n1,2\n"})
        self.assertEqual(ctx.exception.code, 400)

        # Generate into temp addons_dir
        _, gen_raw = self._req("/api/generate", preset)
        gen = json.loads(gen_raw)
        self.assertEqual(len(gen["files"]), 12)
        self.assertTrue(os.path.isfile(os.path.join(self.addons_dir, "kiemtra2", "__manifest__.py")))

        # Download ZIP
        _, zbytes = self._req("/api/download-zip", preset)
        with zipfile.ZipFile(io.BytesIO(zbytes)) as zf:
            self.assertIn("kiemtra2/__manifest__.py", zf.namelist())
            self.assertIn("kiemtra2/static/description/icon.png", zf.namelist())

        # 2-tier server autosave backup + list + load
        _, bs_raw = self._req("/api/backup/autosave", preset)
        bs = json.loads(bs_raw)
        self.assertTrue(bs["ok"])
        _, bl_raw = self._req("/api/backup/list")
        backups = json.loads(bl_raw)["backups"]
        self.assertTrue(any(b["file"] == "autosave_latest.json" for b in backups))
        _, bld_raw = self._req("/api/backup/load?file=autosave_latest.json")
        self.assertEqual(json.loads(bld_raw)["spec"]["technical_name"], "kiemtra2")

        # Null-stdio safety check for pythonw.exe
        orig_out, orig_err, orig_log = sys.stdout, sys.stderr, server.LOG_PATH
        try:
            tmp_log = os.path.join(self.tmp.name, "null_stdio.log")
            server.LOG_PATH = tmp_log
            sys.stdout = None
            sys.stderr = None
            server._setup_logging(force_file=False)
            self.assertIsNotNone(sys.stdout)
            self.assertIsNotNone(sys.stderr)
            print("pythonw_safe_ok")
            server._LOG_HANDLE.close()
        finally:
            sys.stdout, sys.stderr, server.LOG_PATH = orig_out, orig_err, orig_log

        # Docker status returns valid schema whether Docker is running or not
        _, d_raw = self._req("/api/docker/status")
        d = json.loads(d_raw)
        self.assertIn("docker_running", d)
        self.assertIn("odoo_containers", d)

        # Vault + auto_sync_addons flow (isolated in temp dirs, then restore app_settings.json)
        settings_path = os.path.join(BASE_DIR, "app_settings.json")
        had_settings = os.path.isfile(settings_path)
        old_settings_bytes = open(settings_path, "rb").read() if had_settings else None
        vault_dir = os.path.join(self.tmp.name, "my_vault")
        target_addons = os.path.join(self.tmp.name, "target_addons")
        try:
            self._req(
                "/api/settings",
                {"addons_dir": target_addons, "vault_dir": vault_dir, "auto_sync_addons": True},
            )
            _, vg_raw = self._req("/api/generate", preset)
            vg = json.loads(vg_raw)
            self.assertTrue(os.path.isfile(os.path.join(vault_dir, "kiemtra2", "__manifest__.py")))
            self.assertTrue(os.path.isfile(os.path.join(target_addons, "kiemtra2", "__manifest__.py")))
            self.assertEqual(os.path.abspath(vg["synced_to"]), os.path.abspath(os.path.join(target_addons, "kiemtra2")))

            # Manual sync endpoint
            _, sync_raw = self._req("/api/addons/sync-vault", {"vault_dir": vault_dir})
            sync_data = json.loads(sync_raw)
            self.assertTrue(any(s["name"] == "kiemtra2" for s in sync_data["synced"]))
        finally:
            if had_settings and old_settings_bytes is not None:
                with open(settings_path, "wb") as f:
                    f.write(old_settings_bytes)
            elif os.path.isfile(settings_path):
                os.remove(settings_path)


class TestFrozenAndWindowless(unittest.TestCase):
    def test_docker_run_hides_console_on_windows(self):
        fake_proc = mock.Mock(returncode=0, stdout="ok", stderr="")
        with mock.patch.object(docker_ops.os, "name", "nt"), \
             mock.patch.object(docker_ops.subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True), \
             mock.patch.object(docker_ops.subprocess, "run", return_value=fake_proc) as m_run:
            rc, out = docker_ops._run(["docker", "info"], timeout=5)
        self.assertEqual((rc, out), (0, "ok"))
        self.assertEqual(m_run.call_args.kwargs.get("creationflags"), 0x08000000)

    def test_resolve_default_addons_dir_finds_local_addons(self):
        orig_data_dir = server.DATA_DIR
        orig_env = os.environ.get("ODOO_ADDONS_DIR")
        with tempfile.TemporaryDirectory() as tmp:
            local_addons = os.path.join(tmp, "addons")
            os.makedirs(local_addons, exist_ok=True)
            try:
                server.DATA_DIR = tmp
                os.environ.pop("ODOO_ADDONS_DIR", None)
                with mock.patch.object(docker_ops, "discover_addons_dirs", return_value=[]):
                    resolved = server._resolve_default_addons_dir()
                self.assertEqual(os.path.abspath(resolved), os.path.abspath(local_addons))
            finally:
                server.DATA_DIR = orig_data_dir
                if orig_env is not None:
                    os.environ["ODOO_ADDONS_DIR"] = orig_env


class TestPreventionAndCleaner(unittest.TestCase):
    def test_validate_spec_catches_duplicate_unique_and_missing_required_demo(self):
        spec = {
            "technical_name": "dupmod",
            "display_name": "Dup Mod",
            "odoo_target": "18.0",
            "version": "18.0.1.0.0",
            "models": [
                {
                    "name": "dupmod.item",
                    "description": "Item",
                    "fields": [
                        {"name": "code", "string": "Code", "type": "Char", "required": True, "unique": True},
                        {"name": "name", "string": "Name", "type": "Char", "required": True, "unique": False},
                    ],
                    "demo_rows": [
                        {"code": "A1", "name": "One"},
                        {"code": "A1", "name": ""},
                    ],
                }
            ],
        }
        errs = generator.validate_spec(spec)
        self.assertTrue(any("UniqueViolation" in e for e in errs), errs)
        self.assertTrue(any("field bắt buộc 'name'" in e for e in errs), errs)

    def test_analyze_spec_warnings_flags_bare_inherit_and_unknown_comodel(self):
        spec = {
            "technical_name": "warnmod",
            "display_name": "Warn Mod",
            "depends": "base",
            "models": [
                {
                    "name": "phong",
                    "model_mode": "new",
                    "fields": [
                        {"name": "name", "string": "Name", "type": "Char"},
                        {"name": "ext_id", "string": "Ext", "type": "Many2one", "options": "unknown.other.model"},
                    ],
                },
                {
                    "name": "sale.order",
                    "model_mode": "inherit",
                    "fields": [{"name": "x_note", "string": "Note", "type": "Char"}],
                },
            ],
        }
        codes = {w["code"] for w in generator.analyze_spec_warnings(spec)}
        self.assertIn("BARE_MODEL_NAME", codes)
        self.assertIn("INHERIT_MISSING_DEPEND", codes)
        self.assertIn("UNKNOWN_COMODEL", codes)

    def test_security_admin_users_sequence_copy_false_and_kanban_currency(self):
        files = generator.generate_module_files(server.DEMO_STUDIO_PRESET)
        sec_xml = files["security/security.xml"].decode("utf-8")
        self.assertIn("base.user_root", sec_xml)
        self.assertIn("base.user_admin", sec_xml)
        emp_py = files["models/studio_demo_employee.py"].decode("utf-8")
        self.assertIn("copy=False", emp_py)
        self.assertIn("if not vals.get('code') or vals.get('code') == 'Mới':", emp_py)
        # Kanban includes currency_id whenever a Monetary field is among the displayed card fields
        money_spec = {
            "technical_name": "moneydemo",
            "display_name": "Money Demo",
            "odoo_target": "18.0",
            "version": "18.0.1.0.0",
            "models": [
                {
                    "name": "moneydemo.pay",
                    "description": "Pay",
                    "enable_kanban": True,
                    "fields": [
                        {"name": "name", "string": "Name", "type": "Char", "required": True},
                        {"name": "amount", "string": "Amount", "type": "Monetary"},
                    ],
                }
            ],
        }
        money_files = generator.generate_module_files(money_spec)
        money_xml = money_files["views/moneydemo_pay_views.xml"].decode("utf-8")
        self.assertIn('<field name="currency_id"/>', money_xml)

    def test_demo_studio_preset_has_zero_errors_and_zero_warnings(self):
        self.assertEqual(generator.validate_spec(server.DEMO_STUDIO_PRESET), [])
        self.assertEqual(generator.analyze_spec_warnings(server.DEMO_STUDIO_PRESET), [])
        files = generator.generate_module_files(server.DEMO_STUDIO_PRESET)
        self.assertIn("__manifest__.py", files)
        self.assertIn("security/security.xml", files)
        self.assertIn("report/studio_demo_employee_report.xml", files)

    def test_protected_table_guard(self):
        for core_t in ("ir_act_window", "res_partner", "account_move", "sale_order", "pg_class"):
            self.assertTrue(docker_ops._is_protected_table(core_t), core_t)
        for custom_t in ("phong", "nhanvien", "nhanvienquadaotao"):
            self.assertFalse(docker_ops._is_protected_table(custom_t), custom_t)

    def test_preflight_and_demo_clean_endpoints(self):
        with tempfile.TemporaryDirectory() as tmp:
            port = 18975
            proc = subprocess.Popen(
                [sys.executable, os.path.join(BASE_DIR, "server.py"), "--no-browser", "--port", str(port), "--addons-dir", tmp],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
            )
            base = f"http://127.0.0.1:{port}"
            try:
                ready = False
                for _ in range(30):
                    try:
                        with urllib.request.urlopen(base + "/api/health", timeout=1) as r:
                            if r.status == 200:
                                ready = True
                                break
                    except Exception:
                        time.sleep(0.15)
                self.assertTrue(ready)

                with urllib.request.urlopen(base + "/api/presets", timeout=3) as r:
                    cat = json.loads(r.read().decode("utf-8"))
                self.assertEqual(len(cat["presets"]), 8)

                with urllib.request.urlopen(base + "/api/preset/sales_order_kit", timeout=3) as r:
                    sales = json.loads(r.read().decode("utf-8"))
                self.assertEqual(sales["technical_name"], "sales_kit")

                with urllib.request.urlopen(base + "/api/preset/demo_clean", timeout=3) as r:
                    demo = json.loads(r.read().decode("utf-8"))
                self.assertEqual(demo["technical_name"], "studio_demo")

                req = urllib.request.Request(
                    base + "/api/preflight",
                    data=json.dumps({"spec": demo, "db_name": "nonexistent_skip_db"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=8) as r:
                    pf = json.loads(r.read().decode("utf-8"))
                self.assertTrue(pf["ok"], pf)
                self.assertEqual(pf["errors"], [])
            finally:
                try:
                    urllib.request.urlopen(
                        urllib.request.Request(base + "/api/shutdown", data=b"{}", headers={"Content-Type": "application/json"}),
                        timeout=2,
                    ).read()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=5)
                except Exception:
                    proc.terminate()
                if proc.stdout:
                    proc.stdout.close()
                if proc.stderr:
                    proc.stderr.close()


    def test_preflight_skips_own_table_unique_conflict_but_catches_foreign_or_orphan(self):
        spec = {
            "technical_name": "studio_demo",
            "display_name": "Demo",
            "odoo_target": "18.0",
            "version": "18.0.1.0.0",
            "models": [
                {
                    "name": "studio_demo.department",
                    "model_mode": "new",
                    "fields": [
                        {"name": "code", "string": "Code", "type": "Char", "required": True, "unique": True},
                    ],
                    "demo_rows": [{"code": "PB-NS"}],
                }
            ],
        }

        def make_fake_psql(owners_out: str, state_out: str):
            def _fake(db_container, db_name, sql, timeout=12):
                if "UNION ALL" in sql:
                    lines = ["T|studio_demo_department|"]
                    if state_out:
                        lines.append(f"M|studio_demo|{state_out}")
                    if owners_out:
                        o_model, o_mod = owners_out.split("|", 1)
                        lines.append(f"O|{o_model}|{o_mod}")
                    return True, "\n".join(lines)
                if "SELECT COUNT(*)" in sql:
                    return True, "1"
                if "FROM information_schema.columns" in sql:
                    return True, "code"
                if 'WHERE "code"::text' in sql:
                    return True, "1"
                return True, ""
            return _fake

        docker_ops._invalidate_docker_caches()
        with mock.patch.object(docker_ops, "_resolve_containers", return_value=({"docker_running": True}, "odoo18-app", "odoo18-db")):
            with mock.patch.object(docker_ops, "_run_psql", side_effect=make_fake_psql("studio_demo.department|studio_demo", "installed")):
                own_res = docker_ops.preflight_check_odoo_db(spec, "", db_name="odoo18_demo", force_refresh=True)
            self.assertTrue(own_res["ok"], own_res)
            self.assertEqual(own_res["errors"], [])
            self.assertIn("MODULE_ALREADY_INSTALLED", {w["code"] for w in own_res["warnings"]})

            with mock.patch.object(docker_ops, "_run_psql", side_effect=make_fake_psql("", "")):
                orphan_res = docker_ops.preflight_check_odoo_db(spec, "", db_name="odoo18_demo", force_refresh=True)
            self.assertFalse(orphan_res["ok"], orphan_res)
            self.assertIn("DB_UNIQUE_CONFLICT", {e["code"] for e in orphan_res["errors"]})
            self.assertIn("ORPHAN_PG_TABLE", {w["code"] for w in orphan_res["warnings"]})

    def test_clean_old_modules_deletes_base_module_xmlid_and_sweeps_orphans(self):
        captured_sqls = []

        def fake_psql(db_container, db_name, sql, timeout=12):
            captured_sqls.append(sql)
            if "SELECT state FROM ir_module_module" in sql:
                return True, "uninstalled"
            return True, ""

        fake_state = {
            "docker_running": True,
            "db_name": "odoo18_demo",
            "odoo_container": "odoo18-app",
            "db_container": "odoo18-db",
            "addons_modules": [],
            "db_custom_modules": [{"name": "phong_quan_ly_dao_tao", "state": "uninstalled"}],
            "orphan_tables": [],
        }
        with mock.patch.object(docker_ops, "list_odoo_custom_state", return_value=fake_state), \
             mock.patch.object(docker_ops, "_get_core_odoo_modules", return_value={"base"}), \
             mock.patch.object(docker_ops, "_run_psql", side_effect=fake_psql), \
             mock.patch.object(docker_ops, "_run", return_value=(0, "")):
            res = docker_ops.clean_old_modules(
                "",
                module_names=["phong_quan_ly_dao_tao"],
                clean_disk=False,
                clean_db=True,
                db_name="odoo18_demo",
            )
        self.assertTrue(res["ok"])
        self.assertTrue(
            any("name = 'module_phong_quan_ly_dao_tao'" in s and "model = 'ir.module.module'" in s for s in captured_sqls),
            captured_sqls,
        )
        self.assertTrue(
            any("WHERE d.model = 'ir.module.module' AND NOT EXISTS" in s for s in captured_sqls),
            captured_sqls,
        )

    def test_widget_type_compatibility_validation_and_sanitization(self):
        bad_spec = {
            "technical_name": "pdt",
            "display_name": "PDT",
            "odoo_target": "18.0",
            "version": "18.0.1.0.0",
            "models": [
                {
                    "name": "pdt.item",
                    "description": "Item",
                    "fields": [
                        {"name": "sdt", "string": "SĐT", "type": "Integer", "widget": "phone"},
                    ],
                }
            ],
        }
        errs = generator.validate_spec(bad_spec)
        self.assertTrue(any("OwlError" in e and "widget 'phone'" in e for e in errs), errs)
        warns = generator.analyze_spec_warnings(bad_spec)
        self.assertIn("PHONE_AS_INTEGER", {w["code"] for w in warns})
        self.assertEqual(generator._smart_field_widget({"name": "sdt", "type": "Integer", "widget": "phone"}), "")

        good_spec = json.loads(json.dumps(bad_spec))
        good_spec["models"][0]["fields"][0]["type"] = "Char"
        self.assertEqual(generator.validate_spec(good_spec), [])

    def test_list_view_strips_form_only_widgets(self):
        self.assertEqual(generator._smart_field_widget({"name": "status", "type": "Selection", "widget": "radio"}, for_list=True), ' widget="badge" decoration-info="True"')
        self.assertEqual(generator._smart_field_widget({"name": "state", "type": "Selection", "widget": "statusbar"}, for_list=True), ' widget="badge" decoration-info="True"')
        self.assertEqual(generator._smart_field_widget({"name": "avatar", "type": "Binary", "widget": "image"}, for_list=True), "")
        self.assertIn('widget="image"', generator._smart_field_widget({"name": "avatar", "type": "Binary", "widget": "image"}, for_list=False))

    def test_inherit_view_ref_default_and_required_error(self):
        sale_spec = {
            "technical_name": "salex",
            "display_name": "Sale Ext",
            "odoo_target": "18.0",
            "version": "18.0.1.0.0",
            "depends": "base, sale",
            "models": [
                {
                    "name": "sale.order",
                    "model_mode": "inherit",
                    "fields": [{"name": "x_note", "string": "Note", "type": "Char"}],
                }
            ],
        }
        self.assertEqual(generator.validate_spec(sale_spec), [])
        files = generator.generate_module_files(sale_spec)
        xml = files["views/sale_order_views.xml"].decode("utf-8")
        self.assertIn('ref="sale.view_order_form"', xml)

        custom_inh = json.loads(json.dumps(sale_spec))
        custom_inh["models"][0]["name"] = "custom.unknown"
        errs = generator.validate_spec(custom_inh)
        self.assertTrue(any("inherit_view_ref" in e for e in errs), errs)

    def test_monetary_on_transient_wizard_and_inherit(self):
        wiz_spec = {
            "technical_name": "wizmoney",
            "display_name": "Wiz Money",
            "odoo_target": "18.0",
            "version": "18.0.1.0.0",
            "models": [
                {
                    "name": "wizmoney.dlg",
                    "model_mode": "transient",
                    "description": "Dialog",
                    "fields": [{"name": "amount", "string": "Amount", "type": "Monetary"}],
                }
            ],
        }
        wfiles = generator.generate_module_files(wiz_spec)
        self.assertIn("currency_id = fields.Many2one", wfiles["models/wizmoney_dlg.py"].decode("utf-8"))
        self.assertIn('<field name="currency_id" invisible="1"/>', wfiles["views/wizmoney_dlg_views.xml"].decode("utf-8"))

        inh_spec = {
            "technical_name": "salemoney",
            "display_name": "Sale Money",
            "odoo_target": "18.0",
            "version": "18.0.1.0.0",
            "depends": "base, sale",
            "models": [
                {
                    "name": "sale.order",
                    "model_mode": "inherit",
                    "fields": [{"name": "x_bonus", "string": "Bonus", "type": "Monetary"}],
                }
            ],
        }
        ifiles = generator.generate_module_files(inh_spec)
        self.assertNotIn("currency_id = fields.Many2one", ifiles["models/sale_order.py"].decode("utf-8"))

    def test_one2many_inverse_validation(self):
        spec = {
            "technical_name": "o2mmod",
            "display_name": "O2M Mod",
            "odoo_target": "18.0",
            "version": "18.0.1.0.0",
            "models": [
                {
                    "name": "o2mmod.dept",
                    "fields": [
                        {"name": "name", "string": "Name", "type": "Char"},
                        {"name": "emp_ids", "string": "Emps", "type": "One2many", "options": "o2mmod.emp, dept_id"},
                    ],
                },
                {
                    "name": "o2mmod.emp",
                    "fields": [
                        {"name": "name", "string": "Name", "type": "Char"},
                    ],
                },
            ],
        }
        errs = generator.validate_spec(spec)
        self.assertTrue(any("Many2one" in e and "dept_id" in e for e in errs), errs)

        spec["models"][1]["fields"].append(
            {"name": "dept_id", "string": "Dept", "type": "Many2one", "options": "o2mmod.dept"}
        )
        self.assertEqual(generator.validate_spec(spec), [])

    def test_many2one_demo_xmlid_validation(self):
        spec = {
            "technical_name": "m2odemo",
            "display_name": "M2O Demo",
            "odoo_target": "18.0",
            "version": "18.0.1.0.0",
            "models": [
                {
                    "name": "m2odemo.dept",
                    "fields": [{"name": "name", "string": "Name", "type": "Char", "required": True}],
                    "demo_rows": [{"name": "Nhân sự"}],
                },
                {
                    "name": "m2odemo.emp",
                    "fields": [
                        {"name": "name", "string": "Name", "type": "Char", "required": True},
                        {"name": "dept_id", "string": "Dept", "type": "Many2one", "options": "m2odemo.dept", "required": True},
                    ],
                    "demo_rows": [{"name": "An", "dept_id": "Phòng Nhân sự"}],
                },
            ],
        }
        errs = generator.validate_spec(spec)
        self.assertTrue(any("XML ID" in e for e in errs), errs)

        spec["models"][1]["demo_rows"][0]["dept_id"] = "demo_m2odemo_dept_1"
        self.assertEqual(generator.validate_spec(spec), [])

    def test_new_error_traps_validation_and_view_guards(self):
        bad = {
            "technical_name": "trapx",
            "display_name": "Trap X",
            "depends": "base, BadDep",
            "odoo_target": "18.0",
            "version": "18.0.1.0.0",
            "models": [
                {
                    "name": "trapx.item",
                    "rec_name": "pic",
                    "order": "name random",
                    "sequence_prefix": "TX-",
                    "sequence_field": "num",
                    "fields": [
                        {"name": "name", "string": "Name", "type": "Char"},
                        {"name": "num", "string": "Num", "type": "Integer"},
                        {"name": "pic", "string": "Pic", "type": "Binary"},
                        {"name": "sel", "string": "Sel", "type": "Selection", "options": "a:A, a:Dup, bad'k:Bad"},
                        {"name": "ref", "string": "Ref", "type": "Many2one", "options": "bad model"},
                        {"name": "calc", "string": "Calc", "type": "Float", "compute_expr": "rec.num * 2"},
                    ],
                    "buttons": [
                        {"name": "go", "label": "Go 1"},
                        {"name": "go", "label": "Go 2"},
                    ],
                }
            ],
        }
        errs = "\n".join(generator.validate_spec(bad))
        self.assertIn("Depends 'BadDep'", errs)
        self.assertIn("sequence_field 'num'", errs)
        self.assertIn("bị trùng lặp", errs)
        self.assertIn("dấu nháy", errs)
        self.assertIn("bad model", errs)
        self.assertIn("_rec_name 'pic'", errs)
        self.assertIn("cú pháp sắp xếp", errs)
        warns = {w["code"] for w in generator.analyze_spec_warnings(bad)}
        self.assertIn("COMPUTE_MISSING_DEPENDS", warns)

        # View guards: hidden state still declared in list; hidden depends_on parent still declared in form
        guard_spec = {
            "technical_name": "guardv",
            "display_name": "Guard View",
            "odoo_target": "18.0",
            "version": "18.0.1.0.0",
            "models": [
                {
                    "name": "guardv.item",
                    "fields": [
                        {"name": "name", "string": "Name", "type": "Char", "show_in_list": True},
                        {"name": "state", "string": "State", "type": "Selection", "options": "draft:Draft, done:Done", "show_in_list": False},
                        {"name": "parent_id", "string": "Parent", "type": "Many2one", "options": "res.partner", "layout_zone": "hidden"},
                        {"name": "child_id", "string": "Child", "type": "Many2one", "options": "res.partner", "depends_on": "parent_id"},
                    ],
                }
            ],
        }
        gfiles = generator.generate_module_files(guard_spec)
        gxml = gfiles["views/guardv_item_views.xml"].decode("utf-8")
        self.assertIn('<field name="state" column_invisible="True"/>', gxml)
        self.assertIn('<field name="parent_id" invisible="1"/>', gxml)

    def test_demo_files_topological_sort_child_before_parent(self):
        spec = {
            "technical_name": "topod",
            "display_name": "Topo Demo",
            "odoo_target": "18.0",
            "version": "18.0.1.0.0",
            "demo_mode": "data",
            "models": [
                {
                    "name": "topod.emp",
                    "fields": [
                        {"name": "name", "string": "Name", "type": "Char", "required": True},
                        {"name": "dept_id", "string": "Dept", "type": "Many2one", "options": "topod.dept"},
                    ],
                    "demo_rows": [{"name": "An", "dept_id": "demo_topod_dept_1"}],
                },
                {
                    "name": "topod.dept",
                    "fields": [{"name": "name", "string": "Name", "type": "Char", "required": True}],
                    "demo_rows": [{"name": "NS"}],
                },
            ],
        }
        files = generator.generate_module_files(spec)
        manifest = files["__manifest__.py"].decode("utf-8")
        idx_dept = manifest.index("data/topod_dept_demo.xml")
        idx_emp = manifest.index("data/topod_emp_demo.xml")
        self.assertLess(idx_dept, idx_emp)

    def test_all_presets_generate_cleanly_for_odoo18(self):
        self.assertEqual(len(presets.PRESET_CATALOG), 8)
        for item in presets.PRESET_CATALOG:
            spec = presets.get_preset(item["key"])
            spec["odoo_target"] = "18.0"
            spec["version"] = "18.0.1.0.0"
            self.assertEqual(generator.validate_spec(spec), [], f"{item['key']} (18.0)")
            if item["key"] != "kiemtra2":
                self.assertEqual(generator.analyze_spec_warnings(spec), [], f"{item['key']} (18.0)")
            files = generator.generate_module_files(spec)
            self.assertIn("__manifest__.py", files, f"{item['key']} (18.0)")

    def test_security_roles_3tier_and_custom_acl_matrix(self):
        spec = {
            "technical_name": "sec3",
            "display_name": "Sec 3 Tier",
            "odoo_target": "18.0",
            "version": "18.0.1.0.0",
            "security_mode": "roles_3tier",
            "models": [
                {
                    "name": "sec3.doc",
                    "description": "Doc",
                    "fields": [{"name": "name", "string": "Name", "type": "Char", "required": True}],
                }
            ],
        }
        self.assertEqual(generator.validate_spec(spec), [])
        files = generator.generate_module_files(spec)
        sxml = files["security/security.xml"].decode("utf-8")
        csv_txt = files["security/ir.model.access.csv"].decode("utf-8")
        self.assertIn('id="group_sec3_viewer"', sxml)
        self.assertIn('id="group_sec3_user"', sxml)
        self.assertIn('id="group_sec3_manager"', sxml)
        self.assertIn("ref('base.group_user')", sxml)
        self.assertIn("ref('group_sec3_viewer')", sxml)
        self.assertIn("ref('base.user_admin')", sxml)
        self.assertIn("access_sec3_doc_viewer,access_sec3_doc_viewer,model_sec3_doc,group_sec3_viewer,1,0,0,0", csv_txt)
        self.assertIn("access_sec3_doc_user,access_sec3_doc_user,model_sec3_doc,group_sec3_user,1,1,1,0", csv_txt)
        self.assertIn("access_sec3_doc_manager,access_sec3_doc_manager,model_sec3_doc,group_sec3_manager,1,1,1,1", csv_txt)

        # Custom roles + ACL matrix override
        custom = json.loads(json.dumps(spec))
        custom["security_mode"] = "custom"
        custom["security_roles"] = [
            {"key": "student", "name": "Sinh viên", "implied_keys": "", "assign_admin": False},
            {"key": "dean", "name": "Trưởng khoa", "implied_keys": "student", "assign_admin": True},
        ]
        custom["security_acl"] = {
            "sec3.doc": {"student": {"r": True, "w": False, "c": True, "d": False}}
        }
        self.assertEqual(generator.validate_spec(custom), [])
        cfiles = generator.generate_module_files(custom)
        ccsv = cfiles["security/ir.model.access.csv"].decode("utf-8")
        self.assertIn("access_sec3_doc_student,access_sec3_doc_student,model_sec3_doc,group_sec3_student,1,0,1,0", ccsv)

        # Cycle detection in implied_keys
        cyc = json.loads(json.dumps(custom))
        cyc["security_roles"][0]["implied_keys"] = "dean"
        errs = "\n".join(generator.validate_spec(cyc))
        self.assertIn("vòng lặp", errs)

    def test_security_record_rules_and_multi_company(self):
        spec = {
            "technical_name": "ruletest",
            "display_name": "Rule Test",
            "odoo_target": "18.0",
            "version": "18.0.1.0.0",
            "security_mode": "roles",
            "models": [
                {
                    "name": "ruletest.own",
                    "description": "Own",
                    "record_rule_mode": "own_only",
                    "fields": [{"name": "name", "string": "Name", "type": "Char"}],
                },
                {
                    "name": "ruletest.assigned",
                    "description": "Assigned",
                    "record_rule_mode": "read_all_write_own",
                    "fields": [
                        {"name": "name", "string": "Name", "type": "Char"},
                        {"name": "user_id", "string": "Owner", "type": "Many2one", "options": "res.users"},
                    ],
                },
                {
                    "name": "ruletest.mc",
                    "description": "MultiComp",
                    "record_rule_mode": "multi_company",
                    "fields": [{"name": "name", "string": "Name", "type": "Char"}],
                },
            ],
            "record_rules": [
                {
                    "model": "ruletest.own",
                    "name": "Custom active rule",
                    "role_key": "user",
                    "domain": "[('create_uid', '=', user.id)]",
                    "r": True, "w": False, "c": False, "d": False,
                }
            ],
        }
        self.assertEqual(generator.validate_spec(spec), [])
        files = generator.generate_module_files(spec)
        sxml = files["security/security.xml"].decode("utf-8")
        self.assertIn('<data noupdate="1">', sxml)
        self.assertIn("('create_uid', '=', user.id)", sxml)
        self.assertIn("('user_id', '=', user.id)", sxml)
        self.assertIn("company_ids", sxml)
        self.assertIn("rule_ruletest_own_custom_1", sxml)
        self.assertIn("company_id = fields.Many2one('res.company'", files["models/ruletest_mc.py"].decode("utf-8"))
        self.assertIn('<field name="company_id" groups="base.group_multi_company"/>', files["views/ruletest_mc_views.xml"].decode("utf-8"))

        bad_dom = json.loads(json.dumps(spec))
        bad_dom["record_rules"][0]["domain"] = "[('a', ="
        self.assertTrue(any("cú pháp domain" in e for e in generator.validate_spec(bad_dom)))

    def test_security_menu_button_field_groups_and_validation(self):
        spec = {
            "technical_name": "grptest",
            "display_name": "Grp Test",
            "odoo_target": "18.0",
            "version": "18.0.1.0.0",
            "security_mode": "roles",
            "root_menu_groups": "user",
            "models": [
                {
                    "name": "grptest.item",
                    "description": "Item",
                    "menu_groups": "manager",
                    "fields": [
                        {"name": "name", "string": "Name", "type": "Char", "required": True},
                        {"name": "secret_note", "string": "Secret", "type": "Char", "required": True, "groups": "manager"},
                    ],
                    "buttons": [
                        {"name": "approve", "label": "Duyệt", "groups": "manager"},
                    ],
                }
            ],
        }
        self.assertEqual(generator.validate_spec(spec), [])
        warns = {w["code"] for w in generator.analyze_spec_warnings(spec)}
        self.assertIn("SENSITIVE_REQUIRED_FIELD", warns)
        files = generator.generate_module_files(spec)
        self.assertIn("groups='grptest.group_grptest_manager'", files["models/grptest_item.py"].decode("utf-8"))
        self.assertIn('groups="grptest.group_grptest_manager"', files["views/grptest_item_views.xml"].decode("utf-8"))
        menu_xml = files["views/menu.xml"].decode("utf-8")
        self.assertIn('groups="grptest.group_grptest_user"', menu_xml)
        self.assertIn('groups="grptest.group_grptest_manager"', menu_xml)

        bad_grp = json.loads(json.dumps(spec))
        bad_grp["models"][0]["buttons"][0]["groups"] = "ghost_role"
        self.assertTrue(any("ghost_role" in e for e in generator.validate_spec(bad_grp)))


class TestTier1Tier2AndLogo(unittest.TestCase):
    def test_project_milestone_preset_odoo18(self):
        for target in ("18.0",):
            spec = presets.get_preset("project_milestone")
            spec["odoo_target"] = target
            spec["version"] = f"{target}.1.0.0"
            self.assertEqual(generator.validate_spec(spec), [], f"Errors on {target}")
            self.assertEqual(generator.analyze_spec_warnings(spec), [], f"Warnings on {target}")

            files = generator.generate_module_files(spec)
            for k, v in files.items():
                if k.endswith(".py"):
                    ast.parse(v.decode("utf-8"))
                elif k.endswith(".xml"):
                    ET.fromstring(v.decode("utf-8"))

            proj_xml = files["views/project_ms_project_views.xml"].decode("utf-8")
            proj_py = files["models/project_ms_project.py"].decode("utf-8")
            ms_xml = files["views/project_ms_milestone_views.xml"].decode("utf-8")
            ms_py = files["models/project_ms_milestone.py"].decode("utf-8")
            cron_xml = files["data/project_ms_milestone_cron.xml"].decode("utf-8")
            menu_xml = files["views/menu.xml"].decode("utf-8")
            wiz_py = files["models/project_ms_report_wizard.py"].decode("utf-8")
            manifest = ast.literal_eval(files["__manifest__.py"].decode("utf-8"))

            # Manifest includes cron XML
            self.assertIn("data/project_ms_milestone_cron.xml", manifest["data"])

            # Graph primary + extra_graphs views, actions, and menus
            self.assertIn('type="bar" stacked="1"', proj_xml)
            self.assertIn('type="pie"', proj_xml)
            self.assertIn('type="line" stacked="0"', proj_xml)
            self.assertIn('interval="month"', proj_xml)
            self.assertIn("action_project_ms_project_graph_extra_1", menu_xml)
            self.assertIn("action_project_ms_project_graph_extra_2", menu_xml)
            self.assertLess(
                proj_xml.index('id="view_project_ms_project_search"'),
                proj_xml.index('id="action_project_ms_project_graph_extra_1"'),
            )

            # Pivot 2D + measures + display_quantity
            self.assertIn('display_quantity="1"', proj_xml)
            self.assertIn('type="col"', proj_xml)
            self.assertIn('<field name="budget" type="measure"/>', proj_xml)
            self.assertIn('<field name="progress" type="measure"/>', proj_xml)

            # List aggregates, optional columns, widgets, search date filter
            self.assertIn('sum="Tổng Ngân sách"', proj_xml)
            self.assertIn('avg="TB Tiến độ (%)"', proj_xml)
            self.assertIn('widget="progressbar"', proj_xml)
            self.assertIn('widget="remaining_days"', proj_xml)
            self.assertIn('widget="priority"', ms_xml)
            self.assertIn('optional="hide"', ms_xml)
            self.assertIn('date="date_deadline"', ms_xml)

            # Kanban group_by & progressbar, Calendar stop/color/mode, Activity view
            self.assertIn('default_group_by="state"', proj_xml)
            self.assertIn('<progressbar field="state"', proj_xml)
            self.assertIn('date_stop="date_deadline"', ms_xml)
            self.assertIn('color="project_id"', ms_xml)
            self.assertIn('mode="month"', ms_xml)
            self.assertIn("<activity ", proj_xml)
            self.assertIn("activity", proj_xml)

            # Smart Buttons (oe_button_box)
            self.assertIn('class="oe_button_box"', proj_xml)
            self.assertIn('widget="statinfo"', proj_xml)
            self.assertIn("milestones_count = fields.Integer", proj_py)
            self.assertIn("def action_open_milestones(self):", proj_py)

            # Cron Odoo 18 vs 16 numbercall compatibility
            self.assertIn("def _cron_check_overdue(self):", ms_py)
            if target == "18.0":
                self.assertNotIn("numbercall", cron_xml)
                self.assertIn("'view_mode': 'list,form'", proj_py)
                self.assertIn("'view_mode': 'pivot,graph,list,form'", wiz_py)
            else:
                self.assertIn('<field name="numbercall">-1</field>', cron_xml)
                self.assertIn("'view_mode': 'tree,form'", proj_py)
                self.assertIn("'view_mode': 'pivot,graph,tree,form'", wiz_py)

            # Report filter wizard dynamic domain
            self.assertIn("domain.append(('date_deadline', '>=', self.date_from))", wiz_py)
            self.assertIn("domain.append(('date_deadline', '<=', self.date_to))", wiz_py)
            self.assertIn("domain.append(('project_id', '=', self.project_id.id))", wiz_py)

    def test_tier1_tier2_validation_errors(self):
        bad = {
            "technical_name": "badt12",
            "display_name": "Bad",
            "odoo_target": "18.0",
            "version": "18.0.1.0.0",
            "models": [
                {
                    "name": "badt12.item",
                    "description": "Item",
                    "enable_chatter": False,
                    "enable_activity": True,
                    "graph_type": "radar",
                    "fields": [
                        {"name": "name", "string": "Name", "type": "Char", "list_aggregate": "sum"},
                    ],
                    "crons": [
                        {"name": "bad_py", "interval_number": 1, "interval_type": "days", "action_type": "custom", "code": "if ("},
                    ],
                }
            ],
        }
        errs = generator.validate_spec(bad)
        self.assertTrue(any("enable_activity" in e for e in errs), errs)
        self.assertTrue(any("radar" in e for e in errs), errs)
        self.assertTrue(any("list_aggregate" in e for e in errs), errs)
        self.assertTrue(any("cron 'bad_py'" in e for e in errs), errs)

    def test_new_widgets_allowed_in_list_and_form(self):
        for w, ftype in [("progressbar", "Integer"), ("remaining_days", "Date"), ("priority", "Selection"), ("handle", "Integer")]:
            self.assertIn(f'widget="{w}"', generator._smart_field_widget({"name": "x", "type": ftype, "widget": w}, for_list=True))
            self.assertIn(f'widget="{w}"', generator._smart_field_widget({"name": "x", "type": ftype, "widget": w}, for_list=False))

    def test_index_html_has_odoo_svg_logo_and_favicon(self):
        html_path = os.path.join(BASE_DIR, "index.html")
        with open(html_path, "r", encoding="utf-8") as f:
            html = f.read()
        self.assertIn('rel="icon" type="image/svg+xml"', html)
        self.assertIn('class="odoo-logo-svg"', html)
        self.assertNotIn('class="brand-icon"', html)


class TestTier3Dashboard(unittest.TestCase):
    def test_project_milestone_dashboard_odoo18(self):
        for target in ("18.0",):
            spec = presets.get_preset("project_milestone")
            spec["odoo_target"] = target
            spec["version"] = f"{target}.1.0.0"
            self.assertEqual(generator.validate_spec(spec), [], f"Errors on {target}")
            files = generator.generate_module_files(spec)
            for rel in (
                "views/dashboard_action.xml",
                "static/src/dashboard/dashboard.css",
                "static/src/dashboard/dashboard.js",
                "static/src/dashboard/dashboard.xml",
            ):
                self.assertIn(rel, files, f"Missing {rel}")

            manifest = ast.literal_eval(files["__manifest__.py"].decode("utf-8"))
            self.assertIn("web", manifest["depends"])
            self.assertIn("views/dashboard_action.xml", manifest["data"])
            self.assertIn("web.assets_backend", manifest["assets"])
            self.assertEqual(
                manifest["assets"]["web.assets_backend"],
                [
                    "project_ms/static/src/dashboard/dashboard.css",
                    "project_ms/static/src/dashboard/dashboard.js",
                    "project_ms/static/src/dashboard/dashboard.xml",
                ],
            )
            menu_xml = files["views/menu.xml"].decode("utf-8")
            self.assertIn("menu_project_ms_dashboard", menu_xml)
            self.assertIn("action_project_ms_dashboard", menu_xml)

            djs = files["static/src/dashboard/dashboard.js"].decode("utf-8")
            dxml = files["static/src/dashboard/dashboard.xml"].decode("utf-8")
            ET.fromstring(dxml)
            ET.fromstring(files["views/dashboard_action.xml"].decode("utf-8"))
            self.assertIn('registry.category("actions").add("project_ms.dashboard"', djs)
            if target == "18.0":
                self.assertIn('loadBundle("web.chartjs_lib")', djs)
                self.assertIn('"listViewType": "list"', djs)
            else:
                self.assertIn('loadJS("/web/static/lib/Chart/Chart.js")', djs)
                self.assertIn('"listViewType": "tree"', djs)

    def test_all_11_chart_types_and_node_syntax_check(self):
        import shutil

        all_types = sorted(generator.VALID_DASHBOARD_CHART_TYPES)
        self.assertEqual(len(all_types), 11)
        charts = []
        for ct in all_types:
            if ct == "scatter":
                charts.append({"title": f"Chart {ct}", "model": "ch11.rec", "type": ct, "x_field": "val_a", "y_field": "val_b"})
            elif ct == "stacked_bar":
                charts.append({"title": f"Chart {ct}", "model": "ch11.rec", "type": ct, "group_by": "cat", "col_field": "state", "measure_field": "val_a"})
            elif ct == "mixed":
                charts.append({"title": f"Chart {ct}", "model": "ch11.rec", "type": ct, "group_by": "cat", "measure_field": "val_a", "measure_field_2": "val_b"})
            else:
                charts.append({"title": f"Chart {ct}", "model": "ch11.rec", "type": ct, "group_by": "cat", "measure_field": "val_a"})

        spec = {
            "technical_name": "ch11",
            "display_name": "11 Charts",
            "odoo_target": "18.0",
            "version": "18.0.1.0.0",
            "models": [
                {
                    "name": "ch11.rec",
                    "description": "Rec",
                    "fields": [
                        {"name": "name", "string": "Name", "type": "Char", "required": True},
                        {"name": "cat", "string": "Cat", "type": "Selection", "options": "a:A, b:B"},
                        {"name": "state", "string": "State", "type": "Selection", "options": "draft:Draft, done:Done"},
                        {"name": "val_a", "string": "Val A", "type": "Float"},
                        {"name": "val_b", "string": "Val B", "type": "Integer"},
                    ],
                }
            ],
            "dashboard": {
                "enabled": True,
                "title": "All 11 Charts",
                "kpis": [{"label": "Total", "model": "ch11.rec", "aggregate": "sum", "field": "val_a"}],
                "charts": charts,
            },
        }
        self.assertEqual(generator.validate_spec(spec), [])
        files = generator.generate_module_files(spec)
        djs = files["static/src/dashboard/dashboard.js"].decode("utf-8")
        for ct in all_types:
            self.assertIn(f'"type": "{ct}"', djs)

        node_bin = shutil.which("node")
        if node_bin:
            with tempfile.NamedTemporaryFile(mode="w", suffix=".mjs", encoding="utf-8", delete=False) as tf:
                tf.write(djs)
                tmp_path = tf.name
            try:
                p = subprocess.run([node_bin, "--check", tmp_path], capture_output=True, text=True)
                self.assertEqual(p.returncode, 0, p.stderr)
            finally:
                os.remove(tmp_path)

    def test_dashboard_validation_errors(self):
        bad = {
            "technical_name": "baddash",
            "display_name": "Bad Dash",
            "odoo_target": "18.0",
            "version": "18.0.1.0.0",
            "models": [
                {
                    "name": "baddash.item",
                    "description": "Item",
                    "fields": [
                        {"name": "name", "string": "Name", "type": "Char"},
                        {"name": "amt", "string": "Amt", "type": "Float"},
                    ],
                }
            ],
            "dashboard": {
                "enabled": True,
                "kpis": [{"label": "Bad KPI", "model": "baddash.item", "aggregate": "count", "domain": "[('a', =" }],
                "charts": [
                    {"title": "BadType", "model": "baddash.item", "type": "sunburst", "group_by": "name"},
                    {"title": "NoCol", "model": "baddash.item", "type": "stacked_bar", "group_by": "name"},
                    {"title": "NoM2", "model": "baddash.item", "type": "mixed", "group_by": "name", "measure_field": "amt"},
                    {"title": "BadScat", "model": "baddash.item", "type": "scatter", "x_field": "name", "y_field": "amt"},
                ],
                "timeline": {"enabled": True, "model": "baddash.item", "date_start": "name", "date_stop": "amt"},
            },
        }
        errs = generator.validate_spec(bad)
        self.assertTrue(any("cú pháp domain" in e for e in errs), errs)
        self.assertTrue(any("sunburst" in e for e in errs), errs)
        self.assertTrue(any("stacked_bar" in e for e in errs), errs)
        self.assertTrue(any("mixed" in e for e in errs), errs)
        self.assertTrue(any("scatter" in e for e in errs), errs)
        self.assertTrue(any("date_start" in e for e in errs), errs)

    def test_cleanup_removes_stale_dashboard_assets(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = presets.get_preset("project_milestone")
            target, _ = generator.write_module_to_dir(spec, tmp, overwrite=True)
            js_path = os.path.join(target, "static", "src", "dashboard", "dashboard.js")
            self.assertTrue(os.path.isfile(js_path))
            spec["dashboard"]["enabled"] = False
            generator.write_module_to_dir(spec, tmp, overwrite=True)
            self.assertFalse(os.path.exists(js_path))

    def test_index_html_has_dashboard_builder_and_11_chart_types(self):
        html_path = os.path.join(BASE_DIR, "index.html")
        with open(html_path, "r", encoding="utf-8") as f:
            html = f.read()
        self.assertIn('id="dashboardDrawer"', html)
        for ct in generator.VALID_DASHBOARD_CHART_TYPES:
            self.assertIn(f'"{ct}"', html, ct)

    def test_dashboard_js_has_chart_v2_adapter_for_odoo18(self):
        import shutil

        node_bin = shutil.which("node")
        spec = presets.get_preset("project_milestone")
        spec["odoo_target"] = "18.0"
        spec["version"] = "18.0.1.0.0"
        files = generator.generate_module_files(spec)
        djs = files["static/src/dashboard/dashboard.js"].decode("utf-8")
        self.assertIn("adaptConfigForChartV2(ChartLib, config)", djs)
        self.assertIn('config.type = "horizontalBar"', djs)
        self.assertIn("outOpts.cutoutPercentage", djs)
        if node_bin:
            with tempfile.NamedTemporaryFile(mode="w", suffix=".mjs", encoding="utf-8", delete=False) as tf:
                tf.write(djs)
                tmp_path = tf.name
            try:
                p = subprocess.run([node_bin, "--check", tmp_path], capture_output=True, text=True)
                self.assertEqual(p.returncode, 0, p.stderr)
            finally:
                os.remove(tmp_path)

    def test_preflight_db_cache_reuses_single_query_until_invalidated(self):
        spec = presets.get_preset("demo_clean")
        calls = []

        def fake_psql(db_container, db_name, sql, timeout=12):
            calls.append(sql)
            return True, "M|base|installed\nT|res_partner|"

        docker_ops._invalidate_docker_caches()
        with mock.patch.object(docker_ops, "_resolve_containers", return_value=({"docker_running": True}, "odoo18-app", "odoo18-db")), \
             mock.patch.object(docker_ops, "_run_psql", side_effect=fake_psql):
            docker_ops.preflight_check_odoo_db(spec, "", db_name="odoo18_demo")
            docker_ops.preflight_check_odoo_db(spec, "", db_name="odoo18_demo")
            self.assertEqual(len(calls), 1, calls)
            docker_ops.preflight_check_odoo_db(spec, "", db_name="odoo18_demo", force_refresh=True)
            self.assertEqual(len(calls), 2, calls)
            docker_ops._invalidate_docker_caches()
            docker_ops.preflight_check_odoo_db(spec, "", db_name="odoo18_demo")
            self.assertEqual(len(calls), 3, calls)


class TestHardeningAuditFixes(unittest.TestCase):
    def test_deploy_passes_no_http_max_cron_and_retries_serialization(self):
        calls = []

        def fake_run(cmd, timeout=30):
            calls.append(cmd)
            if "test" in cmd:
                return 0, ""
            if "restart" in cmd:
                return 0, "restarted"
            # Fail first install attempt with SerializationFailure, succeed on retry
            odoo_attempts = [c for c in calls if "odoo" in c]
            if len(odoo_attempts) == 1:
                return 1, "psycopg2.errors.SerializationFailure: could not serialize access due to concurrent update"
            return 0, "Modules loaded."

        with mock.patch.object(docker_ops, "_run", side_effect=fake_run), \
             mock.patch.object(docker_ops, "get_docker_status", return_value={"docker_running": True, "default_odoo_container": "odoo18-app", "default_db_container": ""}), \
             mock.patch.object(docker_ops, "inspect_container_env", return_value={}), \
             mock.patch.object(docker_ops.time, "sleep"):
            ok, out = docker_ops.deploy_module_to_odoo("project_ms", "odoo18_demo", "upgrade", container_name="odoo18-app")

        self.assertTrue(ok, out)
        odoo_cmds = [c for c in calls if "odoo" in c]
        self.assertEqual(len(odoo_cmds), 2)
        for cmd in odoo_cmds:
            self.assertIn("--no-http", cmd)
            self.assertIn("--max-cron-threads=0", cmd)

    def test_sql_force_cleanup_deletes_tier2_and_tier3_metadata(self):
        captured = []

        def fake_psql(db_container, db_name, sql, timeout=12):
            captured.append(sql)
            return True, ""

        with mock.patch.object(docker_ops, "_run_psql", side_effect=fake_psql):
            ok, _ = docker_ops._sql_force_cleanup_module("odoo18-db", "odoo18_demo", "project_ms", ["project_ms_project"])
        self.assertTrue(ok)
        joined = " ".join(captured)
        for tbl in ("ir_cron", "ir_act_server", "ir_act_client", "ir_sequence", "ir_rule", "res_groups", "ir_module_category"):
            self.assertIn(f"DELETE FROM {tbl}", joined, tbl)

    def test_server_csrf_lan_token_and_body_size_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            port = 18981
            tok = "test_lan_secret_123"
            proc = subprocess.Popen(
                [sys.executable, os.path.join(BASE_DIR, "server.py"), "--no-browser", "--port", str(port), "--addons-dir", tmp, "--token", tok],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
            )
            base = f"http://127.0.0.1:{port}"
            try:
                ready = False
                for _ in range(30):
                    try:
                        with urllib.request.urlopen(base + "/api/health", timeout=1) as r:
                            if r.status == 200:
                                ready = True
                                break
                    except Exception:
                        time.sleep(0.15)
                self.assertTrue(ready)

                # 1. GET /api/presets without token -> 401
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(base + "/api/presets", timeout=3)
                self.assertEqual(ctx.exception.code, 401)
                ctx.exception.close()

                # 2. GET /api/presets with valid X-OMS-Token -> 200
                req_ok = urllib.request.Request(base + "/api/presets", headers={"X-OMS-Token": tok})
                with urllib.request.urlopen(req_ok, timeout=3) as r:
                    self.assertEqual(r.status, 200)

                # 3. POST with spoofed cross-origin -> 403
                req_csrf = urllib.request.Request(
                    base + "/api/preview",
                    data=b"{}",
                    headers={"Content-Type": "application/json", "Origin": "https://evil.example", "X-OMS-Token": tok},
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req_csrf, timeout=3)
                self.assertEqual(ctx.exception.code, 403)
                ctx.exception.close()

                # 4. POST with oversized Content-Length -> 413
                import http.client
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.putrequest("POST", "/api/preview")
                conn.putheader("Content-Type", "application/json")
                conn.putheader("X-OMS-Token", tok)
                conn.putheader("Content-Length", str(server.MAX_BODY_BYTES + 10))
                conn.endheaders()
                resp = conn.getresponse()
                resp.read()
                conn.close()
                self.assertEqual(resp.status, 413)
            finally:
                try:
                    urllib.request.urlopen(
                        urllib.request.Request(
                            base + "/api/shutdown",
                            data=b"{}",
                            headers={"Content-Type": "application/json", "X-OMS-Token": tok},
                        ),
                        timeout=2,
                    ).read()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=5)
                except Exception:
                    proc.terminate()
                if proc.stdout:
                    proc.stdout.close()
                if proc.stderr:
                    proc.stderr.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
