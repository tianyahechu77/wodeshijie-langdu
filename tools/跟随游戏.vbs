' Lightweight watcher: while Minecraft.Windows.exe is running, make sure the
' chat reader process exists; launch it when missing. ASCII-only, no admin.
Option Explicit
Dim fso, toolsDir, bat, logFile, shell, svc, col, rdr, f
Set fso = CreateObject("Scripting.FileSystemObject")
toolsDir = fso.GetParentFolderName(WScript.ScriptFullName)
bat = fso.BuildPath(toolsDir, "start_reader.bat")
logFile = fso.BuildPath(toolsDir, "watcher.log")
Set shell = CreateObject("WScript.Shell")
Set svc = GetObject("winmgmts:\\.\root\cimv2")
Do
    On Error Resume Next
    Set col = svc.ExecQuery("SELECT ProcessId FROM Win32_Process WHERE Name='Minecraft.Windows.exe'")
    If Err.Number = 0 Then
        If col.Count > 0 Then
            Set rdr = svc.ExecQuery("SELECT ProcessId FROM Win32_Process WHERE Name='pythonw.exe' AND CommandLine LIKE '%run_reader%'")
            If rdr.Count = 0 Then
                shell.Run """" & bat & """", 0, False
                Set f = fso.OpenTextFile(logFile, 8, True)
                f.WriteLine Now & "  game running, reader missing -> launched"
                f.Close
            End If
        End If
    Else
        Err.Clear
    End If
    On Error GoTo 0
    WScript.Sleep 6000
Loop
