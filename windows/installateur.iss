; Installateur Windows (Inno Setup 6), sans droits d'administrateur : voir construire.ps1
#ifndef Version
  #error Lancez construire.ps1
#endif

[Setup]
AppId={{6C0E3B0A-7D0B-4E0E-9B53-5B1E8F1C2D47}
AppName=MakerDesk
AppVersion={#Version}
AppVerName=MakerDesk {#Version}
AppPublisher=Hillman
VersionInfoVersion={#Version}
DefaultDirName={localappdata}\Programs\SuiviFilament
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
DisableDirPage=yes
DisableReadyPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
CloseApplications=no
OutputDir={#Sortie}
OutputBaseFilename=SuiviFilament-Windows-{#Version}
SetupIconFile=icone.ico
UninstallDisplayIcon={app}\SuiviFilament.exe
UninstallDisplayName=MakerDesk
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "demarrage"; Description: "Démarrer avec Windows, sans ouvrir de fenêtre (conseillé : sinon les impressions ne sont pas suivies)"
Name: "bureau"; Description: "Créer une icône sur le Bureau"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
; Raccourcis d'avant la 1.39, sous l'ancien nom
Type: files; Name: "{autoprograms}\Suivi filament.lnk"
Type: files; Name: "{autodesktop}\Suivi filament.lnk"

[Files]
Source: "{#Programme}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\MakerDesk"; Filename: "{app}\SuiviFilament.exe"
Name: "{autodesktop}\MakerDesk"; Filename: "{app}\SuiviFilament.exe"; Tasks: bureau

[Registry]
; Une mise à jour ne change pas le choix fait depuis l'icône près de l'horloge.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "SuiviFilament"; ValueData: """{app}\SuiviFilament.exe"" --fond"; Tasks: demarrage; Check: not MiseAJour

[Run]
Filename: "{app}\SuiviFilament.exe"; Description: "Ouvrir MakerDesk"; Flags: postinstall nowait skipifsilent
Filename: "{app}\SuiviFilament.exe"; Parameters: "--fond"; Flags: nowait; Check: MiseAJour

[UninstallRun]
Filename: "{app}\SuiviFilament.exe"; Parameters: "--quitter"; RunOnceId: "quitter"

[Code]
{ Mise à jour lancée par l'application elle-même }
function MiseAJour: Boolean;
begin
  Result := ExpandConstant('{param:MAJ|0}') = '1';
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Result := '';
  if CheckForMutexes('SuiviFilament') and FileExists(ExpandConstant('{app}\SuiviFilament.exe')) then
    Exec(ExpandConstant('{app}\SuiviFilament.exe'), '--quitter', '', SW_HIDE, ewWaitUntilTerminated, Code);
  if CheckForMutexes('SuiviFilament') then
    Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM SuiviFilament.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Sleep(1000);
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if Step = usPostUninstall then
    RegDeleteValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run', 'SuiviFilament');
end;
