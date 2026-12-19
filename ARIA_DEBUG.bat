@echo off
cd /d "%~dp0"
echo Lancement diagnostic ARIA...
"C:\Python312\python.exe" -u "%~dp0main.py" > ARIA_DEBUG_OUTPUT.txt 2>&1
echo.
echo ===== ARIA s'est arrete (code %errorlevel%) =====
echo Sortie complete dans ARIA_DEBUG_OUTPUT.txt
pause
