; ملف تحديث صغير: يبدّل كود النظام بس (بدون بايثون والبيانات والإعدادات)
Unicode true
!include "MUI2.nsh"

Name "تحديث نظام مركز الأمير"
OutFile "out/AmirReception-Update.exe"
InstallDir "C:\AmirReception"
; يلكه مكان التنصيب الحقيقي من الويندوز (حتى لو نصبته على A: أو أي بارتيشن)
InstallDirRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\AmirReception" "UninstallString"
RequestExecutionLevel user
SetCompressor /SOLID lzma
BrandingText "مركز الأمير للطب البديل"
AutoCloseWindow true
ShowInstDetails nevershow

!define MUI_ICON "app\amir.ico"
; صفحة اختيار المجلد تطلع بس إذا ما لكينا النظام لحالنا
!define MUI_PAGE_CUSTOMFUNCTION_PRE DirPre
!define MUI_PAGE_CUSTOMFUNCTION_LEAVE DirLeave
!define MUI_DIRECTORYPAGE_TEXT_TOP "ما لكيت مكان النظام لحالي. اختار المجلد اللي نصبت بيه النظام (اللي بداخله مجلد python و reception)."
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Arabic"

Function .onInit
  ; إذا مو بالمكان المسجّل، نجرب الأماكن المعروفة
  IfFileExists "$INSTDIR\python\python.exe" done 0
  StrCpy $INSTDIR "C:\AmirReception"
  IfFileExists "$INSTDIR\python\python.exe" done 0
  StrCpy $INSTDIR "A:\AmirReception"
  IfFileExists "$INSTDIR\python\python.exe" done 0
  StrCpy $INSTDIR "A:"
  done:
FunctionEnd

Function DirPre
  IfFileExists "$INSTDIR\python\python.exe" 0 +2
    Abort
FunctionEnd

Function DirLeave
  IfFileExists "$INSTDIR\python\python.exe" +3 0
    MessageBox MB_ICONEXCLAMATION "هذا المجلد ما بيه النظام. اختار المجلد اللي بيه مجلد python و reception."
    Abort
FunctionEnd

Section "Update"
  nsExec::Exec '"$INSTDIR\stop.bat"'
  Sleep 1500
  SetOutPath "$INSTDIR"
  RMDir /r "$INSTDIR\reception"
  File /r "app\reception"
  File "app\server.bat"
  File "app\bot.bat"
  File "app\stop.bat"
  File "app\start.vbs"
  Exec '"$WINDIR\System32\wscript.exe" "$INSTDIR\start.vbs"'
  MessageBox MB_ICONINFORMATION "تم التحديث ✓ النظام والبوت رجعوا يشتغلون. بياناتك وإعداداتك مثل ما هي."
SectionEnd
