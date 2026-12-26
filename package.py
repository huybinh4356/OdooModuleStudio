"""Build a clean, credential-free portable module_generator.zip package."""
import os
import zipfile

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_ZIP = os.path.abspath(os.path.join(BASE_DIR, "..", "module_generator.zip"))

INCLUDE_FILES = [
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

EXCLUDED_NAMES = {"db_config.json", "app_settings.json", "module_gen_data.db"}


def build_zip(out_path: str = OUT_ZIP) -> list[str]:
    added = []
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in INCLUDE_FILES:
            src = os.path.join(BASE_DIR, name)
            if not os.path.isfile(src):
                continue
            if name in EXCLUDED_NAMES:
                continue
            arcname = f"module_generator/{name}"
            if name.endswith(".sh"):
                info = zipfile.ZipInfo(arcname)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o755 << 16
                with open(src, "rb") as f:
                    data = f.read().replace(b"\r\n", b"\n")
                zf.writestr(info, data)
            else:
                zf.write(src, arcname)
            added.append(arcname)
    return added


if __name__ == "__main__":
    files = build_zip()
    size = os.path.getsize(OUT_ZIP)
    print(f"Created: {OUT_ZIP} ({size} bytes, {len(files)} files)")
    for f in files:
        print("  -", f)
