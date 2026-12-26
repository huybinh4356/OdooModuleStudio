@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
cd /d "%~dp0"

set "DEFAULT_DEST=%LOCALAPPDATA%\OdooWorkspace"
echo ========================================
echo   Chuyen Odoo Workspace Studio sang thu muc khac
echo ========================================
echo.
set /p "TARGET_DIR=Nhap thu muc dich (Enter de dung %DEFAULT_DEST%): "
if "%TARGET_DIR%"=="" set "TARGET_DIR=%DEFAULT_DEST%"

python relocate.py "%TARGET_DIR%" --move-db
if errorlevel 1 (
    echo [LOI] Khong chuyen duoc. Kiem tra lai Python va duong dan dich.
    pause
    exit /b 1
)

echo.
echo Ban co the mo "%TARGET_DIR%\Start.bat" de chay tu thu muc moi.
pause
endlocal
