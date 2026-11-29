; Krov Document Control: Windows installer (Inno Setup). Built by build_windows.py, which
; fills the staging folder passed as /DStage=... and the version as /DAppVersion=...
#ifndef Stage
  #define Stage "stage"
#endif
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#ifndef OutputDir
  #define OutputDir "."
#endif

[Setup]
AppId={{6F1B3C2E-9A47-4D8B-9C1E-5B2A7D0E4F31}
AppName=Krov Document Control
AppVersion={#AppVersion}
AppVerName=Krov Document Control {#AppVersion}
AppPublisher=Krov
DefaultDirName={localappdata}\Programs\Krov Document Control
DefaultGroupName=Krov Document Control
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename=KrovDocumentControl-Setup-{#AppVersion}
SetupIconFile={#Stage}\launcher\krov-doccontrol.ico
UninstallDisplayIcon={app}\launcher\krov-doccontrol.ico
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
LicenseFile={#Stage}\README-FIRST.txt
CloseApplications=yes

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Krov Document Control"; Filename: "{app}\python\python.exe"; Parameters: """{app}\launcher\launcher.py"""; WorkingDir: "{app}\launcher"; IconFilename: "{app}\launcher\krov-doccontrol.ico"
Name: "{group}\Run validation (KDC-SVP-001)"; Filename: "{app}\python\python.exe"; Parameters: """{app}\launcher\launcher.py"" validate"; WorkingDir: "{app}\launcher"; IconFilename: "{app}\launcher\krov-doccontrol.ico"
Name: "{group}\Stop Krov Document Control"; Filename: "{app}\python\python.exe"; Parameters: """{app}\launcher\launcher.py"" stop"; WorkingDir: "{app}\launcher"
Name: "{group}\Validation plan and protocol (PDF)"; Filename: "{app}\docs\KDC-SVP-001 Software Validation Plan and Protocol.pdf"
Name: "{group}\Read me"; Filename: "{app}\README-FIRST.txt"
Name: "{autodesktop}\Krov Document Control"; Filename: "{app}\python\python.exe"; Parameters: """{app}\launcher\launcher.py"""; WorkingDir: "{app}\launcher"; IconFilename: "{app}\launcher\krov-doccontrol.ico"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Run]
Filename: "{app}\python\python.exe"; Parameters: """{app}\launcher\launcher.py"""; WorkingDir: "{app}\launcher"; Description: "Start Krov Document Control now"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "{app}\python\python.exe"; Parameters: """{app}\launcher\launcher.py"" stop"; WorkingDir: "{app}\launcher"; Flags: runhidden waituntilterminated; RunOnceId: "StopKrov"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\python\Lib\site-packages\__pycache__"
