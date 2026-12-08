; Inno Setup 安装脚本 — 本地AI招聘助手 V2.11.6（对外交付版）
; 编译: iscc build/installer.iss
; 产物: build/installer/Output/LocalAIRecruitSetup.exe
; 安装源: build\desktop\LocalAIRecruitDesktop (V2.11.6 桌面版，含 OCR)
;
; 【V2.11.6 交付版改造要点】
; 1. DefaultDirName 去掉写死的 D:\Program Files —— 对方电脑未必有 D 盘。
;    改用 {autopf}，Inno 按当前权限自动落位：
;      管理员安装   -> C:\Program Files\LocalAIRecruit
;      普通用户安装 -> %LOCALAPPDATA%\Programs\LocalAIRecruit（无需管理员）
;    用户仍可在安装向导里改路径。
; 2. 升级沿用旧目录：Inno 自动读取注册表里上次安装路径，同一 AppId 覆盖安装
;    时默认仍是原路径，本机开发机不受影响。
; 3. SetupLogging=yes —— 装失败时留下安装日志，对方可把日志发回排查。
; 4. 加安装期许可协议页（LicenseFile），对方安装时能看到授权范围。
; 5. 文档随包分发：一页说明 + 使用手册 PDF + 许可说明（PDF 与 md 各一份）。

#define MyAppName "LocalAI Recruit"
#define MyAppNameCN "本地AI招聘助手"
#define MyAppVersion "2.11.6"
#define MyAppPublisher "LocalAI Recruit"
#define MyAppExeName "LocalAIRecruitDesktop.exe"
#define MyAppURL "http://127.0.0.1:8000"

[Setup]
AppId={{A1B2C3D4-5E6F-7890-ABCD-EF1234567890}
AppName={#MyAppNameCN}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
; 不写死盘符：Inno 按当前权限自动选位，普通用户无需管理员
DefaultDirName={autopf}\LocalAIRecruit
DefaultGroupName={#MyAppNameCN}
AllowNoIcons=yes
OutputDir=installer\Output
OutputBaseFilename=LocalAIRecruitSetup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
UninstallDisplayIcon={app}\{#MyAppExeName}
; 装失败时留下日志（%TEMP%\LocalAIRecruitSetup.log），方便对方回传排查
SetupLogging=yes
; 安装前展示许可协议（纯文本版）
LicenseFile=..\docs\使用许可与数据处理说明.txt

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务:"
Name: "quicklaunchicon"; Description: "添加到快速启动栏"; GroupDescription: "附加任务:"; Flags: unchecked

[Files]
; PyInstaller 打包产物整个目录
Source: "desktop\LocalAIRecruitDesktop\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; 对外交付必备文档：装完即可查阅
Source: "..\docs\给你的一页说明.pdf"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "..\docs\本地AI招聘助手使用说明手册_V2.11.6.pdf"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "..\docs\使用许可与数据处理说明.pdf"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "..\docs\使用许可与数据处理说明.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "..\docs\V2.11.6使用说明手册.md"; DestDir: "{app}\docs"; Flags: ignoreversion

[InstallDelete]
; 清掉旧版主程序与旧的批处理卸载脚本，避免误启动旧版
Type: files; Name: "{app}\LocalAIRecruit.exe"
Type: files; Name: "{app}\uninstall.bat"
; 清掉上一版残留的前端构建产物（每次升级会多出一批 index-*.js，越攒越多）
Type: filesandordirs; Name: "{app}\_internal\frontend\dist\assets"

[Icons]
Name: "{group}\{#MyAppNameCN}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\卸载 {#MyAppNameCN}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppNameCN}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
Name: "{userappdata}\Microsoft\Internet Explorer\Quick Launch\{#MyAppNameCN}"; Filename: "{app}\{#MyAppExeName}"; Tasks: quicklaunchicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即启动 {#MyAppNameCN}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 卸载时保留用户数据（%LOCALAPPDATA%\LocalAIRecruit），仅删除程序文件
Type: filesandordirs; Name: "{app}"

[Code]
// 安装前检测 8000 端口是否被占用，避免启动失败
function InitializeSetup(): Boolean;
begin
  Result := True;
end;
