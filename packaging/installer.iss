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

[Setup]
AppId={{A59AB44E-EF9C-49BA-A3B7-1F66B2E84DA2}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\MeThemRecorder
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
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
VersionInfoVersion={#AppNumericVersion}
VersionInfoProductName={#AppName}
VersionInfoProductVersion={#AppNumericVersion}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Дополнительные ярлыки:"; Flags: unchecked

[Files]
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Запустить {#AppName}"; Flags: nowait postinstall skipifsilent
