Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
dossier = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = dossier & "\.venv\Scripts\pythonw.exe"
If Not fso.FileExists(pythonw) Then
    MsgBox "ARIA Share n'est pas installe. Lance d'abord INSTALLER.bat.", 48, "ARIA Share"
    WScript.Quit 1
End If
WshShell.CurrentDirectory = dossier
WshShell.Run """" & pythonw & """ """ & dossier & "\main.py""", 0, False
