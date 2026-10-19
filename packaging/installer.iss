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
#define AppExeName "MeThem.exe"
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
english.UninstallDataPrompt=Also delete Me/Them user data?%n%nYes removes settings, saved meetings, recordings, downloaded models and runtimes from:%n%1%n%nChoose No to keep them.
russian.CreateDesktopIcon=Создать ярлык на рабочем столе
russian.AdditionalShortcuts=Дополнительные ярлыки:
russian.LaunchApp=Запустить {#AppName}
russian.UninstallDataPrompt=Удалить также данные Me/Them?%n%n«Да» удалит настройки, сохранённые встречи, записи, скачанные модели и runtime из:%n%1%n%n«Нет» — оставить их.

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

[UninstallDelete]
; Older builds created their WebView2 profile next to the executable. Current
; builds use the writable data root. Remove any historical/fallback caches
; under either executable name, since they are not Setup-installed files
; (APP-010).
Type: filesandordirs; Name: "{app}\MeThem.exe.WebView2"
Type: filesandordirs; Name: "{app}\MeThemRecorder.exe.WebView2"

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

// Me/Them Recorder hides in the tray on WM_CLOSE (TrayController swallows the
// native close and hides the window), so Inno Setup's CloseApplications has no
// way to actually end the process. That left an exclusive lock on the binaries
// and the installer hit "DeleteFile failed; code 5" (Access Denied) when it
// tried to replace them. PrepareToInstall closes the running app — the current
// MeThem.exe and the legacy MeThemRecorder.exe name — before any [Files] entry
// is touched, so every launch path (manual double-click, the old
// in-app updater of v100..v122, the new detached waiter) frees the .exe files
// before the Setup copies them.
const
  APP_EXE = 'MeThem.exe';
  LEGACY_APP_EXE = 'MeThemRecorder.exe';

procedure StopAppImage(const ImageName: String; Force: Boolean);
var
  ResultCode: Integer;
  Parameters: String;
begin
  Parameters := '/IM "' + ImageName + '"';
  if Force then
    Parameters := Parameters + ' /F';
  ShellExec('open', 'taskkill', Parameters, '', SW_HIDE, ewNoWait, ResultCode);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if IsReleaseSmoke then
    Exit;
  // Soft close first: taskkill without /F sends WM_CLOSE to every running
  // instance of both names. The app exits cleanly and can flush
  // settings/meetings. Release smoke exits above, so it never touches the
  // user's real processes.
  StopAppImage(APP_EXE, False);
  StopAppImage(LEGACY_APP_EXE, False);
  Sleep(2500);
  // Force-kill whatever is still alive (a tray-hidden or wedged process that
  // swallowed WM_CLOSE). /F is unconditional; harmless if nothing matches.
  StopAppImage(APP_EXE, True);
  StopAppImage(LEGACY_APP_EXE, True);
  Sleep(1000);
end;

// Uninstall boundary (APP-010): the program folder ends up without
// app-generated files (the WebView2 profile is removed through
// [UninstallDelete]), while the per-user data root — settings, meetings,
// recordings, downloaded models and runtimes — is deleted only after an
// explicit confirmation. SuppressibleMsgBox returns the default button in a
// silent uninstall, so /VERYSILENT (and the release smoke uninstall) always
// keeps user data.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataRoot: String;
begin
  if CurUninstallStep <> usUninstall then
    Exit;
  DataRoot := ExpandConstant('{localappdata}\MeThemRecorder');
  if not DirExists(DataRoot) then
    Exit;
  if SuppressibleMsgBox(FmtMessage(CustomMessage('UninstallDataPrompt'), [DataRoot]),
       mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
    DelTree(DataRoot, True, True, True);
end;
