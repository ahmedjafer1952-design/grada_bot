Option Explicit
Dim sh, fso, dir, silent, page, i
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = dir
silent = False
If WScript.Arguments.Count > 0 Then
  If LCase(WScript.Arguments(0)) = "/silent" Then silent = True
End If
page = "http://localhost:5000/"
If WScript.Arguments.Count > 1 Then page = "http://localhost:5000" & WScript.Arguments(1)

Function IsUp()
  On Error Resume Next
  Dim http
  Set http = CreateObject("MSXML2.ServerXMLHTTP.6.0")
  http.setTimeouts 1000, 1000, 2000, 2000
  http.Open "GET", "http://127.0.0.1:5000/login", False
  http.Send
  IsUp = (Err.Number = 0 And http.Status = 200)
  Err.Clear
End Function

If Not IsUp() Then
  sh.Run "cmd /c """ & dir & "\server.bat""", 0, False
  sh.Run "cmd /c """ & dir & "\bot.bat""", 0, False
  For i = 1 To 40
    WScript.Sleep 500
    If IsUp() Then Exit For
  Next
End If
If Not silent Then sh.Run page
