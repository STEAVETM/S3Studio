Unicode True
!include "MUI2.nsh"
!include "x64.nsh"
!include "FileFunc.nsh"
!include "LogicLib.nsh"
Name "S3 Studio 2"
!define MUI_ICON "native\S3Studio2.ico"
!define MUI_UNICON "native\S3Studio2.ico"
!ifndef OUTPUT_FILE
!define OUTPUT_FILE "..\..\outputs\S3Studio-Setup-2.0.31-x64.exe"
!endif
OutFile "${OUTPUT_FILE}"
RequestExecutionLevel user
InstallDir "$LOCALAPPDATA\Programs\S3Studio2"
SetCompressor /FINAL zlib
SetCompress auto
CRCCheck force
VIProductVersion "2.0.31.0"
VIAddVersionKey "ProductName" "S3 Studio 2"
VIAddVersionKey "FileDescription" "S3 Studio 2 安装程序 (x64)"
VIAddVersionKey "FileVersion" "2.0.31"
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
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_FUNCTION "OpenStudio"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"
Var Isolated
!macro CheckRunning
  System::Call 'kernel32::OpenMutexW(i 0x100000,i 0,w "Local\S3Studio2Running") p.r1'
  StrCmp $1 0 +3
  MessageBox MB_OK|MB_ICONEXCLAMATION "请先关闭 S3 Studio 2 工程中心、工作台和 MCP 连接，然后重试。" /SD IDOK
  Abort
!macroend
Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_OK "需要 Windows x64。"
    Abort
  ${EndIf}
  ${GetParameters} $0
  ClearErrors
  ${GetOptions} $0 "/ISOLATED" $1
  IfErrors normal
  StrCpy $Isolated "1"
  Return
  normal:
  SetRegView 64
  ReadRegDWORD $0 HKLM "SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full" "Release"
  ${If} $0 < 394802
    MessageBox MB_OK|MB_ICONEXCLAMATION "请先安装 .NET Framework 4.6.2 或更新版本。" /SD IDOK
    Abort
  ${EndIf}
  !insertmacro CheckRunning
FunctionEnd
Function un.onInit
  IfFileExists "$INSTDIR\isolated.test" finish
  !insertmacro CheckRunning
  finish:
FunctionEnd
Function OpenStudio
  SetOutPath "$INSTDIR"
  Exec '"$INSTDIR\S3Studio2.exe"'
FunctionEnd
Section
  IfFileExists "$INSTDIR\*.*" 0 installok
  IfFileExists "$INSTDIR\S3Studio2.exe" installok
  MessageBox MB_OK|MB_ICONEXCLAMATION "目标文件夹中有其他文件，请选择独立目录。" /SD IDOK
  Abort
  installok:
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
  StrCmp $Isolated "1" sandbox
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
  WriteRegStr HKCU "${UNKEY}" "DisplayVersion" "2.0.31"
  WriteRegStr HKCU "${UNKEY}" "DisplayIcon" "$INSTDIR\S3Studio2.exe,0"
  WriteRegStr HKCU "${UNKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${UNKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNKEY}" "NoRepair" 1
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
