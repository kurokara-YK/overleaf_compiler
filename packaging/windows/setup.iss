; Inno Setup の設定。packaging/windows/build.ps1 から使う（ISCC.exe packaging/windows/setup.iss）。
; dist/overleaf-compiler（PyInstaller で作ったフォルダ）を、overleaf-compiler-setup-<版>.exe にまとめる。
;
; 入れるもの   本体（exe と同梱物）・スタートメニュー（本体と「設定」）・ユーザーの PATH（端末の overleaf-compiler）
; 入れないもの TeX Live・pandoc・gh（初めて開いたときのセットアップの画面で入れる）
; 管理者の権限は要らない（ユーザーのフォルダ %LOCALAPPDATA%\Programs に入れる）。「アプリと機能」から消せる

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{8C7E3B52-4F0A-4E61-9D7B-6B2F1A3C9E10}
AppName=overleaf-compiler
AppVersion={#AppVersion}
AppPublisher=kurokara-YK
AppPublisherURL=https://github.com/kurokara-YK/overleaf_compiler
DefaultDirName={localappdata}\Programs\overleaf-compiler
DefaultGroupName=overleaf-compiler
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\..\dist
OutputBaseFilename=overleaf-compiler-setup-{#AppVersion}
SetupIconFile=..\..\share\overleaf-compiler.ico
UninstallDisplayIcon={app}\overleaf-compiler-gui.exe
UninstallDisplayName=overleaf-compiler
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ChangesEnvironment=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Languages]
Name: "japanese"; MessagesFile: "compiler:Languages\Japanese.isl"

[Tasks]
Name: "desktopicon"; Description: "デスクトップにアイコンを作る"; GroupDescription: "追加のアイコン:"; Flags: unchecked
Name: "addpath"; Description: "端末（PowerShell）で overleaf-compiler コマンドを使えるようにする"; GroupDescription: "そのほか:"

[Files]
Source: "..\..\dist\overleaf-compiler\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\overleaf-compiler"; Filename: "{app}\overleaf-compiler-gui.exe"; Parameters: "app"; \
  Comment: "Overleaf の原稿をローカルで編集・コンパイルする"
Name: "{group}\overleaf-compiler 設定"; Filename: "{app}\overleaf-compiler-gui.exe"; Parameters: "settings"; \
  Comment: "サーバーの停止・セットアップのやり直し・原稿の置き場所"
Name: "{userdesktop}\overleaf-compiler"; Filename: "{app}\overleaf-compiler-gui.exe"; Parameters: "app"; Tasks: desktopicon

[Registry]
; ユーザーの PATH に本体のフォルダを足す（消すときは [Code] で外す）
Root: HKCU; Subkey: "Environment"; ValueType: expandsz; ValueName: "Path"; ValueData: "{olddata};{app}"; \
  Tasks: addpath; Check: NeedsAddPath(ExpandConstant('{app}'))

[Run]
; 最後の画面の「overleaf-compiler を開く」。TeX Live が無ければ、先にセットアップの画面が出る
Filename: "{app}\overleaf-compiler-gui.exe"; Parameters: "app"; Description: "overleaf-compiler を開く（初回は TeX Live などを入れる画面が出ます）"; \
  Flags: nowait postinstall skipifsilent

[UninstallRun]
; 裏のサーバとアプリのウィンドウを止めてから消す
Filename: "{app}\overleaf-compiler.exe"; Parameters: "stop"; Flags: runhidden; RunOnceId: "StopServer"

[Code]
function NeedsAddPath(Dir: string): Boolean;
var
  Path: string;
begin
  if not RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', Path) then
    Path := '';
  Result := Pos(';' + Uppercase(Dir) + ';', ';' + Uppercase(Path) + ';') = 0;
end;

procedure RemovePath(Dir: string);
var
  Path: string;
  P: Integer;
begin
  if not RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', Path) then
    exit;
  P := Pos(';' + Uppercase(Dir) + ';', ';' + Uppercase(Path) + ';');
  if P = 0 then
    exit;
  if P = 1 then
    Delete(Path, 1, Length(Dir) + 1)        { 先頭: Dir とその後ろの ; }
  else
    Delete(Path, P - 1, Length(Dir) + 1);   { 途中・最後: その前の ; と Dir }
  RegWriteExpandStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', Path);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    RemovePath(ExpandConstant('{app}'));
end;
