; TunnelScout 1-Click Velvet Windows Installer (Inno Setup 6.7+)
; Compiles via: ISCC.exe /DAppVersion=1.8.1 installer\TunnelScout.iss

#ifndef AppVersion
  #define AppVersion "1.8.0"
#endif

[Setup]
AppId={{8F64D9C2-3F1B-4A6A-9D7A-9B0D3F7E1801}
AppName=TunnelScout
AppVersion={#AppVersion}
AppVerName=TunnelScout {#AppVersion}
AppPublisher=Amir Hossein Madadi
AppPublisherURL=https://github.com/Ah-madadi/TunnelScout
AppSupportURL=https://github.com/Ah-madadi/TunnelScout/issues
AppUpdatesURL=https://github.com/Ah-madadi/TunnelScout/releases
DefaultDirName={localappdata}\Programs\TunnelScout
DefaultGroupName=TunnelScout
AllowNoIcons=yes
DisableWelcomePage=no
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
DisableFinishedPage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=TunnelScout-Setup-windows-x64
SetupIconFile=..\assets\icons\tunnelscout.ico
UninstallDisplayIcon={app}\TunnelScout.exe
WizardStyle=modern dark windows11 hidebevels
WizardBackColor=#0B0D10
WizardImageBackColor=#101318
WizardImageFile=wizard-banner.png
WizardSmallImageFile=wizard-small.png
Compression=lzma2/max
SolidCompression=yes
CloseApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Files]
Source: "..\dist\TunnelScout.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\locations.json"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\TunnelScout"; Filename: "{app}\TunnelScout.exe"
Name: "{group}\{cm:UninstallProgram,TunnelScout}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\TunnelScout"; Filename: "{app}\TunnelScout.exe"; Check: ShouldCreateDesktopIcon

[Run]
Filename: "{app}\TunnelScout.exe"; Description: "{cm:LaunchProgram,TunnelScout}"; Flags: nowait postinstall skipifsilent
Filename: "https://windscribe.com/yo/dblis5jh"; Description: "Get a Windscribe account (+1 GB/month free referral bonus)"; Flags: shellexec postinstall unchecked skipifsilent; Check: NeedsWindscribeSignup

[Code]
var
  WindscribeCliPath: String;
  WindscribePresent: Boolean;
  WindscribeLoggedIn: Boolean;
  DownloadPage: TDownloadWizardPage;
  ChkDesktop: TNewCheckBox;
  ChkDownloadWS: TNewCheckBox;
  ChkReferral: TNewCheckBox;

function FindWindscribeCli(): String;
var
  Candidate, CustomPath: String;
begin
  Result := '';
  Candidate := ExpandConstant('{commonpf64}\Windscribe\windscribe-cli.exe');
  if FileExists(Candidate) then begin
    Result := Candidate;
    Exit;
  end;
  Candidate := ExpandConstant('{commonpf32}\Windscribe\windscribe-cli.exe');
  if FileExists(Candidate) then begin
    Result := Candidate;
    Exit;
  end;
  Candidate := FileSearch('windscribe-cli.exe', GetEnv('PATH'));
  if Candidate <> '' then begin
    Result := Candidate;
    Exit;
  end;
  if RegQueryStringValue(HKEY_LOCAL_MACHINE, 'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Windscribe_is1', 'InstallLocation', CustomPath) then begin
    Candidate := AddBackslash(CustomPath) + 'windscribe-cli.exe';
    if FileExists(Candidate) then
      Result := Candidate;
  end;
end;

function HasWindscribeCli(): Boolean;
begin
  WindscribeCliPath := FindWindscribeCli();
  Result := WindscribeCliPath <> '';
end;

function IsWindscribeLoggedIn(const CliPath: String): Boolean;
var
  OutFile, LowerText: String;
  OutAnsi: AnsiString;
  ErrCode: Integer;
begin
  Result := False;
  if CliPath = '' then
    Exit;
  OutFile := ExpandConstant('{tmp}\ws_status.txt');
  if Exec(ExpandConstant('{cmd}'), '/C ""' + CliPath + '" status > "' + OutFile + '" 2>&1"', '', SW_HIDE, ewWaitUntilTerminated, ErrCode) then begin
    if LoadStringFromFile(OutFile, OutAnsi) then begin
      LowerText := Lowercase(String(OutAnsi));
      Result := (Pos('logged in', LowerText) > 0) and (Pos('not logged in', LowerText) = 0);
    end;
  end;
end;

function ShouldCreateDesktopIcon(): Boolean;
begin
  Result := (ChkDesktop = nil) or ChkDesktop.Checked;
end;

function NeedsWindscribeSignup(): Boolean;
begin
  Result := WindscribePresent and (not WindscribeLoggedIn) and ((ChkReferral = nil) or (not ChkReferral.Checked));
end;

function ExtractFirstWindscribeExeUrl(const JsonText: String): String;
var
  Marker, Sub, Candidate: String;
  P, Q: Integer;
begin
  Result := '';
  Marker := '"browser_download_url"';
  Sub := JsonText;
  while True do begin
    P := Pos(Marker, Sub);
    if P = 0 then
      Break;
    Delete(Sub, 1, P + Length(Marker) - 1);
    P := Pos('https://', Sub);
    if P = 0 then
      Break;
    Delete(Sub, 1, P - 1);
    Q := Pos('"', Sub);
    if Q = 0 then
      Break;
    Candidate := Copy(Sub, 1, Q - 1);
    if (Pos('.exe', Lowercase(Candidate)) = Length(Candidate) - 3) and (Pos('arm64', Lowercase(Candidate)) = 0) then begin
      Result := Candidate;
      Exit;
    end;
    Delete(Sub, 1, Q);
  end;
end;

function TryDownloadFromUrl(const Url, BaseName, HintText: String): Boolean;
begin
  Result := False;
  DownloadPage.Clear;
  DownloadPage.SetText(HintText, Url);
  DownloadPage.Add(Url, BaseName, '');
  DownloadPage.Show;
  try
    try
      DownloadPage.Download;
      Result := FileExists(ExpandConstant('{tmp}\' + BaseName));
    except
      Result := False;
    end;
  finally
    DownloadPage.Hide;
  end;
end;

function DownloadAndInstallWindscribe(): Boolean;
var
  SetupPath, JsonPath, GithubUrl: String;
  JsonAnsi: AnsiString;
  ErrCode: Integer;
begin
  Result := False;
  SetupPath := ExpandConstant('{tmp}\WindscribeSetup.exe');

  { Stage 1: Official windscribe.com Windows installer endpoint }
  if not TryDownloadFromUrl(
    'https://windscribe.com/install/desktop/windows',
    'WindscribeSetup.exe',
    'Downloading official Windscribe Desktop App...'
  ) then begin
    { Stage 2: Official Windscribe/Desktop-App GitHub Releases fallback }
    JsonPath := ExpandConstant('{tmp}\ws_release.json');
    if TryDownloadFromUrl(
      'https://api.github.com/repos/Windscribe/Desktop-App/releases/latest',
      'ws_release.json',
      'Checking official Windscribe GitHub Releases mirror...'
    ) then begin
      if LoadStringFromFile(JsonPath, JsonAnsi) then begin
        GithubUrl := ExtractFirstWindscribeExeUrl(String(JsonAnsi));
        if GithubUrl <> '' then
          TryDownloadFromUrl(GithubUrl, 'WindscribeSetup.exe', 'Downloading Windscribe from GitHub Releases...');
      end;
    end;
  end;

  if FileExists(SetupPath) then begin
    if ShellExec('', SetupPath, '/SILENT /NORESTART', '', SW_SHOWNORMAL, ewWaitUntilTerminated, ErrCode) then begin
      Result := HasWindscribeCli();
    end;
  end;
end;

procedure InitializeWizard;
var
  TopY: Integer;
begin
  WindscribePresent := HasWindscribeCli();
  WindscribeLoggedIn := IsWindscribeLoggedIn(WindscribeCliPath);
  DownloadPage := CreateDownloadPage('Installing Prerequisites', 'Fetching official Windscribe Desktop App...', nil);
  DownloadPage.ShowBaseNameInsteadOfUrl := True;

  WizardForm.WelcomeLabel1.Caption := 'TunnelScout {#AppVersion}';
  if WindscribePresent then
    WizardForm.WelcomeLabel2.Caption :=
      'Windscribe CLI was detected and is ready.' + #13#10 + #13#10 +
      'TunnelScout tests Windscribe servers, protocols, ports, and real tunnel throughput to find the fastest reliable routes on your network.' + #13#10 + #13#10 +
      'Click Install to finish setup in seconds.'
  else
    WizardForm.WelcomeLabel2.Caption :=
      'Windscribe desktop app was not found on this PC.' + #13#10 + #13#10 +
      'Setup can automatically download and install the official Windscribe client for you, or install TunnelScout first if you prefer.' + #13#10 + #13#10 +
      'Click Install to continue.';

  TopY := WizardForm.WelcomeLabel2.Top + WizardForm.WelcomeLabel2.Height + ScaleY(18);

  ChkDesktop := TNewCheckBox.Create(WizardForm);
  ChkDesktop.Parent := WizardForm.WelcomePage;
  ChkDesktop.Left := WizardForm.WelcomeLabel2.Left;
  ChkDesktop.Top := TopY;
  ChkDesktop.Width := WizardForm.WelcomeLabel2.Width;
  ChkDesktop.Caption := 'Create a Desktop shortcut';
  ChkDesktop.Checked := True;
  TopY := TopY + ScaleY(26);

  if not WindscribePresent then begin
    ChkDownloadWS := TNewCheckBox.Create(WizardForm);
    ChkDownloadWS.Parent := WizardForm.WelcomePage;
    ChkDownloadWS.Left := WizardForm.WelcomeLabel2.Left;
    ChkDownloadWS.Top := TopY;
    ChkDownloadWS.Width := WizardForm.WelcomeLabel2.Width;
    ChkDownloadWS.Caption := 'Download & install official Windscribe Desktop App automatically';
    ChkDownloadWS.Checked := True;
    TopY := TopY + ScaleY(26);

    ChkReferral := TNewCheckBox.Create(WizardForm);
    ChkReferral.Parent := WizardForm.WelcomePage;
    ChkReferral.Left := WizardForm.WelcomeLabel2.Left;
    ChkReferral.Top := TopY;
    ChkReferral.Width := WizardForm.WelcomeLabel2.Width;
    ChkReferral.Caption := 'Open Windscribe free signup (+1 GB/month bonus referral)';
    ChkReferral.Checked := True;
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = wpWelcome then
    WizardForm.NextButton.Caption := '&Install';
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  ErrCode: Integer;
begin
  Result := True;
  if CurPageID = wpWelcome then begin
    if (not WindscribePresent) and (ChkReferral <> nil) and ChkReferral.Checked then begin
      ShellExec('open', 'https://windscribe.com/yo/dblis5jh', '', '', SW_SHOWNORMAL, ewNoWait, ErrCode);
    end;
    if (not WindscribePresent) and (ChkDownloadWS <> nil) and ChkDownloadWS.Checked and (not WizardSilent()) then begin
      if not DownloadAndInstallWindscribe() then begin
        MsgBox(
          'Could not download Windscribe automatically on this network (it may require a temporary proxy before your first VPN connects).' + #13#10 + #13#10 +
          'TunnelScout will finish installing now — install Windscribe from windscribe.com/download afterwards and sign in once.',
          mbInformation, MB_OK
        );
      end else begin
        WindscribePresent := True;
      end;
    end;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  AppExe, SafeExe, PsCmd: String;
  ErrCode: Integer;
begin
  Result := '';
  AppExe := ExpandConstant('{app}\TunnelScout.exe');
  if FileExists(AppExe) then begin
    SafeExe := AppExe;
    StringChangeEx(SafeExe, '''', '''''', True);
    PsCmd := '-NoProfile -ExecutionPolicy Bypass -Command "Get-Process -Name ''TunnelScout'' -ErrorAction SilentlyContinue | Where-Object { $_.Path -ieq ''' + SafeExe + ''' } | Stop-Process -Force -ErrorAction SilentlyContinue"';
    Exec('powershell.exe', PsCmd, '', SW_HIDE, ewWaitUntilTerminated, ErrCode);
    Sleep(400);
  end;
end;
