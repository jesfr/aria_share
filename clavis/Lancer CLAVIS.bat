@echo off
cd /d "%~dp0"
if not exist "..\.venv\Scripts\pythonw.exe" (
    echo Lance d'abord INSTALLER.bat a la racine du dossier.
    pause
    exit /b 1
)
start "" "..\.venv\Scripts\pythonw.exe" -m clavis.overlay.app --backend rawinput --settings-file "%~dp0settings.json"
