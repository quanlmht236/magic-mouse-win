@echo off
title MagicTouch Win - Apple Magic Mouse 2 (2015) Driver
cd /d "%~dp0"

echo ============================================================
echo   MagicTouch Win - Apple Magic Mouse 2 (2015 / A1657)
echo   Windows Companion Driver + Web Control Panel
echo ============================================================
echo.

where python >nul 2>nul
if %errorlevel% neq 0 (
    echo [LOI] Khong tim thay Python 3. Hay cai Python 3.10+ tu https://python.org
    echo       Nho tich chon "Add Python to PATH" khi cai dat.
    pause
    exit /b 1
)

if not exist ".venv" (
    echo [1/3] Dang tao moi truong ao Python (.venv)...
    python -m venv .venv
)

call .venv\Scripts\activate.bat

echo [2/3] Dang kiem tra thu vien (hidapi, websockets)...
pip install -q -r driver\requirements.txt

echo [3/3] Dang khoi dong Companion Driver tai http://127.0.0.1:8765 ...
echo       Giu cua so nay chay nen de su dung cu chi toan he thong Windows.
echo.

start "" "http://127.0.0.1:8765"
python driver\server.py
pause
