Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
WshShell.Run """C:\Python312\pythonw.exe"" """ & WshShell.CurrentDirectory & "\main.py""", 0, False
