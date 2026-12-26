@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
cd /d "%~dp0"

where py >nul 2>nul
if not errorlevel 1 (
    py -3 server.py %*
    goto END
)

where python >nul 2>nul
if not errorlevel 1 (
    python server.py %*
    goto END
)

where python3 >nul 2>nul
if not errorlevel 1 (
    python3 server.py %*
    goto END
)

echo.
echo [LOI] Khong tim thay Python 3 tren may nay.
echo Hay cai Python 3.10+ tu https://www.python.org/downloads/ (nho tich "Add Python to PATH")
echo hoac dung ban Docker (docker compose up -d).
echo.
pause
exit /b 1

:END
if errorlevel 1 (
    echo.
    echo [LOI] Ung dung dung voi ma loi %errorlevel%.
    pause
)
endlocal
