# Odoo Module Studio

Công cụ thiết kế, sinh code, kiểm tra xung đột và triển khai module **Odoo 18.0** (đã kiểm thử thực tế; **Odoo 16.0 đang tạm khóa** vì chưa kiểm thử trên container thực tế) với giao diện theo chuẩn màu **Odoo (`#714B67` / `#017E84`)**, chạy nền không cần giữ cửa sổ terminal, có auto-backup 2 tầng, 8 mẫu module dựng sẵn và **OWL Analytics Dashboard (Chart.js v4)**.

## Chạy nền ổn định (không sợ tắt nhầm terminal)
- **Mở ứng dụng (chạy nền)**: bấm đúp **`Start_Background.bat`** (dùng `pythonw.exe`, tự ghi log vào `server.log`, lưu PID vào `server.pid`). Nếu server đã chạy sẵn thì tự mở lại trình duyệt tới phiên cũ.
- **Tắt ứng dụng**: bấm nút **Tắt server** trên thanh trên cùng của giao diện, hoặc bấm đúp **`Stop_Background.bat`**.
- **Chạy có log trực tiếp (debug)**: bấm đúp **`Start.bat`**.

## Auto-Backup 2 tầng (chống mất dữ liệu khi rớt mạng / văng trình duyệt)
- **Tầng 1 (Trình duyệt)**: tự lưu vòng tròn 10 bản snapshot gần nhất trong `localStorage`.
- **Tầng 2 (Ổ cứng / Server)**: tự đồng bộ debounce lên `backups/autosave_latest.json` và xoay vòng 8 bản timestamp.
- Heartbeat `/api/health` báo trạng thái `● Online` / `● Mất kết nối` ngay trên navbar; khi mạng phục hồi sẽ tự đồng bộ lại. Bấm **Backup / Khôi phục** để khôi phục bất kỳ bản nào.

## 8 mẫu module dựng sẵn (`presets.py`)
- **`demo_clean`** (`studio_demo`): Nhân sự & Phòng ban (prefix chuẩn, Chatter, Sequence `NV-`, Monetary, Roles, PDF).
- **`project_milestone`** (`project_ms`): Quản lý Dự án & Mốc tiến độ — minh họa đầy đủ **Tier 1 + Tier 2 + Tier 3** (OWL Dashboard 4 KPI + 6 biểu đồ + Timeline, `extra_graphs`, Pivot 2D, Calendar, Kanban Progressbar, Activity, `ir.cron`, Smart Buttons, Wizard lọc).
- **`sales_order_kit`** (`sales_kit`): Bán hàng & Đơn hàng (Master-Detail One2many, Compute, Calendar/Pivot/Graph/PDF).
- **`library_mgmt`**: Thư viện & Mượn trả sách (Sequence `PM-`, ràng buộc hạn trả, Calendar, Chatter, Kanban).
- **`student_mgmt`**: Sinh viên, Khoa & Lớp (Dropdown liên cấp `depends_on` Khoa → Lớp, tính GPA, Pivot/PDF).
- **`warehouse_inv`**: Kho hàng & Nhập/Xuất (3 cấp phân quyền, Record Rule `own_only`, giới hạn nhóm theo nút & field).
- **`crm_partner_ext`**: Kế thừa `res.partner` (`_inherit` + XPath) + popup `TransientModel` wizard.
- **`kiemtra2`**: Mẫu cơ bản phòng ban & nhân viên.

## Tính năng Odoo hỗ trợ
- **3 loại Model**: Model mới (`_name`), Kế thừa (`_inherit` + `inherit_id` & `<xpath>`), Wizard popup (`TransientModel` + `<footer>` + `target="new"`).
- **Tier 1 — Phân tích, Bảng & Mốc tiến độ**:
  - **Graph (`<graph>`)**: `bar`, `line`, `pie`, `stacked`, nhóm thời gian (`day`/`week`/`month`/`quarter`/`year`), và **`extra_graphs`** (nhiều biểu đồ/submenu cho cùng 1 model).
  - **Pivot (`<pivot>`)**: 2 chiều `row`/`col`, `interval`, nhiều `measure`, `display_quantity`.
  - **List & Search**: tổng cột (`sum`/`avg`), ẩn/hiện cột (`optional="show|hide"`), widget (`progressbar`, `remaining_days`, `priority`, `handle`, `phone`, `email`, `url`, `boolean_toggle`, `badge`, `many2many_tags`, `monetary`), bộ lọc ngày (`<filter date="..."/>`).
  - **Milestones**: `<calendar>` (`date_stop`, `color`, `mode`), `<kanban>` (`default_group_by` + `<progressbar>`), `<activity>` (khi bật `enable_chatter`).
- **Tier 2 — Tự động hóa & Thống kê**:
  - **Scheduled Actions (`ir.cron`)**: `mark_overdue` hoặc Python `custom` (Odoo 18.0 không dùng `numbercall`).
  - **Smart Buttons (`oe_button_box`)**: tự sinh `*_count`, `_compute_*_count`, `action_open_*` (có nút *Tự lấy từ One2many*).
  - **Report Filter Wizard (`TransientModel`)**: lọc theo `date_from`/`date_to` + `Many2one` và mở thẳng Pivot/Graph/List/Form.
- **Tier 3 — OWL Analytics Dashboard (`Chart.js v4`)**:
  - Hỗ trợ **11 kiểu biểu đồ**: `bar`, `horizontal_bar`, `stacked_bar`, `line`, `area`, `pie`, `doughnut`, `polarArea`, `radar`, `scatter`, `mixed` (Cột + Đường 2 trục Y).
  - KPI cards (`count`/`sum`/`avg` kèm drill-down), chuyển đổi trực tiếp 8 kiểu biểu đồ đơn, bộ lọc Từ ngày → Đến ngày, và thanh **Timeline** lộ trình mốc tiến độ.
  - Tận dụng sẵn Chart.js v4 trong Odoo 18.0 (`web.chartjs_lib`), không cần cài thư viện ngoài.
- **Phân quyền 4 lớp (`security/security.xml` + `ir.model.access.csv`)**: 4 chế độ (`basic`, `roles`, `roles_3tier`, `custom`), ma trận ACL R/W/C/D theo Model × Vai trò, Record Rules (`own_only`, `read_all_write_own`, `multi_company`, custom `ir.rule`), và giới hạn `groups` cho menu / nút / field.
- **Kiểm soát lỗi & Dọn module cũ**:
  - Banner Preflight trực tiếp (kiểm tra lỗi kiểu dữ liệu, widget lệch kiểu `OwlError`, trùng `unique`, tiền tố model trần, xung đột bảng/dữ liệu trên DB Odoo thật).
  - Cổng tự kiểm tra trước khi xuất file (cú pháp Python/AST, `__manifest__.py`, XML và **thứ tự khai báo `ref` trong `views/*.xml`**).
  - Trình dọn module cũ an toàn tại Tab 5 (bảo vệ module lõi Odoo, xóa `base.module_<mod>` và bảng mồ côi).
- **Chatter, Sequence (`ir.sequence`), Constraints (`@api.constrains`), Monetary & Báo cáo PDF QWeb**.

## Phím tắt nhanh
- **`Ctrl + K`**: Command Palette tìm & chạy mọi lệnh.
- **`Ctrl + S`**: lưu mẫu (hoặc lưu file code khi ở Tab 2 Studio).
- **`Ctrl + Enter`**: tạo module ngay.
- **`Alt + 1..5`**: đổi nhanh giữa 5 tab.
- **`Alt + M` / `Alt + F` / `Alt + D`**: thêm Model / Field / dòng Demo và nhảy focus.
- **`Alt + H`**: bật / tắt chế độ gọn.
- **`Enter`** ở dòng cuối bảng Field / Demo: tự thêm dòng mới (bỏ qua `<textarea>`).

## Kiểm thử
```bash
python test_generator.py
```

## Hiệu năng & Stress-test đo thực tế
*Môi trường đo: Windows cục bộ (Chrome headless CDP + Python 3.11) & Docker `odoo:18.0` / `postgres:15`.*

| Hạng mục đo thực tế | Kết quả | Trạng thái |
|---|---:|---|
| Sinh code `generator.py` — `40 model × 20 field` (`800` field, `127` file) | `71.9 ms` (`4.0` validate + `67.9` gen) | Verified live |
| Live HTTP `POST /api/preview` / `download-zip` (`20m × 15f`, `300` field) | `61.5 ms` / `68.3 ms` (`49.7 KB`) | Verified live |
| Live HTTP `POST /api/preview` / `download-zip` (`40m × 20f`, `800` field) | `112.9 ms` / `101.7 ms` (`98.7 KB`) | Verified live |
| Live `POST /api/preflight` (`project_milestone`, 3m) | `1,014 ms` cold / `112.7 ms` cached | Verified live |
| Live `POST /api/preflight` (`heavy`, `20m × 15f`) | `750 ms` cold / `113.0 ms` cached | Verified live |
| Chrome DOM render (`10m × 15f` / `25m × 15f` / `40m × 15f`) | `applySpec`: `59.4` / `121.1` / `185.8 ms` (`addField`: `45.2` / `150.6` / `225.9 ms`; `9,875` / `23,795` / `37,715` nodes) | Verified live |
| Dashboard ORM trên **10,004 dòng** `project_ms.milestone` (đã rollback) | `0.9–5.4 ms` / truy vấn (`~14.3 ms` tổng 6 RPC) | Verified live |
| **2 request `deploy` đồng thời** lên `odoo18_demo` | `#1: 200 OK (7,936 ms)`, `#2: 200 OK (16,355 ms)`, **`0` lỗi `SerializationFailure`** | Verified live |

## Hạn chế hiện tại (Known Limitations)
- **Odoo 16.0 tạm khóa (`Locked / Not tested`)**: chỉ hỗ trợ và đã kiểm thử thực tế trên **Odoo 18.0**; chọn/nạp `16.0` sẽ bị chặn ở `validate_spec()` (HTTP `400`) và tự chuyển sang `18.0` trên UI vì chưa có container `odoo:16.0` để xác minh.
- **Adapter Chart.js v2 (`adaptConfigForChartV2`)**: mới kiểm tra cú pháp qua `node --check`, **chưa chạy thực tế trên Chart.js v2.x**.
- **Fallback SQL dọn cưỡng bức (`_sql_force_cleanup_module`)**: mới **unit-tested only** (chưa ép lỗi `odoo shell` để test thật đường SQL fallback trên DB có đủ metadata Tier 2/3).
- **Hiệu năng UI ở module cực lớn**: DOM JS thuần (`applySpec` / `addField`) đạt `185.8–225.9 ms` ở `40m × 15f` (`37,715` nodes, `~2.2 MB` HTML) trên Chrome headless, chưa tính thời gian vẽ layout/paint của trình duyệt thật và gõ phím liên tục trên máy cấu hình thấp — vẫn nên giữ mỗi module gọn (2–15 model).
- **Chế độ LAN (`Start_LAN.bat`)**: đã bảo vệ bằng token (`?token=...`) và kiểm tra CSRF `Origin`, nhưng vẫn chạy **HTTP thường (chưa HTTPS)** — không dùng trên Wi-Fi công cộng không tin cậy.
- **Bản `.exe`**: không đẩy kèm trong repo (`dist/` nằm trong `.gitignore`); tự build bằng `build_exe.bat` (chưa tải lên GitHub Releases).

## Tự dò `addons/`, Kho riêng (Vault) & Đóng gói đa thiết bị
- Tự động dò bind-mount Docker (kể cả đường dẫn WSL2 `/run/desktop/mnt/host/c/...` trên Windows).
- Chuyển thư mục sạch: **`Move_Tool.bat`** (hoặc `python relocate.py "<đích>" --move-db`).
- Dùng chung Wi-Fi/LAN: **`Start_LAN.bat`**.
- macOS / Linux: `chmod +x start_mac_linux.sh && ./start_mac_linux.sh`.
- Docker: `docker compose up -d --build`.
- Build `.exe` Windows: **`build_exe.bat`** (tạo `dist\OdooModuleStudio.exe` dạng 1 file duy nhất, không mở terminal, không cần cài Python, tự dùng lại cửa sổ đang chạy khi bấm mở lần 2).
- Đóng gói zip sạch (không kèm `db_config.json`, `app_settings.json`, `*.db`, `server.pid`, `server.log`, `backups/`): `python package.py`.
