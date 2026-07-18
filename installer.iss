[Setup]
AppName=QHSE Chatbot
AppVersion=1.0
DefaultDirName={localappdata}\QHSE Chatbot
PrivilegesRequired=lowest
DefaultGroupName=QHSE Chatbot
OutputBaseFilename=QHSE-Chatbot-Setup
Compression=lzma2
SolidCompression=yes
DisableDirPage=no

[Files]
; 1. The main compiled executable from your dist folder
Source: "C:\Users\hp\OneDrive\Desktop\doc-chatbot\dist\qhse-chatbot.exe"; DestDir: "{app}"; Flags: ignoreversion

; 2. Your documentation folder
Source: "C:\Users\hp\OneDrive\Desktop\doc-chatbot\docs\*"; DestDir: "{app}\docs"; Flags: recursesubdirs createallsubdirs

; 3. Client-editable config (onlyifdoesntexist so reinstalls/updates don't overwrite client data)
Source: "C:\Users\hp\OneDrive\Desktop\doc-chatbot\config.yaml"; DestDir: "{app}"; Flags: onlyifdoesntexist

[Icons]
Name: "{group}\QHSE Chatbot"; Filename: "{app}\qhse-chatbot.exe"
Name: "{userdesktop}\QHSE Chatbot"; Filename: "{app}\qhse-chatbot.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"

[Run]
Filename: "{app}\qhse-chatbot.exe"; Description: "Launch QHSE Chatbot"; Flags: nowait postinstall skipifsilent