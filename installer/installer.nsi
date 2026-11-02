Unicode true
!include "MUI2.nsh"

Name "نظام مركز الأمير"
OutFile "out/AmirReception-Setup.exe"
InstallDir "C:\AmirReception"
; إذا النظام منصّب من قبل (حتى على بارتيشن ثاني) نقترح نفس المكان
InstallDirRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\AmirReception" "UninstallString"
RequestExecutionLevel user
SetCompressor /SOLID lzma
BrandingText "مركز الأمير للطب البديل"

!define MUI_ICON "app\amir.ico"
!define MUI_UNICON "app\amir.ico"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_FUNCTION RunApp
!define MUI_FINISHPAGE_RUN_TEXT "شغّل النظام هسه"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Arabic"

Function RunApp
  Exec '"$WINDIR\System32\wscript.exe" "$INSTDIR\start.vbs"'
FunctionEnd

!define LNK "نظام الأمير"
!define SM "$SMPROGRAMS\نظام مركز الأمير"
!define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\AmirReception"

Section "Install"
  ; إذا النظام شغّال (تنصيب فوق نسخة قديمة) نطفيه أول
  IfFileExists "$INSTDIR\stop.bat" 0 +2
    nsExec::Exec '"$INSTDIR\stop.bat"'

  SetOutPath "$INSTDIR"
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\reception"
  File /r "app\python"
  File /r "app\reception"
  File "app\server.bat"
  File "app\bot.bat"
  File "app\stop.bat"
  File "app\start.vbs"
  File "app\amir.ico"
  ; الإعدادات والبيانات ما تنمسح إذا نصبت نسخة جديدة
  SetOverwrite off
  File "app\.env"
  SetOverwrite on
  CreateDirectory "$INSTDIR\data"
  CreateDirectory "$INSTDIR\logs"

  CreateShortCut "$DESKTOP\${LNK}.lnk" "$WINDIR\System32\wscript.exe" '"$INSTDIR\start.vbs"' "$INSTDIR\amir.ico"
  CreateShortCut "$DESKTOP\تسجيل الحضور.lnk" "$WINDIR\System32\wscript.exe" '"$INSTDIR\start.vbs" /open /checkin' "$INSTDIR\amir.ico"
  Delete "${SM}\شاشة كود الحضور.lnk"
  CreateDirectory "${SM}"
  CreateShortCut "${SM}\تشغيل النظام.lnk" "$WINDIR\System32\wscript.exe" '"$INSTDIR\start.vbs"' "$INSTDIR\amir.ico"
  CreateShortCut "${SM}\تسجيل الحضور.lnk" "$WINDIR\System32\wscript.exe" '"$INSTDIR\start.vbs" /open /checkin' "$INSTDIR\amir.ico"
  CreateShortCut "${SM}\إيقاف النظام والبوت.lnk" "$INSTDIR\stop.bat" "" "$SYSDIR\shell32.dll" 27 SW_SHOWMINIMIZED
  CreateShortCut "${SM}\مجلد البيانات.lnk" "$INSTDIR\data"
  CreateShortCut "${SM}\إزالة النظام.lnk" "$INSTDIR\uninstall.exe"
  ; يشتغل لوحده من يفتح الجهاز
  CreateShortCut "$SMSTARTUP\${LNK}.lnk" "$WINDIR\System32\wscript.exe" '"$INSTDIR\start.vbs" /silent' "$INSTDIR\amir.ico"

  WriteUninstaller "$INSTDIR\uninstall.exe"
  WriteRegStr HKCU "${UNKEY}" "DisplayName" "نظام مركز الأمير"
  WriteRegStr HKCU "${UNKEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegStr HKCU "${UNKEY}" "DisplayIcon" "$INSTDIR\amir.ico"
  WriteRegStr HKCU "${UNKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNKEY}" "Publisher" "مركز الأمير للطب البديل"
SectionEnd

Section "Uninstall"
  nsExec::Exec '"$INSTDIR\stop.bat"'
  Delete "$DESKTOP\${LNK}.lnk"
  Delete "$DESKTOP\تسجيل الحضور.lnk"
  Delete "$SMSTARTUP\${LNK}.lnk"
  RMDir /r "${SM}"
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\reception"
  RMDir /r "$INSTDIR\logs"
  Delete "$INSTDIR\server.bat"
  Delete "$INSTDIR\bot.bat"
  Delete "$INSTDIR\stop.bat"
  Delete "$INSTDIR\start.vbs"
  Delete "$INSTDIR\amir.ico"
  Delete "$INSTDIR\uninstall.exe"
  ; مجلد data وملف .env يبقون (بيانات المرضى) — احذفهم بإيدك إذا تريد
  DeleteRegKey HKCU "${UNKEY}"
SectionEnd
