; OsuAudioCheck Windows 安装包（Inno Setup 6）
; 由 build.ps1 调用 ISCC.exe 编译，可通过 /DMyAppVersion=0.0.3 传入版本号。

#ifndef MyAppVersion
  #define MyAppVersion "0.0.3"
#endif

[Setup]
AppId={{1AA46F51-A5DA-4FAD-A98A-88EC9C1917A3}
AppName=OsuAudioCheck
AppVersion={#MyAppVersion}
AppVerName=OsuAudioCheck {#MyAppVersion}
AppPublisher=YeLing11111
AppPublisherURL=https://github.com/YeLing11111/osu-audio-check-tool
AppSupportURL=https://github.com/YeLing11111/osu-audio-check-tool
AppUpdatesURL=https://github.com/YeLing11111/osu-audio-check-tool/releases
DefaultDirName={localappdata}\Programs\OsuAudioCheck
DefaultGroupName=OsuAudioCheck
DisableProgramGroupPage=yes
DisableDirPage=no
DisableWelcomePage=no
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=OsuAudioCheck-Setup-{#MyAppVersion}
SetupIconFile=..\assets\app.ico
UninstallDisplayIcon={app}\OsuAudioCheck.exe
UninstallDisplayName=OsuAudioCheck
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
AllowNoIcons=yes
ShowLanguageDialog=auto

[Languages]
Name: "chinesesimp"; MessagesFile: "ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
chinesesimp.CreateDesktopIcon=创建桌面快捷方式
chinesesimp.AdditionalIcons=附加快捷方式：
chinesesimp.LaunchApp=立即运行 OsuAudioCheck
chinesesimp.DirNotWritable=无法写入所选安装目录：%1。请选择其他有写入权限的目录，或以管理员身份安装。
chinesesimp.AppComment=音频升频 / 合规检查与转换工具
english.CreateDesktopIcon=Create a &desktop shortcut
english.AdditionalIcons=Additional shortcuts:
english.LaunchApp=&Launch OsuAudioCheck now
english.DirNotWritable=Cannot write to the selected install directory: %1. Please choose another directory you have write access to, or install as administrator.
english.AppComment=Audio upsampling / compliance checker and converter

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\OsuAudioCheck.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\bin\ffmpeg.exe"; DestDir: "{app}\bin"; Flags: ignoreversion
Source: "..\dist\bin\ffprobe.exe"; DestDir: "{app}\bin"; Flags: ignoreversion
Source: "..\dist\assets\*"; DestDir: "{app}\assets"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\OsuAudioCheck"; Filename: "{app}\OsuAudioCheck.exe"; IconFilename: "{app}\assets\app.ico"; Comment: "{cm:AppComment}"
Name: "{autodesktop}\OsuAudioCheck"; Filename: "{app}\OsuAudioCheck.exe"; IconFilename: "{app}\assets\app.ico"; Comment: "{cm:AppComment}"; Tasks: desktopicon

[Run]
Filename: "{app}\OsuAudioCheck.exe"; WorkingDir: "{app}"; Description: "{cm:LaunchApp}"; Flags: nowait postinstall skipifsilent

[Code]
function CanWriteTarget(const Dir: String): Boolean;
var
  ProbeDir: String;
  ProbeFile: String;
begin
  ProbeDir := Dir;
  while (ProbeDir <> '') and (not DirExists(ProbeDir)) do
  begin
    if ExtractFileDir(ProbeDir) = ProbeDir then
    begin
      Result := False;
      Exit;
    end;
    ProbeDir := ExtractFileDir(ProbeDir);
  end;
  if ProbeDir = '' then
  begin
    Result := False;
    Exit;
  end;
  ProbeFile := AddBackslash(ProbeDir) + '.osuaudiocheck_write_test.tmp';
  Result := SaveStringToFile(ProbeFile, 'probe', False);
  if Result then
    DeleteFile(ProbeFile);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = wpSelectDir then
  begin
    if not CanWriteTarget(WizardDirValue) then
    begin
      MsgBox(FmtMessage(CustomMessage('DirNotWritable'), [WizardDirValue]), mbError, MB_OK);
      Result := False;
    end;
  end;
end;
