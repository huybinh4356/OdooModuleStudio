@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

echo ========================================
echo   Dong goi OdooModuleStudio.exe
echo ========================================
python -c "import PyInstaller" >nul 2>nul
if errorlevel 1 (
    python -m pip install --upgrade pyinstaller
    if errorlevel 1 goto ERR
)

python -m PyInstaller --onefile --noconsole --clean --add-data "index.html;." --name OdooModuleStudio server.py
if errorlevel 1 goto ERR

if exist build rmdir /s /q build
if exist OdooModuleStudio.spec del /f /q OdooModuleStudio.spec

echo.
echo [OK] Da tao file: %~dp0dist\OdooModuleStudio.exe
echo Copy file nay sang may Windows bat ky de chay khong can cai Python!
pause
exit /b 0

:ERR
echo.
echo [LOI] Dong goi that bai. Kiem tra ket noi mang va Python.
pause
exit /b 1
