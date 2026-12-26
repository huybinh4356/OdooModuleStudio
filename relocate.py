"""Copy Odoo Workspace Studio cleanly to another folder (e.g. %LOCALAPPDATA%\\OdooWorkspace or USB)."""
import argparse
import os
import shutil

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

COPY_FILES = [
    "server.py",
    "generator.py",
    "db.py",
    "docker_ops.py",
    "presets.py",
    "index.html",
    "requirements.txt",
    "Start.bat",
    "Start_Background.bat",
    "Stop_Background.bat",
    "Start_LAN.bat",
    "start_mac_linux.sh",
    "Move_Tool.bat",
    "Dockerfile",
    "docker-compose.yml",
    "build_exe.bat",
    "README.md",
    "package.py",
    "relocate.py",
    "test_generator.py",
]


def default_target_dir() -> str:
    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(local_app, "OdooWorkspace")
    return os.path.join(os.path.expanduser("~"), "odoo-workspace")


def relocate(target_dir: str, move_db: bool = False) -> tuple[str, list[str]]:
    dest = os.path.abspath(os.path.expanduser(target_dir))
    if os.path.normcase(dest) == os.path.normcase(BASE_DIR):
        raise ValueError("Thư mục đích trùng với thư mục hiện tại.")

    os.makedirs(dest, exist_ok=True)
    copied = []
    for name in COPY_FILES:
        src = os.path.join(BASE_DIR, name)
        if not os.path.isfile(src):
            continue
        dst = os.path.join(dest, name)
        if name.endswith(".sh"):
            with open(src, "rb") as f:
                data = f.read().replace(b"\r\n", b"\n")
            with open(dst, "wb") as f:
                f.write(data)
            try:
                os.chmod(dst, 0o755)
            except OSError:
                pass
        else:
            shutil.copy2(src, dst)
        copied.append(name)

    if move_db:
        src_db = os.path.join(BASE_DIR, "module_gen_data.db")
        if os.path.isfile(src_db):
            shutil.copy2(src_db, os.path.join(dest, "module_gen_data.db"))
            copied.append("module_gen_data.db")

    return dest, copied


def main():
    parser = argparse.ArgumentParser(description="Chuyển Odoo Workspace Studio sang thư mục khác.")
    parser.add_argument("target_dir", nargs="?", default="", help="Thư mục đích")
    parser.add_argument("--move-db", action="store_true", help="Copy kèm dữ liệu mẫu SQLite (module_gen_data.db)")
    args = parser.parse_args()

    target = args.target_dir.strip() or default_target_dir()
    dest, copied = relocate(target, move_db=args.move_db)
    print("=" * 56)
    print(f"[OK] Đã chuyển {len(copied)} file sang: {dest}")
    print("Khi chạy Start.bat (hoặc start_mac_linux.sh) tại thư mục mới,")
    print("công cụ sẽ tự động dò thư mục addons/ của Odoo Docker trên máy!")
    print("=" * 56)


if __name__ == "__main__":
    main()
