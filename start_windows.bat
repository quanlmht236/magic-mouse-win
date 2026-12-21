@echo off
title MagicTouch Win - Apple Magic Mouse 2 (2015) Driver
cd /d "%~dp0"

echo ============================================================
echo   MagicTouch Win - Apple Magic Mouse 2 (2015 / A1657)
echo ============================================================
echo.

set "PY_CMD="
python --version >nul 2>&1
if not errorlevel 1 set "PY_CMD=python"
if defined PY_CMD goto found_py

py --version >nul 2>&1
if not errorlevel 1 set "PY_CMD=py"
if defined PY_CMD goto found_py

python3 --version >nul 2>&1
if not errorlevel 1 set "PY_CMD=python3"
if defined PY_CMD goto found_py

echo [LOI] Khong tim thay Python 3!
echo Hay mo Microsoft Store -> tim Python 3.12 -> cai dat, roi chay lai.
echo.
pause
exit /b 1

:found_py
echo [OK] Tim thay Python (%PY_CMD%):
%PY_CMD% --version
echo.

set "VENV_PY=.venv\Scripts\python.exe"
if exist "%VENV_PY%" goto install_deps

echo [1/3] Dang tao moi truong ao Python (.venv)...
%PY_CMD% -m venv .venv
if not exist "%VENV_PY%" set "VENV_PY=%PY_CMD%"

:install_deps
echo [2/3] Dang cai dat thu vien (websockets, hidapi, pystray, pillow)...
"%VENV_PY%" -m pip install -r driver\requirements.txt
if errorlevel 1 "%VENV_PY%" -m pip install websockets

echo.
echo [3/3] Dang khoi dong MagicTouch Win tai http://127.0.0.1:8765 ...
echo Giu cua so nay chay nen. Nhan Ctrl+C de dung.
echo.
"%VENV_PY%" driver\server.py

echo.
echo [THONG BAO] Driver da dung.
pause
