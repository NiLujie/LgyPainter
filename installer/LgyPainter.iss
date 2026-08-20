; LgyPainter Desktop 的当前用户安装包。
; 由 scripts/build_windows.ps1 调用 Inno Setup 编译。

#define AppName "LgyPainter Desktop"
#define AppVersion "desktop-v1.0.0-beta.1"
#define AppPublisher "倪璐杰"
#define AppExeName "LgyPainter.exe"

[Setup]
AppId={{9B5D1C4A-6153-445B-9136-0A46D9C738A4}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\LgyPainter
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
OutputDir=..\release\windows
OutputBaseFilename=LgyPainter-Desktop-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=none
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
UninstallDisplayIcon={app}\{#AppExeName}

[Languages]
Name: "chinesesimp"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加快捷方式："; Flags: unchecked

[Files]
Source: "..\dist\LgyPainter\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "启动 {#AppName}"; Flags: nowait postinstall skipifsilent
