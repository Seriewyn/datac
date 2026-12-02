[Setup]
AppId=DATAC
AppName=DATAC
AppVersion=1.0
DefaultDirName={localappdata}\Programs\DATAC
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=src\resources\datac.ico
UninstallDisplayIcon={app}\DATAC.exe
OutputDir=dist
OutputBaseFilename=DATAC-Setup-1.0-windows-x86_64
WizardStyle=modern

[Files]
Source: "dist\DATAC.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\DATAC"; Filename: "{app}\DATAC.exe"; WorkingDir: "{app}"