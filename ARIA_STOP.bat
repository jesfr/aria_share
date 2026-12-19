@echo off
rem N'arrete que l'ARIA de ce dossier
set "ARIA_MAIN=%~dp0main.py"
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter 'Name=''python.exe'' OR Name=''pythonw.exe''' | Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($env:ARIA_MAIN, [StringComparison]::OrdinalIgnoreCase) -ge 0 } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
echo ARIA arrete.
