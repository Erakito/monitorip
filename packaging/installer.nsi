Unicode true
!include MUI2.nsh
!include x64.nsh
!include LogicLib.nsh
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\MonitorIP"
Name "MonitorIP"
OutFile "${OUT}"
RequestExecutionLevel admin
SetCompressor /SOLID lzma
SetCompressorDictSize 64
InstallDir "$PROGRAMFILES64\MonitorIP"
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "MonitorIP"
VIAddVersionKey "FileDescription" "Installation de MonitorIP"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" ""
!define MUI_ICON "${ICON}"
!define MUI_UNICON "${ICON}"
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_FUNCTION Launch
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "French"

Function .onInit
  SetRegView 64
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "MonitorIP nécessite Windows 10 ou 11 en 64 bits." /SD IDOK
    Abort
  ${EndIf}
FunctionEnd
Function un.onInit
  SetRegView 64
FunctionEnd
Function Launch
  Exec '"$WINDIR\explorer.exe" "$INSTDIR\MonitorIP.exe"' ; sans les droits administrateur
FunctionEnd

!macro WaitClosed
  retry:
  ClearErrors
  ${If} ${FileExists} "$INSTDIR\python\pythonw.exe"
    Delete "$INSTDIR\python\pythonw.exe"
    ${If} ${Errors}
      MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "Fermez MonitorIP, puis cliquez sur Réessayer." /SD IDCANCEL IDRETRY retry
      Abort "MonitorIP est encore ouvert."
    ${EndIf}
  ${EndIf}
!macroend

Section
  SetShellVarContext all
  ; L'application s'appelait « Scan Chantier » : on retire l'ancienne, les chantiers restent.
  ${If} ${FileExists} "$PROGRAMFILES64\Scan Chantier\Desinstaller.exe"
    ExecWait '"$PROGRAMFILES64\Scan Chantier\Desinstaller.exe" /S'
  ${EndIf}
  !insertmacro WaitClosed
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\app"
  SetOutPath "$INSTDIR"
  File /r "${SRC}/*"
  WriteUninstaller "$INSTDIR\Desinstaller.exe"
  CreateShortcut "$SMPROGRAMS\MonitorIP.lnk" "$INSTDIR\MonitorIP.exe"
  CreateShortcut "$DESKTOP\MonitorIP.lnk" "$INSTDIR\MonitorIP.exe"
  ; Réponses des caméras à la découverte : UDP entrant, pour ce programme seulement.
  nsExec::Exec 'netsh advfirewall firewall delete rule name="MonitorIP"'
  Pop $0
  nsExec::Exec 'netsh advfirewall firewall add rule name="MonitorIP" dir=in action=allow protocol=UDP profile=any program="$INSTDIR\python\pythonw.exe"'
  Pop $0
  WriteRegStr HKLM "${KEY}" "DisplayName" "MonitorIP"
  WriteRegStr HKLM "${KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKLM "${KEY}" "DisplayIcon" "$INSTDIR\MonitorIP.exe"
  WriteRegStr HKLM "${KEY}" "UninstallString" '"$INSTDIR\Desinstaller.exe"'
  WriteRegDWORD HKLM "${KEY}" "NoModify" 1
  WriteRegDWORD HKLM "${KEY}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  SetShellVarContext all
  !insertmacro WaitClosed
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\app"
  Delete "$INSTDIR\MonitorIP.exe"
  Delete "$INSTDIR\LICENCES.txt"
  Delete "$INSTDIR\Desinstaller.exe"
  RMDir "$INSTDIR"
  Delete "$SMPROGRAMS\MonitorIP.lnk"
  Delete "$DESKTOP\MonitorIP.lnk"
  nsExec::Exec 'netsh advfirewall firewall delete rule name="MonitorIP"'
  Pop $0
  DeleteRegKey HKLM "${KEY}"
  DetailPrint "Vos chantiers sont conservés dans %LOCALAPPDATA%\MonitorIP"
SectionEnd
