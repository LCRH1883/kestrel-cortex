; Run by the Tauri installer before it copies files and before it removes them.
; Close Cortex Case and its database first, so no file is in use and the database is shut down properly.

!macro CORTEX_STOP
  !insertmacro CheckIfAppIsRunning "$INSTDIR\${MAINBINARYNAME}.exe" "${PRODUCTNAME}"
  ${If} ${FileExists} "$INSTDIR\postgres\bin\pg_ctl.exe"
  ${AndIf} ${FileExists} "$LOCALAPPDATA\Cortex Case Data\db\postmaster.pid"
    nsExec::Exec '"$INSTDIR\postgres\bin\pg_ctl.exe" -D "$LOCALAPPDATA\Cortex Case Data\db" -m fast -w -t 30 stop'
    Pop $0
  ${EndIf}
  ; The local server and the worker end by themselves once the app is gone. Wait up to 30 seconds for that.
  ${If} ${FileExists} "$INSTDIR\python\python.exe"
    ${For} $1 1 60
      ClearErrors
      FileOpen $0 "$INSTDIR\python\python.exe" a
      ${IfNot} ${Errors}
        FileClose $0
        ${ExitFor}
      ${EndIf}
      Sleep 500
    ${Next}
  ${EndIf}
!macroend

!macro NSIS_HOOK_PREINSTALL
  !insertmacro CORTEX_STOP
  ; Files the new version no longer has must not stay behind: Python would still load them. Only program files are here;
  ; cases are kept in the user's own data folder.
  ${If} ${FileExists} "$INSTDIR\${MAINBINARYNAME}.exe"
    RMDir /r "$INSTDIR\backend"
    RMDir /r "$INSTDIR\postgres"
    RMDir /r "$INSTDIR\python"
    RMDir /r "$INSTDIR\tools"
    RMDir /r "$INSTDIR\web-dist"
  ${EndIf}
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  !insertmacro CORTEX_STOP
!macroend
