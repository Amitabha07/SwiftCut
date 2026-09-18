@echo off
rem SwiftCut - double-click launcher.
rem First run installs everything into a private .venv; later runs start instantly.
setlocal
cd /d "%~dp0"

rem Prefer pythonw so no console window sticks around.
where pyw >nul 2>&1 && (
    start "" pyw -3 "%~dp0launcher.py" %*
    exit /b
)
where pythonw >nul 2>&1 && (
    start "" pythonw "%~dp0launcher.py" %*
    exit /b
)
where py >nul 2>&1 && (
    py -3 "%~dp0launcher.py" %*
    exit /b
)
where python >nul 2>&1 && (
    python "%~dp0launcher.py" %*
    exit /b
)

echo.
echo   Python 3.10 or newer was not found on this computer.
echo.
echo   Install it from https://www.python.org/downloads/
echo   and tick "Add python.exe to PATH" during setup.
echo.
pause
