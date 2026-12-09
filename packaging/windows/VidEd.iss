; Inno Setup 6 script for the VidEd Windows installer.
; Build with packaging\windows\build.ps1, which runs PyInstaller first.
;
; Python and Qt are bundled inside the app, so the installer only checks the
; external pieces VidEd needs:
;   * FFmpeg (ffmpeg.exe and ffprobe.exe) for reading and exporting video
;   * Microsoft Visual C++ Redistributable 2015-2022 (x64)
; Anything missing is listed, and on "Yes" it is downloaded and installed.
; FFmpeg goes into VidEd's own "bin" folder, where the app looks first.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

#define FFmpegUrl "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
#define VCRedistUrl "https://aka.ms/vs/17/release/vc_redist.x64.exe"

[Setup]
AppId={{6F0C6E0B-3C4B-4C55-9B8E-2D7A1C5E9A41}
AppName=VidEd
AppVersion={#AppVersion}
AppVerName=VidEd {#AppVersion}
AppPublisher=VidEd
DefaultDirName={autopf}\VidEd
DefaultGroupName=VidEd
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\VidEd.exe
OutputDir=Output
OutputBaseFilename=VidEd-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
PrivilegesRequired=admin
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\..\dist\VidEd\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\VidEd"; Filename: "{app}\VidEd.exe"
Name: "{autodesktop}\VidEd"; Filename: "{app}\VidEd.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\VidEd.exe"; Description: "{cm:LaunchProgram,VidEd}"; Flags: nowait postinstall skipifsilent

[Registry]
; VidEd's saved preferences (last folder, quality). Not created here, only
; removed on uninstall so nothing is left behind.
Root: HKCU; Subkey: "Software\VidEd"; Flags: uninsdeletekey dontcreatekey

[UninstallDelete]
; FFmpeg downloaded by the installer.
Type: filesandordirs; Name: "{app}\bin"

[Code]
var
  NeedFFmpeg, NeedVCRedist: Boolean;
  InstallDeps: Boolean;
  DownloadPage: TDownloadWizardPage;

function CommandFound(const Name: String): Boolean;
var
  Code: Integer;
begin
  Result := Exec(ExpandConstant('{cmd}'), '/C where ' + Name + ' >nul 2>&1', '',
                 SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
end;

function FFmpegInFolder(const Dir: String): Boolean;
begin
  Result := FileExists(AddBackslash(Dir) + 'ffmpeg.exe') and
            FileExists(AddBackslash(Dir) + 'ffprobe.exe');
end;

function FFmpegPresent: Boolean;
begin
  Result := (CommandFound('ffmpeg.exe') and CommandFound('ffprobe.exe')) or
            FFmpegInFolder(ExpandConstant('{autopf}\VidEd\bin'));
end;

function VCRedistPresent: Boolean;
var
  Installed: Cardinal;
begin
  Result := RegQueryDWordValue(HKLM64, 'SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64',
                               'Installed', Installed) and (Installed = 1);
end;

function OnDownloadProgress(const Url, FileName: String; const Progress, ProgressMax: Int64): Boolean;
begin
  Result := True;
end;

function InitializeSetup: Boolean;
var
  Missing: String;
begin
  Result := True;
  NeedFFmpeg := not FFmpegPresent;
  NeedVCRedist := not VCRedistPresent;
  InstallDeps := False;

  Missing := '';
  if NeedFFmpeg then
    Missing := Missing + '  - FFmpeg (ffmpeg and ffprobe), used to read and export video' + #13#10;
  if NeedVCRedist then
    Missing := Missing + '  - Microsoft Visual C++ Redistributable 2015-2022 (x64)' + #13#10;

  if Missing = '' then
    Exit;

  if SuppressibleMsgBox(
       'Checked dependencies. VidEd needs these components, which were not found on this PC:' + #13#10#13#10 +
       Missing + #13#10 +
       'Install them automatically now? (This needs an internet connection.)',
       mbConfirmation, MB_YESNO, IDYES) = IDYES then
    InstallDeps := True
  else
    SuppressibleMsgBox(
      'VidEd will be installed without them.' + #13#10#13#10 +
      'VidEd cannot open or export videos until FFmpeg is installed. You can run this ' +
      'installer again later, or install FFmpeg yourself (for example: winget install Gyan.FFmpeg).',
      mbInformation, MB_OK, IDOK);
end;

procedure InitializeWizard;
begin
  DownloadPage := CreateDownloadPage(SetupMessage(msgWizardPreparing),
                                     'Downloading the missing components...', @OnDownloadProgress);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID <> wpReady) or not InstallDeps then
    Exit;

  DownloadPage.Clear;
  if NeedFFmpeg then
    DownloadPage.Add('{#FFmpegUrl}', 'ffmpeg.zip', '');
  if NeedVCRedist then
    DownloadPage.Add('{#VCRedistUrl}', 'vc_redist.x64.exe', '');
  DownloadPage.Show;
  try
    try
      DownloadPage.Download;
    except
      if DownloadPage.AbortedByUser then
        Result := False
      else if SuppressibleMsgBox(
                'Could not download the missing components:' + #13#10 + GetExceptionMessage + #13#10#13#10 +
                'Continue installing VidEd without them?', mbError, MB_YESNO, IDYES) = IDYES then
        InstallDeps := False
      else
        Result := False;
    end;
  finally
    DownloadPage.Hide;
  end;
end;

procedure InstallVCRedist;
var
  Code: Integer;
begin
  WizardForm.StatusLabel.Caption := 'Installing Microsoft Visual C++ Redistributable...';
  if not Exec(ExpandConstant('{tmp}\vc_redist.x64.exe'), '/install /quiet /norestart', '',
              SW_HIDE, ewWaitUntilTerminated, Code) or
     ((Code <> 0) and (Code <> 1638) and (Code <> 3010)) then
    SuppressibleMsgBox('The Visual C++ Redistributable did not install (code ' + IntToStr(Code) + ').' + #13#10 +
                       'You can get it from https://aka.ms/vs/17/release/vc_redist.x64.exe',
                       mbError, MB_OK, IDOK);
end;

procedure InstallFFmpeg;
var
  Code: Integer;
  Script, BinDir: String;
begin
  WizardForm.StatusLabel.Caption := 'Installing FFmpeg...';
  BinDir := ExpandConstant('{app}\bin');
  Script :=
    '$ErrorActionPreference = ''Stop''; ' +
    '$d = Join-Path ''' + ExpandConstant('{tmp}') + ''' ''ffmpeg-x''; ' +
    'Expand-Archive -LiteralPath ''' + ExpandConstant('{tmp}\ffmpeg.zip') + ''' -DestinationPath $d -Force; ' +
    'New-Item -ItemType Directory -Force -Path ''' + BinDir + ''' | Out-Null; ' +
    'Get-ChildItem -Path $d -Recurse -Include ffmpeg.exe,ffprobe.exe | ' +
    'Copy-Item -Destination ''' + BinDir + ''' -Force';
  Exec('powershell.exe', '-NoProfile -NonInteractive -ExecutionPolicy Bypass -Command "' + Script + '"',
       '', SW_HIDE, ewWaitUntilTerminated, Code);
  if not FFmpegInFolder(BinDir) then
    SuppressibleMsgBox('FFmpeg could not be installed automatically.' + #13#10 +
                       'Install it yourself (for example: winget install Gyan.FFmpeg), ' +
                       'or copy ffmpeg.exe and ffprobe.exe into ' + BinDir + '.',
                       mbError, MB_OK, IDOK);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and InstallDeps then
  begin
    if NeedVCRedist then
      InstallVCRedist;
    if NeedFFmpeg then
      InstallFFmpeg;
  end;
end;
