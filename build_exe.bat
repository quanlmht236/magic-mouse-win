@echo off
title Build MagicTouchWin.exe (Standalone Windows App)
cd /d "%~dp0"

echo ============================================================
echo   Dong goi MagicTouchWin.exe (PyInstaller)
echo ============================================================
if not exist ".venv" (
    python -m venv .venv
)
call .venv\Scripts\activate.bat
pip install -q -r driver\requirements.txt pyinstaller

pyinstaller --noconfirm --onefile --windowed ^
  --name "MagicTouchWin" ^
  --add-data "web;web" ^
  driver\server.py

echo.
echo [XONG] File chay doc lap nam tai: dist\MagicTouchWin.exe
pause
