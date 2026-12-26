; Instalador de la app, con Inno Setup 6. Lo llama package.ps1, que define AppVersion, Arch, SourceExe y OutputDir.

#define AppName "YT-Download"
#define Publisher "FranciscoFdez05"
#define RepositoryUrl "https://github.com/FranciscoFdez05/YT-Download"
; Las pruebas usan otro identificador, para no tocar una instalacion real.
#ifndef AppGuid
  #define AppGuid "{{6E0B7C52-3B0D-4C0F-9F0E-5C1B8A2D7E41}"
#endif

[Setup]
AppId={#AppGuid}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#Publisher}
AppPublisherURL=https://github.com/{#Publisher}
AppSupportURL={#RepositoryUrl}/issues
AppUpdatesURL={#RepositoryUrl}/releases
AppCopyright=© 2026 {#Publisher}
VersionInfoVersion={#AppVersion}
VersionInfoCompany={#Publisher}
VersionInfoCopyright=© 2026 {#Publisher}
VersionInfoProductName={#AppName}
VersionInfoDescription=Instalador de {#AppName}
LicenseFile=..\LICENSE
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\{#AppName}.exe
; Para el usuario actual, sin permisos de administrador.
PrivilegesRequired=lowest
DefaultDirName={autopf}\{#AppName}
DisableProgramGroupPage=yes
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
; La primera version de Windows 10 que incluye curl.
MinVersion=10.0.17134
#if Arch == "x64"
ArchitecturesAllowed=x64compatible
#elif Arch == "arm64"
ArchitecturesAllowed=arm64
#endif
; La app se cierra desde el codigo: su ventana es invisible y Windows no la detecta.
CloseApplications=no
OutputDir={#OutputDir}
OutputBaseFilename={#AppName}-{#AppVersion}-win-{#Arch}-setup

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#SourceExe}"; DestDir: "{app}"; DestName: "{#AppName}.exe"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"; Flags: ignoreversion
Source: "THIRD-PARTY-NOTICES.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppName}.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppName}.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppName}.exe"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
; Una actualizacion silenciosa deja la app como estaba.
Filename: "{app}\{#AppName}.exe"; Parameters: "--background"; Flags: nowait; Check: ShouldReopen

[UninstallDelete]
; Componentes descargados, token y registro.
Type: filesandordirs; Name: "{localappdata}\{#AppName}"

[Code]
const
  WM_CLOSE = $0010;
  RunKey = 'Software\Microsoft\Windows\CurrentVersion\Run';

var
  WasRunning: Boolean;

function CloseApp(): Boolean;
var
  Attempt: Integer;
begin
  Result := FindWindowByClassName('YtDownloadAppWindow') <> 0;
  if not Result then
    Exit;
  PostMessage(FindWindowByClassName('YtDownloadAppWindow'), WM_CLOSE, 0, 0);
  for Attempt := 1 to 50 do
  begin
    if FindWindowByClassName('YtDownloadAppWindow') = 0 then
      Break;
    Sleep(100);
  end;
  { El proceso tarda un instante mas que su ventana en soltar el archivo. }
  Sleep(1000);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  WasRunning := CloseApp();
  Result := '';
end;

function ShouldReopen(): Boolean;
begin
  Result := WizardSilent() and WasRunning;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Command: String;
begin
  if CurUninstallStep <> usUninstall then
    Exit;
  CloseApp();
  { El inicio con Windows lo activa la app. Si es de un portable, no se toca. }
  if RegQueryStringValue(HKEY_CURRENT_USER, RunKey, '{#AppName}', Command)
    and (Pos(Lowercase(ExpandConstant('{app}\')), Lowercase(Command)) > 0) then
    RegDeleteValue(HKEY_CURRENT_USER, RunKey, '{#AppName}');
end;
