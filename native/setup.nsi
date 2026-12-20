Unicode True
!include "MUI2.nsh"
!include "nsDialogs.nsh"
!include "x64.nsh"
!include "FileFunc.nsh"
!include "LogicLib.nsh"
Name "S3 Studio 2"
!define MUI_ICON "native\S3Studio2.ico"
!define MUI_UNICON "native\S3Studio2.ico"
!ifndef OUTPUT_FILE
!define OUTPUT_FILE "..\..\outputs\S3Studio-Setup-2.0.32-x64.exe"
!endif
OutFile "${OUTPUT_FILE}"
RequestExecutionLevel user
InstallDir "$LOCALAPPDATA\Programs\S3Studio2"
SetCompressor /FINAL zlib
SetCompress auto
CRCCheck force
VIProductVersion "2.0.32.0"
VIAddVersionKey "ProductName" "S3 Studio 2"
VIAddVersionKey "FileDescription" "S3 Studio 2 安装程序 (x64)"
VIAddVersionKey "FileVersion" "2.0.32"
VIAddVersionKey "LegalCopyright" "S3 Studio contributors"
!define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\S3Studio2"
!define MUI_ABORTWARNING
!ifdef EDITION_FULL
!define MUI_WELCOMEPAGE_TITLE "安装 S3 Studio 2 完整版"
!define S3_COMPONENTS "已包含剪辑与识别组件，首次启动无需下载这些依赖。适合首次安装、网络不稳定或离线使用。"
!else
!define MUI_WELCOMEPAGE_TITLE "安装 S3 Studio 2 轻量版"
!define S3_COMPONENTS "适合已有用户升级，也支持首次安装。首次启动先检查本机组件，缺少时联网下载，最多约 335 MiB。"
!endif
!define MUI_WELCOMEPAGE_TEXT "${S3_COMPONENTS}$\r$\n$\r$\n两版功能一致，只需安装一个。升级会保留工程和个人设置。$\r$\n$\r$\n需要 .NET Framework 4.6.2+、WebView2 和 VC++ x64 运行库。录屏联动请自行安装 OBS Studio。"
!insertmacro MUI_PAGE_WELCOME
Page custom PathsPage PathsLeave
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_FUNCTION "OpenStudio"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"
Var Mode
Var Workspace
Var Media
Var Index
Var ApplicationEdit
Var WorkspaceEdit
Var MediaEdit
Var IndexEdit
Var PathAction

; UTF-16 exchange files keep all four paths out of process command lines.
Function RunPathAction
  Delete "$PLUGINSDIR\error.ini"
  ClearErrors
  FileOpen $0 "$PLUGINSDIR\paths.txt" w
  IfErrors failed
  FileWriteUTF16LE $0 "$Mode$\r$\n$PROFILE$\r$\n$LOCALAPPDATA\S3Studio2$\r$\n"
  FileWriteUTF16LE $0 "$INSTDIR$\r$\n$Workspace$\r$\n$Media$\r$\n$Index$\r$\n"
  FileClose $0
  IfErrors failed
  ExecWait '"$PLUGINSDIR\SetupPaths.exe" $PathAction' $0
  IfErrors failed
  StrCmp $0 0 done
  failed:
  ReadINIStr $1 "$PLUGINSDIR\error.ini" "Paths" "Error"
  StrCmp $1 "" 0 +2
  StrCpy $1 "无法检查目录，请确认 .NET Framework 和文件夹权限。"
  MessageBox MB_OK|MB_ICONEXCLAMATION "$1" /SD IDOK
  SetErrorLevel 2
  Abort
  done:
  SetErrorLevel 0
FunctionEnd

!macro PathAction operation
  StrCpy $PathAction "${operation}"
  Call RunPathAction
!macroend

!macro PathRow label key value edit y
  ${NSD_CreateLabel} 0 ${y}u 44u 14u "${label}"
  Pop $0
  ${NSD_CreateDirRequest} 45u ${y}u 208u 14u "${value}"
  Pop ${edit}
  ${NSD_CreateBrowseButton} 257u ${y}u 43u 14u "浏览…"
  Pop $0
  nsDialogs::SetUserData $0 ${edit}
  ${NSD_OnClick} $0 BrowseFolder
  ReadINIStr $1 "$PLUGINSDIR\defaults.ini" "Paths" "${key}Locked"
  ${If} $Mode == "upgrade"
  ${OrIf} $1 == "1"
    SendMessage ${edit} ${EM_SETREADONLY} 1 0
    EnableWindow $0 0
  ${EndIf}
!macroend

Function BrowseFolder
  Pop $0
  nsDialogs::GetUserData $0
  Pop $1
  ${NSD_GetText} $1 $2
  nsDialogs::SelectFolderDialog "请选择目录" "$2"
  Pop $2
  ${If} $2 != "error"
    ${NSD_SetText} $1 $2
  ${EndIf}
FunctionEnd

Function PathsPage
  StrCmp $Mode "isolated" 0 +2
  Abort
  !insertmacro MUI_HEADER_TEXT "安装与存储位置" "程序、工程、素材库和索引的存放目录"
  nsDialogs::Create 1018
  Pop $0
  ${If} $Mode == "upgrade"
    ${NSD_CreateLabel} 0 0 100% 24u "已检测到现有安装。升级将沿用以下位置，保留原有工程和首选项。"
  ${Else}
    ${NSD_CreateLabel} 0 0 100% 24u "请选择四个独立的空文件夹。安装时会自动创建不存在的文件夹。"
  ${EndIf}
  Pop $0
  !insertmacro PathRow "程序" "install" "$INSTDIR" $ApplicationEdit 24
  !insertmacro PathRow "工程" "workspace" "$Workspace" $WorkspaceEdit 47
  !insertmacro PathRow "素材库" "sharedFolder" "$Media" $MediaEdit 70
  !insertmacro PathRow "索引" "sharedIndex" "$Index" $IndexEdit 93
  ${NSD_CreateLabel} 0 117u 100% 30u "已有数据的目录会保留原位置。需要更换磁盘或移动文件时，请在安装完成后使用独立的「迁移工具」。"
  Pop $0
  nsDialogs::Show
FunctionEnd

Function PathsLeave
  ${If} $Mode == "new"
    ${NSD_GetText} $ApplicationEdit $INSTDIR
    ${NSD_GetText} $WorkspaceEdit $Workspace
    ${NSD_GetText} $MediaEdit $Media
    ${NSD_GetText} $IndexEdit $Index
    !insertmacro PathAction check
    GetFullPathName $INSTDIR "$INSTDIR"
  ${EndIf}
FunctionEnd
!macro CheckRunning
  System::Call 'kernel32::OpenMutexW(i 0x100000,i 0,w "Local\S3Studio2Running") p.r1'
  StrCmp $1 0 +3
  MessageBox MB_OK|MB_ICONEXCLAMATION "请先关闭 S3 Studio 2 工程中心、工作台和 MCP 连接，然后重试。" /SD IDOK
  Abort
!macroend
Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_OK "需要 Windows x64。" /SD IDOK
    Abort
  ${EndIf}
  InitPluginsDir
  File "/oname=$PLUGINSDIR\SetupPaths.exe" "native\SetupPaths.exe"
  ${GetParameters} $0
  ClearErrors
  ${GetOptions} $0 "/ISOLATED" $1
  IfErrors normal
  StrCpy $Mode "isolated"
  ${If} $INSTDIR == "$LOCALAPPDATA\Programs\S3Studio2"
    MessageBox MB_OK|MB_ICONEXCLAMATION "隔离安装需要用 /D= 指定独立的测试目录。" /SD IDOK
    Abort
  ${EndIf}
  Return

  normal:
  SetRegView 64
  ReadRegDWORD $0 HKLM "SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full" "Release"
  ${If} $0 < 394802
    MessageBox MB_OK|MB_ICONEXCLAMATION "请先安装 .NET Framework 4.6.2 或更新版本。" /SD IDOK
    Abort
  ${EndIf}
  !insertmacro CheckRunning
  StrCpy $Mode "new"
  ReadRegStr $0 HKCU "${UNKEY}" "InstallLocation"
  ${If} $0 != ""
    ; Never let an update launched with /D= create a second registered copy.
    StrCpy $INSTDIR $0
    StrCpy $Mode "upgrade"
  ${ElseIf} ${FileExists} "$LOCALAPPDATA\Programs\S3Studio2\S3Studio2.exe"
    StrCpy $INSTDIR "$LOCALAPPDATA\Programs\S3Studio2"
    StrCpy $Mode "upgrade"
  ${ElseIf} ${FileExists} "$INSTDIR\S3Studio2.exe"
    StrCpy $Mode "upgrade"
  ${EndIf}
  !insertmacro PathAction init
  ReadINIStr $Workspace "$PLUGINSDIR\defaults.ini" "Paths" "workspace"
  ReadINIStr $Media "$PLUGINSDIR\defaults.ini" "Paths" "sharedFolder"
  ReadINIStr $Index "$PLUGINSDIR\defaults.ini" "Paths" "sharedIndex"
FunctionEnd

Function un.onInit
  IfFileExists "$INSTDIR\isolated.test" finish
  SetRegView 64
  ReadRegStr $0 HKCU "${UNKEY}" "InstallLocation"
  ${If} $0 != "$INSTDIR"
    MessageBox MB_OK|MB_ICONEXCLAMATION "这不是当前安装位置。请从 Windows 的「已安装的应用」卸载 S3 Studio 2。" /SD IDOK
    Abort
  ${EndIf}
  !insertmacro CheckRunning
  finish:
FunctionEnd
Function OpenStudio
  StrCmp $Mode "isolated" done
  SetOutPath "$INSTDIR"
  Exec '"$INSTDIR\S3Studio2.exe"'
  done:
FunctionEnd
Section
  ; Repeat the preflight immediately before extraction, including silent runs.
  !insertmacro PathAction check
  GetFullPathName $INSTDIR "$INSTDIR"
  SetOutPath "$INSTDIR"
  SetOverwrite on
  ; Retire the obsolete 2.0.2 preview detector on upgrades.
  IfFileExists "$INSTDIR\S3Studio2.exe" 0 +2
  Delete "$INSTDIR\mask_preview.js"
  Delete "$INSTDIR\.runtime-ready"
  ${If} ${FileExists} "$INSTDIR\S3Studio2.exe"
    !include "retire.nsh"
  ${EndIf}
  File /r "stage\*.*"
  !ifdef EDITION_FULL
    File /r "payload\*.*"
  !endif
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  StrCmp $Mode "isolated" sandbox
  SetRegView 64
  ReadRegDWORD $0 HKLM "SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64" "Installed"
  StrCmp $0 "1" installed
  MessageBox MB_YESNO|MB_ICONQUESTION "未检测到 Microsoft VC++ x64 运行库。现在打开微软官方下载页吗？安装运行库后再启动软件。" /SD IDNO IDNO installed
  ExecShell "open" "https://learn.microsoft.com/zh-cn/cpp/windows/latest-supported-vc-redist"
  installed:
  ExecWait '"$INSTDIR\S3Studio2.exe" --check-runtime' $0
  StrCmp $0 "0" webviewok
  MessageBox MB_YESNO|MB_ICONQUESTION "桌面窗口缺少 WebView2 运行时。现在打开微软官方下载页吗？请安装 Evergreen Runtime 后再启动软件。" /SD IDNO IDNO webviewok
  ExecShell "open" "https://developer.microsoft.com/zh-cn/microsoft-edge/webview2/"
  webviewok:
  WriteRegStr HKCU "Software\Classes\S3Studio2.Project" "" "S3 Studio 2 工程"
  WriteRegStr HKCU "Software\Classes\S3Studio2.Project\DefaultIcon" "" '"$INSTDIR\S3Studio2.exe",0'
  WriteRegStr HKCU "Software\Classes\S3Studio2.Project\shell\open\command" "" '"$INSTDIR\S3Studio2.exe" "%1"'
  WriteRegStr HKCU "Software\Classes\.s3proj\OpenWithProgids" "S3Studio2.Project" ""
  ReadRegStr $0 HKCU "Software\Classes\.s3proj" ""
  StrCmp $0 "" 0 keepassoc
  WriteRegStr HKCU "Software\Classes\.s3proj" "" "S3Studio2.Project"
  keepassoc:
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
  CreateShortcut "$SMPROGRAMS\S3 Studio 2.lnk" "$INSTDIR\S3Studio2.exe"
  CreateShortcut "$DESKTOP\S3 Studio 2.lnk" "$INSTDIR\S3Studio2.exe"
  WriteRegStr HKCU "${UNKEY}" "DisplayName" "S3 Studio 2"
  WriteRegStr HKCU "${UNKEY}" "DisplayVersion" "2.0.32"
  WriteRegStr HKCU "${UNKEY}" "DisplayIcon" "$INSTDIR\S3Studio2.exe,0"
  WriteRegStr HKCU "${UNKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${UNKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNKEY}" "NoRepair" 1
  ${If} $Mode == "new"
    !insertmacro PathAction save
  ${EndIf}
  Goto done
  sandbox:
  FileOpen $0 "$INSTDIR\isolated.test" w
  FileClose $0
  done:
SectionEnd
Section "Uninstall"
  IfFileExists "$INSTDIR\isolated.test" skip
  SetRegView 64
  Delete "$SMPROGRAMS\S3 Studio 2.lnk"
  Delete "$DESKTOP\S3 Studio 2.lnk"
  DeleteRegKey HKCU "Software\Classes\S3Studio2.Project"
  DeleteRegValue HKCU "Software\Classes\.s3proj\OpenWithProgids" "S3Studio2.Project"
  DeleteRegKey /ifempty HKCU "Software\Classes\.s3proj\OpenWithProgids"
  ReadRegStr $0 HKCU "Software\Classes\.s3proj" ""
  StrCmp $0 "S3Studio2.Project" 0 otherassoc
  DeleteRegValue HKCU "Software\Classes\.s3proj" ""
  otherassoc:
  DeleteRegKey /ifempty HKCU "Software\Classes\.s3proj"
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
  DeleteRegKey HKCU "${UNKEY}"
  skip:
  Delete "$INSTDIR\isolated.test"
  !include "remove.nsh"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
