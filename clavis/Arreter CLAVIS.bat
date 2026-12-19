@echo off
echo Arret de CLAVIS...
set "CLAVIS_ICI=%~dp0settings.json"
powershell -NoProfile -Command "$p = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and $_.CommandLine.Contains('clavis.overlay.app') -and $_.CommandLine.Contains($env:CLAVIS_ICI) }; if (-not $p) { 'Aucun CLAVIS en cours.' } else { $p | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; 'CLAVIS arrete.' }"
timeout /t 3 >nul
