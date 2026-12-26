@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

if not exist "server.pid" (
    echo [INFO] Khong thay server.pid - server co the chua chay.
    pause
    exit /b 0
)

python -c "import json, os, subprocess, time, urllib.request; d=json.load(open('server.pid','r',encoding='utf-8')); pid=int(d.get('pid',0)); port=int(d.get('port',8765)); \
req=urllib.request.Request(f'http://127.0.0.1:{port}/api/shutdown', data=b'{}', headers={'Content-Type':'application/json'}); \
urllib.request.urlopen(req, timeout=2).read() if port else None" >nul 2>nul

timeout /t 1 /nobreak >nul

if exist "server.pid" (
    for /f "usebackq delims=" %%P in (`python -c "import json; print(json.load(open('server.pid'))['pid'])" 2^>nul`) do (
        taskkill /PID %%P /F >nul 2>nul
    )
    del /f /q "server.pid" >nul 2>nul
)

echo [OK] Da dung server Odoo Module Studio.
timeout /t 2 >nul
endlocal
