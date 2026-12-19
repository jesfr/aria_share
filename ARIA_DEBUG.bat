@echo off
cd /d "%~dp0"
if not exist "%~dp0.venv\Scripts\python.exe" (
    echo ARIA Share n'est pas installe. Lance d'abord INSTALLER.bat.
    pause
    exit /b 1
)
echo Lancement diagnostic ARIA...
"%~dp0.venv\Scripts\python.exe" -u "%~dp0main.py" > ARIA_DEBUG_OUTPUT.txt 2>&1
echo.
echo ===== ARIA s'est arrete (code %errorlevel%) =====
echo Sortie complete dans ARIA_DEBUG_OUTPUT.txt
pause
