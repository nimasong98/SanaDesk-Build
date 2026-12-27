#define AppName "SanaDesk Server"
#define AppVersion "1.0.0"
#define AppPublisher "SanacoSoft"
#define AppExeName "SanaDesk-Server.exe"
#define PayloadDir GetEnv("GITHUB_WORKSPACE") + "\artifacts\SanaDesk-Server-Windows-x64"

[Setup]
AppId={{A09B5FC7-15E8-4EAD-9832-7A311F6D6F73}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
AppCopyright=Copyright SanacoSoft 2026
DefaultDirName={autopf}\SanaDesk Server
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
UninstallDisplayName={#AppName}
UninstallDisplayIcon={app}\{#AppExeName}
SetupIconFile={#PayloadDir}\SanaDesk-Icon.ico
OutputBaseFilename=SanaDesk-Server-Setup-x64
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
MinVersion=6.1sp1
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
SetupLogging=yes

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional icons:"; Flags: unchecked

[Files]
Source: "{#PayloadDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\SanaDesk Server"; Filename: "{app}\{#AppExeName}"
Name: "{autodesktop}\SanaDesk Server"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Code]
const
  WebView2ClientKey = 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  WebView2ClientKeyAlt = 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  WebView2UserKey = 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

function HasWebView2Version(const RootKey: Integer; const SubKey: string): Boolean;
var
  Version: string;
begin
  Result := RegQueryStringValue(RootKey, SubKey, 'pv', Version);
  if Result then
    Result := (Version <> '') and (Version <> '0.0.0.0');
end;

function IsWebView2RuntimeInstalled: Boolean;
begin
  Result := HasWebView2Version(HKLM, WebView2ClientKey);
  if not Result then
    Result := HasWebView2Version(HKLM, WebView2ClientKeyAlt);
  if not Result then
    Result := HasWebView2Version(HKCU, WebView2UserKey);
end;

[Run]
Filename: "{app}\prerequisites\MicrosoftEdgeWebView2Setup.exe"; Parameters: "/silent /install"; StatusMsg: "Installing Microsoft Edge WebView2 Runtime..."; Flags: runhidden waituntilterminated; Check: not IsWebView2RuntimeInstalled
Filename: "{sys}\cmd.exe"; Parameters: "/C ""{app}\service\install-services.cmd"""; StatusMsg: "Installing and starting SanaDesk ID and Relay Windows services..."; Flags: runhidden waituntilterminated
Filename: "{app}\{#AppExeName}"; Description: "Launch SanaDesk Server"; Flags: postinstall nowait skipifsilent runascurrentuser; Check: IsWebView2RuntimeInstalled

[UninstallRun]
Filename: "{sys}\cmd.exe"; Parameters: "/C ""{app}\service\uninstall-services.cmd"""; StatusMsg: "Stopping and removing SanaDesk Windows services..."; Flags: runhidden waituntilterminated
