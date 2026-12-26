@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
cd /d "%~dp0"

where pyw >nul 2>nul
if not errorlevel 1 (
    start "" /B pyw -3 server.py --reuse-existing --log-file
    exit /b 0
)

where pythonw >nul 2>nul
if not errorlevel 1 (
    start "" /B pythonw server.py --reuse-existing --log-file
    exit /b 0
)

call "%~dp0Start.bat" --reuse-existing
endlocal
