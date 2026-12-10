; ImgAutoName installer (Inno Setup 6)
; Build the onedir app first (see build_installer.bat), then compile this script.
; Keep MyAppVersion / OutputBaseFilename in sync with the VERSION file.

#define MyAppName "ImgAutoName"
#define MyAppVersion "1.1.0"
#define MyAppExeName "ImgAutoName.exe"

[Setup]
AppId={{B7E531D4-9A2F-4C6E-8D1A-3F5C7E9B2046}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=BigPapiYokai
AppPublisherURL=https://github.com/BigPapiYokai/ImgAutoName
DefaultDirName={autopf}\ImgAutoName
DefaultGroupName=ImgAutoName
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist-installer
OutputBaseFilename=ImgAutoName-Setup-v1.1.0
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: checkedonce

[Files]
Source: "..\dist\ImgAutoName\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\ImgAutoName"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\ImgAutoName"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
