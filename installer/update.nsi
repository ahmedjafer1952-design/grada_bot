; ملف تحديث صغير: يبدّل كود النظام بس (بدون بايثون والبيانات والإعدادات)
Unicode true
!include "MUI2.nsh"

Name "تحديث نظام مركز الأمير"
OutFile "out/AmirReception-Update.exe"
InstallDir "C:\AmirReception"
RequestExecutionLevel user
SetCompressor /SOLID lzma
BrandingText "مركز الأمير للطب البديل"
AutoCloseWindow true
ShowInstDetails nevershow

!define MUI_ICON "app\amir.ico"
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Arabic"

Function .onInit
  IfFileExists "$INSTDIR\python\python.exe" +3 0
    MessageBox MB_ICONSTOP "النظام مو منصّب على هذا الجهاز. نصّب AmirReception-Setup.exe أول."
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
