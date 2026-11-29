; ============================================================
; YuKeTang-Helper 安装包脚本（Inno Setup 6）
;
; 用法：
;   1. 安装 Inno Setup 6：  winget install JRSoftware.InnoSetup
;   2. 用 Inno Setup Compiler 打开本文件 → Build → Compile（F9）
;   3. 产物：installer\Output\YuKeTangHelper-Setup-<版本>.exe
;   4. 把 Setup.exe 传到 GitHub Release 附件，用户下载双击即装
;
; 设计要点：
;   · 用户级安装（PrivilegesRequired=lowest），不需要管理员权限
;   · 安装本身只是"拷文件 + 建快捷方式"，1 秒完成
;   · 首次启动时由 启动.bat 自动建 .venv 并 pip 装依赖（有进度，可重试）
;   · 不打包 Python，也不打包浏览器：依赖用户本机 Python 3.10+ 与 Edge/Chrome
; ============================================================

#define MyAppName "YuKeTang-Helper"
#define MyAppVersion "0.2.0"
#define MyAppPublisher "Liang-zuoxian"
#define MyAppURL "https://github.com/Liang-zuoxian/YuKeTang-Helper"
#define MyAppLauncher "启动.bat"

[Setup]
; AppId 必须固定，升级安装/卸载识别靠它
AppId={{5F2D8C41-7B1A-4E63-9C0A-2D9E6B7F4A10}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
DefaultDirName={localappdata}\YuKeTangHelper
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=Output
OutputBaseFilename=YuKeTangHelper-Setup-{#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\{#MyAppLauncher}
; 卸载时提示保留数据，见 [UninstallDelete]
CloseApplications=no

[Languages]
; 语言包随仓库提供（installer/Languages/ChineseSimplified.isl），不依赖 Inno 内置翻译
Name: "chinesesimplified"; MessagesFile: "Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务："; Flags: checkedonce

[Files]
; ---- 程序主体 ----
Source: "..\main.py";  DestDir: "{app}"; Flags: ignoreversion
Source: "..\ykt\*";    DestDir: "{app}\ykt"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "__pycache__,*.pyc"
Source: "..\dev\*";    DestDir: "{app}\dev"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "__pycache__,*.pyc"
Source: "..\fixtures\demo-q1.png"; DestDir: "{app}\fixtures"; Flags: ignoreversion

; ---- 配置模板与依赖清单 ----
Source: "..\config.example.yaml"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\requirements.txt";    DestDir: "{app}"; Flags: ignoreversion

; ---- 启动/停止/演示/自检 ----
Source: "..\启动.bat";     DestDir: "{app}"; Flags: ignoreversion
Source: "..\停止.bat";     DestDir: "{app}"; Flags: ignoreversion
Source: "..\演示模式.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\环境自检.bat"; DestDir: "{app}"; Flags: ignoreversion

; ---- 自检脚本与文档 ----
Source: "..\_selftest.py";         DestDir: "{app}"; Flags: ignoreversion
Source: "..\_selftest_browser.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\_selftest_e2e.py";     DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md";            DestDir: "{app}"; Flags: ignoreversion

[Icons]
; 开始菜单
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppLauncher}"; WorkingDir: "{app}"
Name: "{group}\演示模式（无需 API Key）"; Filename: "{app}\演示模式.bat"; WorkingDir: "{app}"
Name: "{group}\停止"; Filename: "{app}\停止.bat"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"
; 桌面（可选任务）
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppLauncher}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
; 安装完成后询问是否立即启动
Filename: "{app}\{#MyAppLauncher}"; Description: "立即启动 {#MyAppName}"; Flags: postinstall nowait skipifsilent shellexec

[UninstallDelete]
; 卸载时清理运行产物（首次运行生成的 venv / 配置 / 数据）
; 注意：会删掉 config.yaml（含 API key）和答题历史，属于有意为之的"干净卸载"
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\__pycache__"
Type: filesandordirs; Name: "{app}\ykt\__pycache__"
Type: filesandordirs; Name: "{app}\dev\__pycache__"
Type: filesandordirs; Name: "{app}\runs"
Type: filesandordirs; Name: "{app}\data"
Type: filesandordirs; Name: "{app}\debug"
Type: filesandordirs; Name: "{app}\.browser-profile"
Type: files;          Name: "{app}\config.yaml"
Type: files;          Name: "{app}\last_page.json"
Type: files;          Name: "{app}\calibration.json"
Type: files;          Name: "{app}\.panel-token"
Type: files;          Name: "{app}\_selftest.config.yaml"
