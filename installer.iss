; Установщик EngineX Player (Inno Setup 6)
#define AppName "EngineX Player"
#define AppVersion "1.2.80"
#define AppExe "EngineX Player.exe"

[Setup]
AppId={{B7A0C1D2-3E4F-4A5B-9C8D-1E2F3A4B5C6D}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=SubQ
DefaultDirName={autopf}\EngineX Player
DefaultGroupName=EngineX Player
DisableProgramGroupPage=yes
OutputDir=dist
OutputBaseFilename=EngineX-Player-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#AppExe}
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Дополнительно:"; Flags: checkedonce

[Files]
Source: "dist\{#AppExe}"; DestDir: "{app}"; Flags: ignoreversion
Source: "docs\THIRD_PARTY_LICENSES.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Запустить {#AppName}"; Flags: nowait postinstall skipifsilent

[Registry]
; Проводник: «Открыть с помощью» и выбор по умолчанию (двойной клик открывает файл в EngineX)
Root: HKLM; Subkey: "Software\Classes\EngineXPlayer.Video"; ValueType: string; ValueData: "EngineX Player Video"; Flags: uninsdeletekey
Root: HKLM; Subkey: "Software\Classes\EngineXPlayer.Video\DefaultIcon"; ValueType: string; ValueData: "{app}\{#AppExe},0"
Root: HKLM; Subkey: "Software\Classes\EngineXPlayer.Video\shell\open\command"; ValueType: string; ValueData: """{app}\{#AppExe}"" ""%1"""
Root: HKLM; Subkey: "Software\Classes\EngineXPlayer.Audio"; ValueType: string; ValueData: "EngineX Player Audio"; Flags: uninsdeletekey
Root: HKLM; Subkey: "Software\Classes\EngineXPlayer.Audio\DefaultIcon"; ValueType: string; ValueData: "{app}\{#AppExe},0"
Root: HKLM; Subkey: "Software\Classes\EngineXPlayer.Audio\shell\open\command"; ValueType: string; ValueData: """{app}\{#AppExe}"" ""%1"""
Root: HKLM; Subkey: "Software\Classes\.mp4\OpenWithProgids"; ValueName: "EngineXPlayer.Video"; ValueType: none; Flags: uninsdeletevalue
Root: HKLM; Subkey: "Software\Classes\.mkv\OpenWithProgids"; ValueName: "EngineXPlayer.Video"; ValueType: none; Flags: uninsdeletevalue
Root: HKLM; Subkey: "Software\Classes\.webm\OpenWithProgids"; ValueName: "EngineXPlayer.Video"; ValueType: none; Flags: uninsdeletevalue
Root: HKLM; Subkey: "Software\Classes\.mov\OpenWithProgids"; ValueName: "EngineXPlayer.Video"; ValueType: none; Flags: uninsdeletevalue
Root: HKLM; Subkey: "Software\Classes\.avi\OpenWithProgids"; ValueName: "EngineXPlayer.Video"; ValueType: none; Flags: uninsdeletevalue
Root: HKLM; Subkey: "Software\Classes\.ts\OpenWithProgids"; ValueName: "EngineXPlayer.Video"; ValueType: none; Flags: uninsdeletevalue
Root: HKLM; Subkey: "Software\Classes\.m2ts\OpenWithProgids"; ValueName: "EngineXPlayer.Video"; ValueType: none; Flags: uninsdeletevalue
Root: HKLM; Subkey: "Software\Classes\.flv\OpenWithProgids"; ValueName: "EngineXPlayer.Video"; ValueType: none; Flags: uninsdeletevalue
Root: HKLM; Subkey: "Software\Classes\.wmv\OpenWithProgids"; ValueName: "EngineXPlayer.Video"; ValueType: none; Flags: uninsdeletevalue
Root: HKLM; Subkey: "Software\Classes\.mpg\OpenWithProgids"; ValueName: "EngineXPlayer.Video"; ValueType: none; Flags: uninsdeletevalue
Root: HKLM; Subkey: "Software\Classes\.mpeg\OpenWithProgids"; ValueName: "EngineXPlayer.Video"; ValueType: none; Flags: uninsdeletevalue
Root: HKLM; Subkey: "Software\Classes\.m4v\OpenWithProgids"; ValueName: "EngineXPlayer.Video"; ValueType: none; Flags: uninsdeletevalue
Root: HKLM; Subkey: "Software\Classes\.mp3\OpenWithProgids"; ValueName: "EngineXPlayer.Audio"; ValueType: none; Flags: uninsdeletevalue
Root: HKLM; Subkey: "Software\Classes\.flac\OpenWithProgids"; ValueName: "EngineXPlayer.Audio"; ValueType: none; Flags: uninsdeletevalue
Root: HKLM; Subkey: "Software\Classes\.ogg\OpenWithProgids"; ValueName: "EngineXPlayer.Audio"; ValueType: none; Flags: uninsdeletevalue
Root: HKLM; Subkey: "Software\Classes\.opus\OpenWithProgids"; ValueName: "EngineXPlayer.Audio"; ValueType: none; Flags: uninsdeletevalue
Root: HKLM; Subkey: "Software\Classes\.m4a\OpenWithProgids"; ValueName: "EngineXPlayer.Audio"; ValueType: none; Flags: uninsdeletevalue
Root: HKLM; Subkey: "Software\Classes\.aac\OpenWithProgids"; ValueName: "EngineXPlayer.Audio"; ValueType: none; Flags: uninsdeletevalue
Root: HKLM; Subkey: "Software\Classes\.wav\OpenWithProgids"; ValueName: "EngineXPlayer.Audio"; ValueType: none; Flags: uninsdeletevalue
Root: HKLM; Subkey: "Software\Classes\.wma\OpenWithProgids"; ValueName: "EngineXPlayer.Audio"; ValueType: none; Flags: uninsdeletevalue
