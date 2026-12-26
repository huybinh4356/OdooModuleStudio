#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
export PYTHONUTF8=1

if command -v python3 >/dev/null 2>&1; then
  exec python3 server.py "$@"
elif command -v python >/dev/null 2>&1; then
  exec python server.py "$@"
else
  echo "[LOI] Khong tim thay Python 3. Hay cai Python 3.10+ roi thu lai."
  exit 1
fi
