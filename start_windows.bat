@echo off
chcp 65001 >nul
title MagicTouch Win - Apple Magic Mouse 2 (2015) Driver
cd /d "%~dp0"

echo ============================================================
echo   MagicTouch Win - Apple Magic Mouse 2 (2015 / A1657)
echo   Windows Companion Driver + Web Control Panel
echo ============================================================
echo.

REM 1. Kiem tra Python that su (tranh bi dinh alias rong cua Windows)
set "PY_CMD="
for %%P in (python py python3) do (
    if not defined PY_CMD (
        %%P --version >nul 2>&1
        if not errorlevel 1 (
            set "PY_CMD=%%P"
        )
    )
)

if not defined PY_CMD (
    echo [LOI] Khong tim thay Python 3 dang hoat dong!
    echo       Hay mo Microsoft Store -> tim "Python 3.12" -> nhan Get / Install.
    echo       Sau khi cai xong, chay lai file start_windows.bat nay.
    echo.
    pause
    exit /b 1
)

echo [OK] Tim thay Python:
%PY_CMD% --version
echo.

REM 2. Tao moi truong ao (.venv)
if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Dang tao moi truong ao Python (.venv)...
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [CANH BAO] Khong tao duoc .venv, se chay bang Python he thong...
        set "VENV_PY=%PY_CMD%"
    ) else (
        set "VENV_PY=.venv\Scripts\python.exe"
    )
) else (
    set "VENV_PY=.venv\Scripts\python.exe"
)

echo [2/3] Dang cai dat / kiem tra thu vien (websockets, hidapi, pystray, pillow)...
echo       (Lan dau co the mat 20-60 giay, vui long cho...)
echo.
"%VENV_PY%" -m pip install --upgrade pip
"%VENV_PY%" -m pip install -r driver\requirements.txt
if errorlevel 1 (
    echo.
    echo [CANH BAO] Mot so thu vien phu chua cai duoc, dang thu cai goi toi thieu (websockets)...
    "%VENV_PY%" -m pip install websockets
)

echo.
echo [3/3] Dang khoi dong Companion Driver tai http://127.0.0.1:8765 ...
echo       Trinh duyet se tu mo sau 1-2 giay. Giu cua so nay chay nen.
echo.
"%VENV_PY%" driver\server.py

echo.
echo [THONG BAO] Driver da dung. Xem thong bao loi ben tren (neu co).
pause
