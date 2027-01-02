; The Windows installer: wraps dist\NEWT (made by newt.spec) into dist\NEWT-Setup-<version>.exe.
; Installs for the person running it (no administrator needed), or for everyone if they choose.
;
;     iscc /DAppVersion=1.0.0 packaging\newt.iss

#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

[Setup]
AppId={{9AA188A5-BE61-4AC4-9005-CDDF2E74B4D7}
AppName=NEWT
AppVersion={#AppVersion}
AppPublisher=UW Neuroscience
AppPublisherURL=https://github.com/Neusci-UW/newt
DefaultDirName={autopf}\NEWT
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
ChangesAssociations=yes
OutputDir=..\dist
OutputBaseFilename=NEWT-Setup-{#AppVersion}
SetupIconFile=..\src\newt\icons\icon.ico
UninstallDisplayIcon={app}\NEWT.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\NEWT\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\NEWT"; Filename: "{app}\NEWT.exe"
Name: "{autodesktop}\NEWT"; Filename: "{app}\NEWT.exe"; Tasks: desktopicon

[Registry]
; .newt files open in NEWT with a double-click
Root: HKA; Subkey: "Software\Classes\.newt\OpenWithProgids"; ValueType: string; ValueName: "NEWT.file"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\NEWT.file"; ValueType: string; ValueName: ""; ValueData: "NEWT file"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\NEWT.file\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\NEWT.exe,0"
Root: HKA; Subkey: "Software\Classes\NEWT.file\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\NEWT.exe"" ""%1"""
; newt://join/... class join links open in NEWT (src\newt\joinlink.py)
Root: HKA; Subkey: "Software\Classes\newt"; ValueType: string; ValueName: ""; ValueData: "URL:NEWT class link"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\newt"; ValueType: string; ValueName: "URL Protocol"; ValueData: ""
Root: HKA; Subkey: "Software\Classes\newt\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\NEWT.exe"" ""%1"""

[Run]
Filename: "{app}\NEWT.exe"; Description: "{cm:LaunchProgram,NEWT}"; Flags: nowait postinstall skipifsilent
; an update from inside NEWT (src\newt\updater.py) runs this silently with /REOPEN=1
Filename: "{app}\NEWT.exe"; Flags: nowait runasoriginaluser; Check: Reopen

[Code]
function Reopen: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:REOPEN|0}') = '1');
end;
