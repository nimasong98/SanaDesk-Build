#define AppName "SanaDesk"
#define AppVersion "1.5.6"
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
CloseApplications=yes
RestartApplications=no
UsePreviousAppDir=yes

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional icons:"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\SanaDesk"; Filename: "{app}\{#AppExeName}"
Name: "{autodesktop}\SanaDesk"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
; Register the service first; the GUI must not start before the service exists.
Filename: "{app}\{#AppExeName}"; Parameters: "--install-service"; WorkingDir: "{app}"; StatusMsg: "Registering SanaDesk Windows service..."; Flags: runhidden waituntilterminated; AfterInstall: VerifySanaDeskService
Filename: "{app}\{#AppExeName}"; Description: "Launch SanaDesk"; WorkingDir: "{app}"; Flags: postinstall nowait skipifsilent

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
  I: Integer;
begin
  // Stop the existing LocalSystem service before replacing binaries locked by it.
  if Exec(ExpandConstant('{sys}\sc.exe'), 'query SanaDesk', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) and (ResultCode = 0) then
  begin
    Exec(ExpandConstant('{sys}\sc.exe'), 'stop SanaDesk', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    for I := 1 to 30 do
    begin
      Exec(ExpandConstant('{sys}\cmd.exe'), '/C sc query SanaDesk | findstr /I /C:STOPPED >nul', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
      if ResultCode = 0 then
        break;
      Sleep(500);
    end;
  end;
  // Close the interactive client/tray if it has not exited with the service.
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM SanaDesk.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Sleep(1000);
  Result := '';
end;

procedure VerifySanaDeskService;
begin
  if not RegKeyExists(HKLM, 'SYSTEM\CurrentControlSet\Services\SanaDesk') then
    RaiseException('SanaDesk service registration failed. Run Setup as administrator and review the application installation log.');
end;
