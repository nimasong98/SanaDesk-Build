#define AppName "SanaDesk"
#define AppVersion "1.5.5"
#define AppPublisher "SanacoSoft"
#define AppExeName "SanaDesk.exe"
#define SourceDir "..\source\rustdesk"

[Setup]
AppId={{5F2C2F76-C324-4DCE-9C3A-430E7F583D8D}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
AppCopyright=Copyright SanacoSoft 2026
DefaultDirName={autopf}\SanaDesk
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
UninstallDisplayName={#AppName}
UninstallDisplayIcon={app}\{#AppExeName}
SetupIconFile=..\source\res\icon.ico
OutputBaseFilename=SanaDesk-Setup-x64
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
MinVersion=6.1sp1
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional icons:"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\SanaDesk"; Filename: "{app}\{#AppExeName}"
Name: "{autodesktop}\SanaDesk"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Launch SanaDesk"; WorkingDir: "{app}"; Flags: postinstall nowait skipifsilent

[Code]
procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
begin
  if CurStep = ssPostInstall then
  begin
    if not Exec(ExpandConstant('{app}\SanaDesk.exe'), '--install-service',
      ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, ResultCode) then
      RaiseException('Unable to launch SanaDesk service registration.');

    if not RegKeyExists(HKLM, 'SYSTEM\CurrentControlSet\Services\SanaDesk') then
      RaiseException(Format(
        'SanaDesk service was not registered (installer process exit code: %d). Run setup as administrator and review the SanaDesk installation log.',
        [ResultCode]));
  end;
end;
