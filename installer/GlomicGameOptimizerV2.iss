; Glomic Game Optimizer V2.0 installer (Inno Setup 6)
; Per-user install by default (no admin needed); the user can choose all-users at the prompt.
#define AppName "Glomic Game Optimizer V2.0"
#define AppVersion "2.0.0"
#define AppPublisher "Glomic"          ; <- set your publisher/author name here
#define AppExe "GlomicGameOptimizerV2.exe"

[Setup]
AppId={{6E1C0B52-3A7D-4C58-9E0F-2B8D41A7C9F3}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\Glomic Game Optimizer V2
DefaultGroupName={#AppName}
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=Output
OutputBaseFilename=GlomicGameOptimizerV2Setup
; Installer/wizard icon = the retro installer icon (NOT the app icon):
SetupIconFile=..\assets\GlomicGameOptimizerInstaller.ico
; Add/Remove Programs entry shows the app icon:
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
DisableProgramGroupPage=yes
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; Flags: unchecked

[Files]
Source: "..\dist\GlomicGameOptimizerV2\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent

; No auto-start entry, no services, no scheduled tasks are created.
; User data lives in %LOCALAPPDATA%\GlomicGameOptimizerV2 and is NOT removed on uninstall;
; delete it from Settings > Data & privacy, or manually.
