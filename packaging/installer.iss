#ifndef AppVersion
  #error AppVersion must be provided by tools/build_release.ps1
#endif
#ifndef BundleDir
  #error BundleDir must be provided by tools/build_release.ps1
#endif
#ifndef AppNumericVersion
  #error AppNumericVersion must be provided by tools/build_release.ps1
#endif
#ifndef ReleaseDir
  #error ReleaseDir must be provided by tools/build_release.ps1
#endif

#define AppName "Me/Them Recorder"
#define AppExeName "MeThemRecorder.exe"
#define AppPublisher "Me/Them Recorder"
#define AppId "{A59AB44E-EF9C-49BA-A3B7-1F66B2E84DA2}"
#define SmokeAppId "{A59AB44E-EF9C-49BA-A3B7-1F66B2E84DA2}-ReleaseSmoke"

[Setup]
AppId={code:GetAppId}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\MeThemRecorder
DefaultGroupName={#AppName}
DisableDirPage=no
DisableProgramGroupPage=yes
AlwaysShowDirOnReadyPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.10240
OutputDir={#ReleaseDir}
OutputBaseFilename=MeThemRecorder-{#AppVersion}-Setup
SetupIconFile=..\frontend\src\assets\logo.ico
UninstallDisplayIcon={app}\{#AppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
UsePreviousAppDir=yes
UsePreviousLanguage=no
VersionInfoVersion={#AppNumericVersion}
VersionInfoProductName={#AppName}
VersionInfoProductVersion={#AppNumericVersion}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[CustomMessages]
english.CreateDesktopIcon=Create a desktop shortcut
english.AdditionalShortcuts=Additional shortcuts:
english.LaunchApp=Launch {#AppName}
russian.CreateDesktopIcon=Создать ярлык на рабочем столе
russian.AdditionalShortcuts=Дополнительные ярлыки:
russian.LaunchApp=Запустить {#AppName}

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalShortcuts}"; Flags: unchecked

[Files]
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Check: not IsReleaseSmoke
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon; Check: not IsReleaseSmoke

[Run]
Filename: "{app}\{#AppExeName}"; Description: "{cm:LaunchApp}"; Flags: nowait postinstall skipifsilent; Check: not IsReleaseSmoke and not IsAppUpdate
Filename: "{app}\{#AppExeName}"; Flags: nowait; Check: IsAppUpdate and not IsReleaseSmoke

[Code]
function IsReleaseSmoke(): Boolean;
begin
  Result := CompareText(ExpandConstant('{param:RELEASESMOKE|0}'), '1') = 0;
end;

function IsAppUpdate(): Boolean;
begin
  Result := CompareText(ExpandConstant('{param:UPDATEFROMAPP|0}'), '1') = 0;
end;

function GetAppId(Param: String): String;
begin
  if IsReleaseSmoke then
    Result := '{#SmokeAppId}'
  else
    Result := '{#AppId}';
end;
