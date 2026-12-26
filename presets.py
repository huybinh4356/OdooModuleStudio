"""Built-in Odoo module preset templates covering common exam & production patterns."""
import copy


def _m(
    name: str,
    description: str,
    menu_name: str = "",
    *,
    model_mode: str = "new",
    rec_name: str = "name",
    order: str = "",
    editable_list: str = "",
    access_mode: str = "full",
    record_rule_mode: str = "none",
    menu_groups: str = "",
    inherit_view_ref: str = "",
    inherit_xpath_expr: str = "//sheet",
    inherit_xpath_pos: str = "inside",
    enable_kanban: bool = False,
    enable_chatter: bool = False,
    enable_activity: bool = False,
    enable_pivot: bool = False,
    enable_graph: bool = False,
    enable_pdf_report: bool = False,
    kanban_group_by: str = "",
    kanban_progressbar: bool = False,
    calendar_date_field: str = "",
    calendar_date_stop: str = "",
    calendar_color_field: str = "",
    calendar_mode: str = "",
    graph_type: str = "bar",
    graph_stacked: bool = False,
    graph_row_field: str = "",
    graph_col_field: str = "",
    graph_interval: str = "",
    graph_measure_field: str = "",
    extra_graphs: list | None = None,
    pivot_row_field: str = "",
    pivot_col_field: str = "",
    pivot_interval: str = "",
    pivot_measure_fields: str = "",
    pivot_display_quantity: bool = False,
    sequence_prefix: str = "",
    sequence_padding: int = 4,
    sequence_field: str = "name",
    constraints: list | None = None,
    crons: list | None = None,
    smart_buttons: list | None = None,
    wizard_target_model: str = "",
    wizard_date_field: str = "",
    wizard_view_mode: str = "",
    fields: list | None = None,
    buttons: list | None = None,
    demo_rows: list | None = None,
) -> dict:
    d = {
        "name": name,
        "model_mode": model_mode,
        "description": description,
        "menu_name": menu_name or description,
        "rec_name": rec_name,
        "order": order,
        "editable_list": editable_list,
        "access_mode": access_mode,
        "record_rule_mode": record_rule_mode,
        "menu_groups": menu_groups,
        "inherit_view_ref": inherit_view_ref,
        "inherit_xpath_expr": inherit_xpath_expr,
        "inherit_xpath_pos": inherit_xpath_pos,
        "enable_kanban": enable_kanban,
        "enable_chatter": enable_chatter,
        "enable_pivot": enable_pivot,
        "enable_graph": enable_graph,
        "enable_pdf_report": enable_pdf_report,
        "calendar_date_field": calendar_date_field,
        "sequence_prefix": sequence_prefix,
        "sequence_padding": sequence_padding,
        "sequence_field": sequence_field,
        "constraints": constraints or [],
        "fields": fields or [],
        "buttons": buttons or [],
        "demo_rows": demo_rows or [],
    }
    if enable_activity:
        d["enable_activity"] = True
    if kanban_group_by:
        d["kanban_group_by"] = kanban_group_by
    if kanban_progressbar:
        d["kanban_progressbar"] = True
    if calendar_date_stop:
        d["calendar_date_stop"] = calendar_date_stop
    if calendar_color_field:
        d["calendar_color_field"] = calendar_color_field
    if calendar_mode:
        d["calendar_mode"] = calendar_mode
    if graph_type and graph_type != "bar":
        d["graph_type"] = graph_type
    if graph_stacked:
        d["graph_stacked"] = True
    if graph_row_field:
        d["graph_row_field"] = graph_row_field
    if graph_col_field:
        d["graph_col_field"] = graph_col_field
    if graph_interval:
        d["graph_interval"] = graph_interval
    if graph_measure_field:
        d["graph_measure_field"] = graph_measure_field
    if extra_graphs:
        d["extra_graphs"] = extra_graphs
    if pivot_row_field:
        d["pivot_row_field"] = pivot_row_field
    if pivot_col_field:
        d["pivot_col_field"] = pivot_col_field
    if pivot_interval:
        d["pivot_interval"] = pivot_interval
    if pivot_measure_fields:
        d["pivot_measure_fields"] = pivot_measure_fields
    if pivot_display_quantity:
        d["pivot_display_quantity"] = True
    if crons:
        d["crons"] = crons
    if smart_buttons:
        d["smart_buttons"] = smart_buttons
    if wizard_target_model:
        d["wizard_target_model"] = wizard_target_model
    if wizard_date_field:
        d["wizard_date_field"] = wizard_date_field
    if wizard_view_mode:
        d["wizard_view_mode"] = wizard_view_mode
    return d


def _f(
    name: str,
    string: str,
    ftype: str = "Char",
    *,
    required: bool = False,
    unique: bool = False,
    readonly: bool = False,
    default: str = "",
    help_text: str = "",
    options: str = "",
    depends_on: str = "",
    depends_target_field: str = "",
    compute_depends: str = "",
    compute_expr: str = "",
    widget: str = "",
    groups: str = "",
    list_aggregate: str = "",
    list_optional: str = "",
) -> dict:
    d = {
        "name": name,
        "string": string,
        "type": ftype,
        "required": required,
        "unique": unique,
        "readonly": readonly,
        "default": default,
        "help": help_text,
        "options": options,
    }
    if depends_on:
        d["depends_on"] = depends_on
    if depends_target_field:
        d["depends_target_field"] = depends_target_field
    if compute_depends:
        d["compute_depends"] = compute_depends
    if compute_expr:
        d["compute_expr"] = compute_expr
    if widget:
        d["widget"] = widget
    if groups:
        d["groups"] = groups
    if list_aggregate:
        d["list_aggregate"] = list_aggregate
    if list_optional:
        d["list_optional"] = list_optional
    return d


KIEMTRA2_PRESET = {
    "technical_name": "kiemtra2",
    "display_name": "0915995_NguyenThiAn",
    "author": "Nguyễn Thị An",
    "odoo_target": "18.0",
    "version": "18.0.0.1",
    "website": "https://www.google.com.vn/",
    "category": "Hệ thống thông tin",
    "summary": "Thực hành lập trình Odoo",
    "description": "Học lập trình Odoo - Hệ quản trị doanh nghiệp điện tử ERP",
    "license": "LGPL-3",
    "depends": "base",
    "root_menu_name": "Nguyễn Thị An",
    "demo_mode": "data",
    "overwrite": True,
    "models": [
        {
            "name": "phong",
            "description": "Phòng ban",
            "menu_name": "Quản lý phòng",
            "rec_name": "name",
            "order": "depid asc",
            "editable_list": "",
            "access_mode": "full",
            "enable_kanban": False,
            "fields": [
                _f("name", "Tên phòng", "Char", required=True),
                _f("depid", "Mã phòng", "Integer", required=True, unique=True, help_text="Mã định danh duy nhất của phòng"),
            ],
            "buttons": [],
            "demo_rows": [
                {"name": "Nhân sự", "depid": "100"},
                {"name": "Kế hoạch", "depid": "120"},
            ],
        },
        {
            "name": "nhanvien",
            "description": "Nhân viên",
            "menu_name": "Quản lý nhân viên",
            "rec_name": "name",
            "order": "empid asc",
            "editable_list": "",
            "access_mode": "full",
            "enable_kanban": False,
            "fields": [
                _f("name", "Họ và tên", "Char", required=True),
                _f("empid", "Mã nhân viên", "Integer", required=True, unique=True, help_text="Mã số nhân viên / MSSV"),
                _f("gender", "Giới tính", "Selection", default="Nam", options="Nam, Nữ"),
                _f("phone", "Điện thoại", "Char"),
            ],
            "buttons": [],
            "demo_rows": [
                {"name": "Nguyễn Thị An", "empid": "915995", "gender": "Nữ", "phone": "0900000000"},
                {"name": "Nguyễn Thị Hoa", "empid": "11111", "gender": "Nữ", "phone": "0901111111"},
                {"name": "Bùi Văn Bình", "empid": "22222", "gender": "Nam", "phone": "0902222222"},
            ],
        },
    ],
}

DEMO_STUDIO_PRESET = {
    "technical_name": "studio_demo",
    "display_name": "Odoo Studio Demo - Quản lý Nhân sự",
    "author": "Odoo Module Studio",
    "odoo_target": "18.0",
    "version": "18.0.1.0.0",
    "website": "",
    "category": "Human Resources",
    "summary": "Module demo chuẩn không xung đột sinh từ Odoo Module Studio",
    "description": "Quản lý phòng ban và nhân viên có prefix namespace, Chatter, sequence tự động, ràng buộc lương, phân quyền đa cấp và báo cáo PDF.",
    "license": "LGPL-3",
    "depends": "base",
    "root_menu_name": "Studio Demo HR",
    "demo_mode": "data",
    "security_mode": "roles",
    "application": True,
    "overwrite": True,
    "models": [
        _m(
            "studio_demo.department",
            "Phòng ban",
            order="code asc",
            fields=[
                _f("code", "Mã phòng", "Char", required=True, unique=True),
                _f("name", "Tên phòng ban", "Char", required=True),
                _f("manager_name", "Trưởng phòng", "Char"),
                _f("active", "Đang hoạt động", "Boolean", default="True"),
            ],
            demo_rows=[
                {"code": "PB-NS", "name": "Phòng Nhân sự", "manager_name": "Nguyễn Minh Anh", "active": "True"},
                {"code": "PB-KT", "name": "Phòng Kỹ thuật", "manager_name": "Trần Quốc Bảo", "active": "True"},
            ],
        ),
        _m(
            "studio_demo.employee",
            "Nhân viên",
            order="code asc",
            enable_kanban=True,
            enable_chatter=True,
            enable_pivot=True,
            enable_pdf_report=True,
            sequence_prefix="NV-",
            sequence_padding=4,
            sequence_field="code",
            constraints=[
                {"field": "salary", "condition": "rec.salary < 0", "message": "Mức lương không được âm!"},
            ],
            fields=[
                _f("code", "Mã nhân viên", "Char", unique=True, readonly=True),
                _f("name", "Họ và tên", "Char", required=True),
                _f("department_id", "Phòng ban", "Many2one", required=True, options="studio_demo.department"),
                _f("email", "Email", "Char", unique=True),
                _f("salary", "Mức lương", "Monetary"),
                _f("state", "Trạng thái", "Selection", default="draft", options="draft:Thử việc, active:Chính thức, done:Nghỉ việc"),
            ],
            buttons=[
                {"name": "confirm", "label": "Xác nhận chính thức", "target_state": "active", "visible_states": "draft"},
                {"name": "mark_done", "label": "Nghỉ việc", "target_state": "done", "visible_states": "active"},
            ],
            demo_rows=[
                {"name": "Lê Hoàng Nam", "department_id": "demo_studio_demo_department_1", "email": "nam.le@demo.local", "salary": "18000000", "state": "active"},
                {"name": "Phạm Thu Hà", "department_id": "demo_studio_demo_department_2", "email": "ha.pham@demo.local", "salary": "24000000", "state": "draft"},
            ],
        ),
    ],
}

SALES_ORDER_KIT_PRESET = {
    "technical_name": "sales_kit",
    "display_name": "Quản lý Bán hàng & Đơn hàng",
    "author": "Odoo Module Studio",
    "odoo_target": "18.0",
    "version": "18.0.1.0.0",
    "website": "",
    "category": "Sales",
    "summary": "Master-Detail One2many, tính tổng tiền tự động, Calendar/Pivot/Graph/PDF",
    "description": "Bộ mẫu đơn bán hàng gồm Sản phẩm, Đơn hàng và Chi tiết đơn hàng có computed field, workflow duyệt đơn, Chatter và báo cáo PDF.",
    "license": "LGPL-3",
    "depends": "base",
    "root_menu_name": "Bán hàng (Kit)",
    "demo_mode": "data",
    "security_mode": "basic",
    "application": True,
    "overwrite": True,
    "models": [
        _m(
            "sales_kit.product",
            "Sản phẩm",
            order="code asc",
            enable_kanban=True,
            constraints=[
                {"field": "price", "condition": "rec.price < 0", "message": "Đơn giá sản phẩm không được âm!"},
            ],
            fields=[
                _f("code", "Mã SP", "Char", required=True, unique=True),
                _f("name", "Tên sản phẩm", "Char", required=True),
                _f("category", "Nhóm hàng", "Selection", default="hw", options="hw:Phần cứng, sw:Phần mềm, sv:Dịch vụ"),
                _f("price", "Đơn giá", "Monetary", required=True),
                _f("active", "Đang bán", "Boolean", default="True"),
            ],
            demo_rows=[
                {"code": "SP01", "name": "Laptop Văn phòng 14\"", "category": "hw", "price": "15500000", "active": "True"},
                {"code": "SP02", "name": "Gói bảo trì 12 tháng", "category": "sv", "price": "2500000", "active": "True"},
            ],
        ),
        _m(
            "sales_kit.order",
            "Đơn bán hàng",
            order="name desc",
            enable_chatter=True,
            enable_pivot=True,
            enable_graph=True,
            enable_pdf_report=True,
            calendar_date_field="order_date",
            sequence_prefix="DH-",
            sequence_padding=4,
            sequence_field="name",
            fields=[
                _f("name", "Số đơn hàng", "Char", unique=True, readonly=True),
                _f("customer_name", "Khách hàng", "Char", required=True),
                _f("phone", "Số điện thoại", "Char"),
                _f("order_date", "Ngày đặt hàng", "Date", required=True),
                _f("total_amount", "Tổng tiền", "Monetary", compute_depends="line_ids.subtotal", compute_expr="sum(rec.line_ids.mapped('subtotal'))"),
                _f("state", "Trạng thái", "Selection", default="draft", options="draft:Nháp, confirmed:Đã duyệt, done:Hoàn tất, cancel:Đã hủy"),
                _f("line_ids", "Chi tiết đơn hàng", "One2many", options="sales_kit.order.line, order_id"),
                _f("note", "Ghi chú", "Text"),
            ],
            buttons=[
                {"name": "confirm", "label": "Duyệt đơn", "target_state": "confirmed", "visible_states": "draft"},
                {"name": "done", "label": "Hoàn tất", "target_state": "done", "visible_states": "confirmed"},
                {"name": "cancel", "label": "Hủy đơn", "target_state": "cancel", "visible_states": "draft, confirmed"},
            ],
            demo_rows=[
                {"customer_name": "Công ty TNHH Sao Việt", "phone": "0903111222", "order_date": "2026-12-20", "state": "confirmed"},
            ],
        ),
        _m(
            "sales_kit.order.line",
            "Chi tiết đơn hàng",
            rec_name="product_id",
            order="id asc",
            editable_list="bottom",
            constraints=[
                {"field": "qty", "condition": "rec.qty <= 0", "message": "Số lượng phải lớn hơn 0!"},
            ],
            fields=[
                _f("order_id", "Đơn hàng", "Many2one", required=True, options="sales_kit.order"),
                _f("product_id", "Sản phẩm", "Many2one", required=True, options="sales_kit.product"),
                _f("qty", "Số lượng", "Float", required=True, default="1"),
                _f("unit_price", "Đơn giá", "Monetary", required=True),
                _f("subtotal", "Thành tiền", "Monetary", compute_depends="qty, unit_price", compute_expr="(rec.qty or 0.0) * (rec.unit_price or 0.0)"),
            ],
            demo_rows=[
                {"order_id": "demo_sales_kit_order_1", "product_id": "demo_sales_kit_product_1", "qty": "2", "unit_price": "15500000"},
                {"order_id": "demo_sales_kit_order_1", "product_id": "demo_sales_kit_product_2", "qty": "1", "unit_price": "2500000"},
            ],
        ),
    ],
}

LIBRARY_MGMT_PRESET = {
    "technical_name": "library_mgmt",
    "display_name": "Quản lý Thư viện & Mượn trả sách",
    "author": "Odoo Module Studio",
    "odoo_target": "18.0",
    "version": "18.0.1.0.0",
    "website": "",
    "category": "Education",
    "summary": "Quản lý đầu sách, phiếu mượn trả, Calendar và ràng buộc ngày trả",
    "description": "Mẫu quản lý thư viện với sequence phiếu mượn PM-, kiểm tra hạn trả >= ngày mượn, SĐT kiểu Char và Chatter theo dõi.",
    "license": "LGPL-3",
    "depends": "base",
    "root_menu_name": "Thư viện",
    "demo_mode": "data",
    "security_mode": "basic",
    "application": True,
    "overwrite": True,
    "models": [
        _m(
            "library_mgmt.book",
            "Đầu sách",
            order="code asc",
            enable_kanban=True,
            constraints=[
                {"field": "quantity", "condition": "rec.quantity < 0", "message": "Số lượng tồn kho không được âm!"},
            ],
            fields=[
                _f("code", "Mã sách", "Char", required=True, unique=True),
                _f("name", "Tên sách", "Char", required=True),
                _f("author_name", "Tác giả", "Char", required=True),
                _f("category", "Thể loại", "Selection", default="gt", options="gt:Giáo trình, vh:Văn học, kh:Khoa học"),
                _f("quantity", "Số lượng tồn", "Integer", default="1"),
            ],
            demo_rows=[
                {"code": "MS001", "name": "Lập trình Python cơ bản", "author_name": "Nguyễn Văn A", "category": "gt", "quantity": "15"},
                {"code": "MS002", "name": "Thiết kế hệ thống ERP", "author_name": "Trần Thị B", "category": "gt", "quantity": "8"},
            ],
        ),
        _m(
            "library_mgmt.loan",
            "Phiếu mượn sách",
            order="name desc",
            enable_chatter=True,
            calendar_date_field="due_date",
            sequence_prefix="PM-",
            sequence_padding=4,
            sequence_field="name",
            constraints=[
                {"field": "due_date", "condition": "rec.borrow_date and rec.due_date and rec.due_date < rec.borrow_date", "message": "Hạn trả không được nhỏ hơn ngày mượn!"},
            ],
            fields=[
                _f("name", "Mã phiếu", "Char", unique=True, readonly=True),
                _f("borrower_name", "Người mượn", "Char", required=True),
                _f("phone", "Số điện thoại", "Char"),
                _f("book_id", "Đầu sách", "Many2one", required=True, options="library_mgmt.book"),
                _f("borrow_date", "Ngày mượn", "Date", required=True),
                _f("due_date", "Hạn trả", "Date", required=True),
                _f("state", "Trạng thái", "Selection", default="draft", options="draft:Chờ duyệt, borrowing:Đang mượn, done:Đã trả, overdue:Quá hạn"),
            ],
            buttons=[
                {"name": "lend", "label": "Cho mượn", "target_state": "borrowing", "visible_states": "draft"},
                {"name": "return_book", "label": "Đã trả sách", "target_state": "done", "visible_states": "borrowing, overdue"},
            ],
            demo_rows=[
                {"borrower_name": "Nguyễn Hoàng Minh", "phone": "0912345678", "book_id": "demo_library_mgmt_book_1", "borrow_date": "2026-12-10", "due_date": "2026-12-24", "state": "borrowing"},
            ],
        ),
    ],
}

STUDENT_MGMT_PRESET = {
    "technical_name": "student_mgmt",
    "display_name": "Quản lý Sinh viên, Khoa & Lớp học",
    "author": "Odoo Module Studio",
    "odoo_target": "18.0",
    "version": "18.0.1.0.0",
    "website": "",
    "category": "Education",
    "summary": "Lọc liên cấp Khoa → Lớp (depends_on), tính GPA tự động, báo cáo PDF",
    "description": "Mẫu quản lý sinh viên minh họa dropdown phụ thuộc cha-con (chọn Khoa chỉ hiện Lớp thuộc Khoa đó), ràng buộc điểm 0..10 và thống kê Pivot.",
    "license": "LGPL-3",
    "depends": "base",
    "root_menu_name": "Quản lý Sinh viên",
    "demo_mode": "data",
    "security_mode": "basic",
    "application": True,
    "overwrite": True,
    "models": [
        _m(
            "student_mgmt.faculty",
            "Khoa",
            order="code asc",
            fields=[
                _f("code", "Mã khoa", "Char", required=True, unique=True),
                _f("name", "Tên khoa", "Char", required=True),
            ],
            demo_rows=[
                {"code": "CNTT", "name": "Công nghệ Thông tin"},
                {"code": "KT", "name": "Kinh tế"},
            ],
        ),
        _m(
            "student_mgmt.classroom",
            "Lớp hành chính",
            order="code asc",
            fields=[
                _f("code", "Mã lớp", "Char", required=True, unique=True),
                _f("name", "Tên lớp", "Char", required=True),
                _f("faculty_id", "Khoa", "Many2one", required=True, options="student_mgmt.faculty"),
            ],
            demo_rows=[
                {"code": "CNTT-K18A", "name": "Kỹ thuật phần mềm K18A", "faculty_id": "demo_student_mgmt_faculty_1"},
                {"code": "KT-K18B", "name": "Quản trị kinh doanh K18B", "faculty_id": "demo_student_mgmt_faculty_2"},
            ],
        ),
        _m(
            "student_mgmt.student",
            "Sinh viên",
            order="student_code asc",
            enable_kanban=True,
            enable_pivot=True,
            enable_pdf_report=True,
            constraints=[
                {"field": "score_mid", "condition": "rec.score_mid < 0 or rec.score_mid > 10", "message": "Điểm giữa kỳ phải nằm trong khoảng 0 đến 10!"},
                {"field": "score_final", "condition": "rec.score_final < 0 or rec.score_final > 10", "message": "Điểm cuối kỳ phải nằm trong khoảng 0 đến 10!"},
            ],
            fields=[
                _f("student_code", "MSSV", "Char", required=True, unique=True),
                _f("name", "Họ và tên", "Char", required=True),
                _f("faculty_id", "Khoa", "Many2one", required=True, options="student_mgmt.faculty"),
                _f("classroom_id", "Lớp học", "Many2one", required=True, options="student_mgmt.classroom", depends_on="faculty_id", depends_target_field="faculty_id"),
                _f("phone", "Số điện thoại", "Char"),
                _f("score_mid", "Điểm giữa kỳ", "Float", default="0"),
                _f("score_final", "Điểm cuối kỳ", "Float", default="0"),
                _f("gpa", "Điểm tổng kết", "Float", compute_depends="score_mid, score_final", compute_expr="round((rec.score_mid or 0.0) * 0.4 + (rec.score_final or 0.0) * 0.6, 2)"),
            ],
            demo_rows=[
                {"student_code": "SV001", "name": "Trần Anh Tuấn", "faculty_id": "demo_student_mgmt_faculty_1", "classroom_id": "demo_student_mgmt_classroom_1", "phone": "0981112223", "score_mid": "8.0", "score_final": "9.0"},
                {"student_code": "SV002", "name": "Đỗ Mai Linh", "faculty_id": "demo_student_mgmt_faculty_2", "classroom_id": "demo_student_mgmt_classroom_2", "phone": "0984445556", "score_mid": "7.5", "score_final": "8.5"},
            ],
        ),
    ],
}

WAREHOUSE_INV_PRESET = {
    "technical_name": "warehouse_inv",
    "display_name": "Quản lý Kho hàng & Nhập/Xuất",
    "author": "Odoo Module Studio",
    "odoo_target": "18.0",
    "version": "18.0.1.0.0",
    "website": "",
    "category": "Inventory",
    "summary": "Vật tư, phiếu nhập/xuất kho, phân quyền đa cấp User/Manager, Pivot/Graph/PDF",
    "description": "Mẫu quản lý kho gọn nhẹ với mã phiếu tự động KHO-, kiểm tra số lượng dương, luồng duyệt 2 bước và phân quyền security.xml.",
    "license": "LGPL-3",
    "depends": "base",
    "root_menu_name": "Kho hàng",
    "demo_mode": "data",
    "security_mode": "roles_3tier",
    "application": True,
    "overwrite": True,
    "models": [
        _m(
            "warehouse_inv.item",
            "Vật tư / Hàng hóa",
            order="sku asc",
            enable_kanban=True,
            constraints=[
                {"field": "qty_on_hand", "condition": "rec.qty_on_hand < 0", "message": "Số lượng tồn không được âm!"},
            ],
            fields=[
                _f("sku", "Mã SKU", "Char", required=True, unique=True),
                _f("name", "Tên vật tư", "Char", required=True),
                _f("unit", "Đơn vị", "Selection", default="pcs", options="pcs:Cái, box:Hộp, kg:Kg"),
                _f("qty_on_hand", "Tồn kho", "Float", default="0"),
                _f("unit_cost", "Giá vốn", "Monetary", groups="manager"),
            ],
            demo_rows=[
                {"sku": "VT-01", "name": "Bàn phím cơ USB", "unit": "pcs", "qty_on_hand": "40", "unit_cost": "650000"},
                {"sku": "VT-02", "name": "Giấy in A4 (5 ram)", "unit": "box", "qty_on_hand": "25", "unit_cost": "380000"},
            ],
        ),
        _m(
            "warehouse_inv.slip",
            "Phiếu Nhập/Xuất kho",
            order="name desc",
            record_rule_mode="own_only",
            enable_chatter=True,
            enable_pivot=True,
            enable_graph=True,
            enable_pdf_report=True,
            calendar_date_field="slip_date",
            sequence_prefix="KHO-",
            sequence_padding=4,
            sequence_field="name",
            constraints=[
                {"field": "qty", "condition": "rec.qty <= 0", "message": "Số lượng nhập/xuất phải lớn hơn 0!"},
            ],
            fields=[
                _f("name", "Mã phiếu", "Char", unique=True, readonly=True),
                _f("slip_type", "Loại phiếu", "Selection", required=True, default="in", options="in:Nhập kho, out:Xuất kho"),
                _f("item_id", "Vật tư", "Many2one", required=True, options="warehouse_inv.item"),
                _f("qty", "Số lượng", "Float", required=True, default="1"),
                _f("slip_date", "Ngày lập phiếu", "Date", required=True),
                _f("state", "Trạng thái", "Selection", default="draft", options="draft:Nháp, confirmed:Chờ xuất/nhập, done:Hoàn thành, cancel:Hủy"),
            ],
            buttons=[
                {"name": "confirm", "label": "Xác nhận", "target_state": "confirmed", "visible_states": "draft", "groups": "manager"},
                {"name": "done", "label": "Hoàn thành", "target_state": "done", "visible_states": "confirmed", "groups": "manager"},
                {"name": "cancel", "label": "Hủy", "target_state": "cancel", "visible_states": "draft, confirmed", "groups": "manager"},
            ],
            demo_rows=[
                {"slip_type": "in", "item_id": "demo_warehouse_inv_item_1", "qty": "10", "slip_date": "2026-12-22", "state": "done"},
            ],
        ),
    ],
}

CRM_PARTNER_EXT_PRESET = {
    "technical_name": "crm_partner_ext",
    "display_name": "Mở rộng Khách hàng & Wizard ghi chú",
    "author": "Odoo Module Studio",
    "odoo_target": "18.0",
    "version": "18.0.1.0.0",
    "website": "",
    "category": "Sales",
    "summary": "Kế thừa res.partner (_inherit + XPath) kèm Wizard Popup (TransientModel)",
    "description": "Mẫu mở rộng module sẵn có của Odoo (base.res.partner) bằng XPath và tạo hộp thoại Wizard ghi chú nhanh mà không phụ thuộc addon ngoài base.",
    "license": "LGPL-3",
    "depends": "base",
    "root_menu_name": "Tiện ích Khách hàng",
    "demo_mode": "data",
    "security_mode": "basic",
    "application": False,
    "overwrite": True,
    "models": [
        _m(
            "res.partner",
            "Thông tin Khách hàng mở rộng",
            model_mode="inherit",
            inherit_view_ref="base.view_partner_form",
            inherit_xpath_expr="//sheet",
            inherit_xpath_pos="inside",
            fields=[
                _f("x_customer_code", "Mã khách hàng nội bộ", "Char"),
                _f("x_vip_tier", "Hạng thành viên", "Selection", default="std", options="std:Tiêu chuẩn, silver:Bạc, gold:Vàng"),
                _f("x_zalo_phone", "SĐT Zalo", "Char"),
            ],
        ),
        _m(
            "crm_ext.quick_note_wizard",
            "Ghi chú nhanh khách hàng",
            model_mode="transient",
            rec_name="partner_id",
            fields=[
                _f("partner_id", "Khách hàng", "Many2one", required=True, options="res.partner"),
                _f("note", "Nội dung ghi chú", "Text", required=True),
            ],
        ),
    ],
}

PROJECT_MILESTONE_PRESET = {
    "technical_name": "project_ms",
    "display_name": "Quản lý Dự án & Mốc tiến độ",
    "author": "Odoo Module Studio",
    "odoo_target": "18.0",
    "version": "18.0.1.0.0",
    "website": "",
    "category": "Services/Project",
    "summary": "Biểu đồ Bar/Line/Pie, Pivot 2D, Calendar, Kanban Progressbar, Activity, ir.cron, Smart Buttons & Wizard lọc báo cáo",
    "description": "Mẫu chuẩn minh họa đầy đủ Tier 1 (Analytics & Milestones) và Tier 2 (Cron tự động, Smart Buttons, Wizard lọc báo cáo).",
    "license": "LGPL-3",
    "depends": "base",
    "root_menu_name": "Dự án & Mốc",
    "demo_mode": "data",
    "security_mode": "roles",
    "application": True,
    "overwrite": True,
    "models": [
        _m(
            "project_ms.project",
            "Dự án",
            "Danh sách dự án",
            order="code asc",
            enable_chatter=True,
            enable_activity=True,
            enable_kanban=True,
            kanban_group_by="state",
            kanban_progressbar=True,
            enable_pivot=True,
            pivot_row_field="state",
            pivot_col_field="date_deadline",
            pivot_interval="month",
            pivot_measure_fields="budget,progress",
            pivot_display_quantity=True,
            enable_graph=True,
            graph_type="bar",
            graph_stacked=True,
            graph_row_field="date_deadline",
            graph_col_field="state",
            graph_interval="month",
            graph_measure_field="budget",
            extra_graphs=[
                {
                    "label": "Biểu đồ tròn Ngân sách",
                    "type": "pie",
                    "row_field": "state",
                    "measure_field": "budget",
                },
                {
                    "label": "Xu hướng Tiến độ (Line)",
                    "type": "line",
                    "row_field": "date_deadline",
                    "interval": "month",
                    "measure_field": "progress",
                    "stacked": False,
                },
            ],
            enable_pdf_report=True,
            sequence_prefix="DA/%(year)s/",
            sequence_padding=4,
            sequence_field="code",
            smart_buttons=[
                {
                    "name": "milestones",
                    "label": "Mốc tiến độ",
                    "comodel": "project_ms.milestone",
                    "inverse_field": "project_id",
                    "icon": "fa-flag-checkered",
                }
            ],
            constraints=[
                {"field": "progress", "condition": "rec.progress < 0 or rec.progress > 100", "message": "Tiến độ phải nằm trong khoảng 0 - 100%!"},
            ],
            fields=[
                _f("code", "Mã dự án", "Char", unique=True, readonly=True),
                _f("name", "Tên dự án", "Char", required=True),
                _f("manager_id", "Quản lý dự án", "Many2one", options="res.users"),
                _f("date_start", "Ngày bắt đầu", "Date", required=True),
                _f("date_deadline", "Hạn hoàn thành", "Date", required=True, widget="remaining_days"),
                _f("budget", "Ngân sách", "Monetary", list_aggregate="sum"),
                _f("progress", "Tiến độ (%)", "Integer", default="0", widget="progressbar", list_aggregate="avg"),
                _f("state", "Trạng thái", "Selection", default="draft", options="draft:Lập kế hoạch, in_progress:Đang thực hiện, done:Hoàn thành, cancel:Đã hủy"),
                _f("milestone_ids", "Các mốc tiến độ", "One2many", options="project_ms.milestone, project_id"),
            ],
            buttons=[
                {"name": "start", "label": "Bắt đầu", "target_state": "in_progress", "visible_states": "draft"},
                {"name": "done", "label": "Hoàn thành", "target_state": "done", "visible_states": "in_progress", "groups": "manager"},
                {"name": "cancel", "label": "Hủy", "target_state": "cancel", "visible_states": "draft,in_progress", "groups": "manager"},
            ],
            demo_rows=[
                {"code": "DA/2026/0001", "name": "Triển khai ERP Nội bộ", "date_start": "2026-01-10", "date_deadline": "2026-06-30", "budget": "450000000", "progress": "65", "state": "in_progress"},
                {"code": "DA/2026/0002", "name": "Cổng Thông tin Khách hàng", "date_start": "2026-02-01", "date_deadline": "2026-05-15", "budget": "220000000", "progress": "100", "state": "done"},
                {"code": "DA/2026/0003", "name": "Tự động hóa Báo cáo KPI", "date_start": "2026-04-01", "date_deadline": "2026-08-20", "budget": "180000000", "progress": "20", "state": "draft"},
            ],
        ),
        _m(
            "project_ms.milestone",
            "Mốc tiến độ",
            "Các mốc tiến độ",
            order="date_deadline asc",
            enable_chatter=True,
            enable_activity=True,
            enable_kanban=True,
            kanban_group_by="state",
            kanban_progressbar=True,
            enable_pivot=True,
            pivot_row_field="project_id",
            pivot_col_field="state",
            pivot_measure_fields="planned_hours",
            pivot_display_quantity=True,
            enable_graph=True,
            graph_type="pie",
            graph_row_field="state",
            graph_measure_field="planned_hours",
            calendar_date_field="date_start",
            calendar_date_stop="date_deadline",
            calendar_color_field="project_id",
            calendar_mode="month",
            crons=[
                {
                    "name": "check_overdue",
                    "label": "Tự động đánh dấu mốc quá hạn",
                    "interval_number": 1,
                    "interval_type": "days",
                    "action_type": "mark_overdue",
                    "deadline_field": "date_deadline",
                    "target_state": "overdue",
                }
            ],
            fields=[
                _f("name", "Tên mốc", "Char", required=True),
                _f("project_id", "Dự án", "Many2one", required=True, options="project_ms.project"),
                _f("priority", "Ưu tiên", "Selection", default="1", options="0:Thấp, 1:Thường, 2:Cao, 3:Khẩn cấp", widget="priority"),
                _f("date_start", "Bắt đầu", "Date", required=True),
                _f("date_deadline", "Hạn chót", "Date", required=True, widget="remaining_days"),
                _f("planned_hours", "Giờ dự kiến", "Float", default="8", list_aggregate="sum"),
                _f("state", "Trạng thái", "Selection", default="planned", options="planned:Kế hoạch, in_progress:Đang làm, done:Đạt mốc, overdue:Quá hạn"),
                _f("notes", "Ghi chú", "Char", list_optional="hide"),
            ],
            buttons=[
                {"name": "start", "label": "Thực hiện", "target_state": "in_progress", "visible_states": "planned"},
                {"name": "done", "label": "Hoàn thành", "target_state": "done", "visible_states": "planned,in_progress,overdue"},
            ],
            demo_rows=[
                {"name": "Phân tích yêu cầu", "project_id": "demo_project_ms_project_1", "priority": "2", "date_start": "2026-01-10", "date_deadline": "2026-02-01", "planned_hours": "40", "state": "done", "notes": "Đã ký biên bản"},
                {"name": "Thiết kế cơ sở dữ liệu", "project_id": "demo_project_ms_project_1", "priority": "3", "date_start": "2026-02-02", "date_deadline": "2026-03-15", "planned_hours": "80", "state": "in_progress", "notes": "Đang rà soát index"},
                {"name": "Nghiệm thu giao diện", "project_id": "demo_project_ms_project_2", "priority": "1", "date_start": "2026-04-01", "date_deadline": "2026-05-15", "planned_hours": "32", "state": "done", "notes": "Khách đã xác nhận"},
                {"name": "Thiết lập dashboard KPI", "project_id": "demo_project_ms_project_3", "priority": "2", "date_start": "2026-04-10", "date_deadline": "2026-06-01", "planned_hours": "60", "state": "planned", "notes": "Chờ dữ liệu mẫu"},
            ],
        ),
        _m(
            "project_ms.report_wizard",
            "Lọc báo cáo Mốc tiến độ",
            "Lọc báo cáo Mốc",
            model_mode="transient",
            rec_name="project_id",
            wizard_target_model="project_ms.milestone",
            wizard_date_field="date_deadline",
            wizard_view_mode="pivot,graph,list,form",
            fields=[
                _f("date_from", "Từ ngày", "Date"),
                _f("date_to", "Đến ngày", "Date"),
                _f("project_id", "Dự án", "Many2one", options="project_ms.project"),
            ],
            buttons=[
                {"name": "open_report", "label": "Xem báo cáo", "target_state": "", "visible_states": ""},
            ],
        ),
    ],
    "dashboard": {
        "enabled": True,
        "title": "Tổng quan Dự án & Mốc tiến độ",
        "menu_name": "Tổng quan Dashboard",
        "kpis": [
            {"label": "Tổng Dự án", "model": "project_ms.project", "aggregate": "count", "field": "", "domain": "", "color": "primary", "icon": "fa-briefcase"},
            {"label": "Tổng Ngân sách", "model": "project_ms.project", "aggregate": "sum", "field": "budget", "domain": "", "color": "teal", "icon": "fa-money"},
            {"label": "Tổng Mốc tiến độ", "model": "project_ms.milestone", "aggregate": "count", "field": "", "domain": "", "color": "info", "icon": "fa-flag-checkered"},
            {"label": "Mốc quá hạn", "model": "project_ms.milestone", "aggregate": "count", "field": "", "domain": "[('state', '=', 'overdue')]", "color": "danger", "icon": "fa-exclamation-triangle"},
        ],
        "charts": [
            {"title": "Ngân sách theo Tháng & Trạng thái (Stacked)", "model": "project_ms.project", "type": "stacked_bar", "group_by": "date_deadline", "col_field": "state", "interval": "month", "measure_field": "budget", "aggregate": "sum", "col_span": 6},
            {"title": "Giờ dự kiến theo Trạng thái (Doughnut)", "model": "project_ms.milestone", "type": "doughnut", "group_by": "state", "measure_field": "planned_hours", "aggregate": "sum", "col_span": 6},
            {"title": "Tiến độ trung bình theo Tháng (Area)", "model": "project_ms.project", "type": "area", "group_by": "date_deadline", "interval": "month", "measure_field": "progress", "aggregate": "avg", "col_span": 6},
            {"title": "Giờ dự kiến theo Dự án (Cột ngang)", "model": "project_ms.milestone", "type": "horizontal_bar", "group_by": "project_id", "measure_field": "planned_hours", "aggregate": "sum", "col_span": 6},
            {"title": "Phân bố Mốc theo Độ ưu tiên (Radar)", "model": "project_ms.milestone", "type": "radar", "group_by": "priority", "measure_field": "", "aggregate": "count", "col_span": 6},
            {"title": "Ngân sách & Tiến độ TB (Kết hợp)", "model": "project_ms.project", "type": "mixed", "group_by": "state", "measure_field": "budget", "measure_field_2": "progress", "aggregate": "sum", "col_span": 6},
        ],
        "timeline": {
            "enabled": True,
            "title": "Lộ trình Mốc tiến độ",
            "model": "project_ms.milestone",
            "date_start": "date_start",
            "date_stop": "date_deadline",
            "progress_field": "",
            "state_field": "state",
        },
    },
}


PRESET_CATALOG = [
    {
        "key": "demo_clean",
        "label": "Nhân sự & Phòng ban (studio_demo)",
        "category": "HR",
        "description": "Prefix chuẩn, Chatter, Sequence NV-, Monetary, Roles, PDF",
        "spec": DEMO_STUDIO_PRESET,
    },
    {
        "key": "project_milestone",
        "label": "Dự án & Mốc tiến độ (project_ms)",
        "category": "Project",
        "description": "OWL Dashboard (11 kiểu biểu đồ, KPI & Timeline), Graph/Pivot 2D, Calendar, Kanban Progressbar, Activity, ir.cron, Smart Buttons & Wizard lọc",
        "spec": PROJECT_MILESTONE_PRESET,
    },
    {
        "key": "sales_order_kit",
        "label": "Bán hàng & Đơn hàng (sales_kit)",
        "category": "Sales",
        "description": "Master-Detail One2many, Compute tổng tiền, Calendar/Pivot/Graph/PDF",
        "spec": SALES_ORDER_KIT_PRESET,
    },
    {
        "key": "library_mgmt",
        "label": "Thư viện & Mượn trả sách (library_mgmt)",
        "category": "Education",
        "description": "Sequence PM-, ràng buộc hạn trả, Calendar, Chatter, Kanban",
        "spec": LIBRARY_MGMT_PRESET,
    },
    {
        "key": "student_mgmt",
        "label": "Sinh viên, Khoa & Lớp (student_mgmt)",
        "category": "Education",
        "description": "Dropdown liên cấp depends_on Khoa→Lớp, tính GPA, Pivot/PDF",
        "spec": STUDENT_MGMT_PRESET,
    },
    {
        "key": "warehouse_inv",
        "label": "Kho hàng & Nhập/Xuất (warehouse_inv)",
        "category": "Inventory",
        "description": "Sequence KHO-, 3 cấp Xem/NV/QL, Record Rule own_only, nút/giá vốn chỉ Quản lý",
        "spec": WAREHOUSE_INV_PRESET,
    },
    {
        "key": "crm_partner_ext",
        "label": "Kế thừa Khách hàng + Wizard (crm_partner_ext)",
        "category": "Extension",
        "description": "_inherit res.partner (XPath) + TransientModel popup wizard",
        "spec": CRM_PARTNER_EXT_PRESET,
    },
    {
        "key": "kiemtra2",
        "label": "Mẫu bài kiểm tra cơ bản (kiemtra2)",
        "category": "Basic",
        "description": "Mẫu phòng ban & nhân viên cơ bản (model trần để tương thích bài cũ)",
        "spec": KIEMTRA2_PRESET,
    },
]

_PRESET_MAP = {item["key"]: item["spec"] for item in PRESET_CATALOG}


def list_presets_meta() -> list[dict]:
    return [
        {
            "key": item["key"],
            "label": item["label"],
            "category": item["category"],
            "description": item["description"],
        }
        for item in PRESET_CATALOG
    ]


def get_preset(key: str) -> dict | None:
    spec = _PRESET_MAP.get(str(key or "").strip())
    return copy.deepcopy(spec) if spec is not None else None
