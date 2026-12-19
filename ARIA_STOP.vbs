Set WshShell = CreateObject("WScript.Shell")
' N'arrete que l'ARIA de ce dossier
WshShell.Environment("PROCESS")("ARIA_MAIN") = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName) & "\main.py"
WshShell.Run "powershell -NoProfile -WindowStyle Hidden -Command ""Get-CimInstance Win32_Process -Filter 'Name=''python.exe'' OR Name=''pythonw.exe''' | Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($env:ARIA_MAIN, [StringComparison]::OrdinalIgnoreCase) -ge 0 } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }""", 0, False
