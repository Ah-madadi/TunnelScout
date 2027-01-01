; TunnelScout v2 Velvet Windows Installer (Inno Setup 6.7+, PySide6 --onedir bundle)
; Compiles via: ISCC.exe /DAppVersion=2.0.2 packaging\windows\TunnelScout.iss

#ifndef AppVersion
  #define AppVersion "2.0.13"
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
OutputDir=..\..\dist
OutputBaseFilename=TunnelScout-Setup-windows-x64
SetupIconFile=..\..\assets\icons\tunnelscout.ico
UninstallDisplayIcon={app}\TunnelScout.exe
UninstallDisplayName=TunnelScout {#AppVersion}
VersionInfoVersion={#AppVersion}.0
VersionInfoProductName=TunnelScout
WizardStyle=modern dark windows11 hidebevels
WizardBackColor=#121215
WizardImageBackColor=#161519
WizardImageStretch=yes
WizardImageFile=wizard-banner.png
WizardSmallImageFile=wizard-small.png
Compression=lzma2/max
SolidCompression=yes
CloseApplications=no
RestartApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[InstallDelete]
; Clear stale PyInstaller runtime binaries on upgrades while keeping any legacy v1.8 user files for migration.
Type: filesandordirs; Name: "{app}\_internal"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\..\dist\TunnelScout\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\TunnelScout"; Filename: "{app}\TunnelScout.exe"
Name: "{group}\{cm:UninstallProgram,TunnelScout}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\TunnelScout"; Filename: "{app}\TunnelScout.exe"; Check: ShouldCreateDesktopIcon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "TunnelScout"; ValueData: """{app}\TunnelScout.exe"" --minimized"; Flags: uninsdeletevalue; Check: ShouldEnableAutostart

[Run]
Filename: "{app}\TunnelScout.exe"; Description: "{cm:LaunchProgram,TunnelScout}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\TunnelScout.exe"; Flags: nowait postinstall; Check: ShouldRelaunchSilentUpdate
Filename: "https://windscribe.com/yo/dblis5jh"; Description: "Get a Windscribe account (+1 GB/month free referral bonus)"; Flags: shellexec postinstall unchecked skipifsilent; Check: NeedsWindscribeSignup

[Code]
var
  WindscribeCliPath: String;
  WindscribePresent: Boolean;
  WindscribeLoggedIn: Boolean;
  DownloadPage: TDownloadWizardPage;
  StatusPanel: TPanel;
  StatusLabel: TNewStaticText;
  ChkDesktop: TNewCheckBox;
  ChkAutostart: TNewCheckBox;
  ChkDownloadWS: TNewCheckBox;
  ChkReferral: TNewCheckBox;
  LblInstallDir: TNewStaticText;
  BtnChangeDir: TNewButton;

function FindWindscribeCli(): String;
var
  Candidate, CustomPath: String;
begin
  Result := '';
  Candidate := ExpandConstant('{commonpf64}\Windscribe\windscribe-cli.exe');
  if FileExists(Candidate) then begin Result := Candidate; Exit; end;
  Candidate := ExpandConstant('{commonpf32}\Windscribe\windscribe-cli.exe');
  if FileExists(Candidate) then begin Result := Candidate; Exit; end;
  Candidate := FileSearch('windscribe-cli.exe', GetEnv('PATH'));
  if Candidate <> '' then begin Result := Candidate; Exit; end;
  if RegQueryStringValue(HKEY_LOCAL_MACHINE, 'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Windscribe_is1', 'InstallLocation', CustomPath) then begin
    Candidate := AddBackslash(CustomPath) + 'windscribe-cli.exe';
    if FileExists(Candidate) then Result := Candidate;
  end;
end;

function HasWindscribeCli(): Boolean;
begin
  WindscribeCliPath := FindWindscribeCli();
  Result := WindscribeCliPath <> '';
end;

function IsWindscribeLoggedIn(const CliPath: String): Boolean;
var
  OutFile, SafeCli, SafeOut, PsCmd, LowerText: String;
  OutAnsi: AnsiString;
  ErrCode: Integer;
begin
  Result := False;
  if (CliPath = '') or WizardSilent() then Exit;
  OutFile := ExpandConstant('{tmp}\ws_status.txt');
  DeleteFile(OutFile);
  SafeCli := CliPath;
  SafeOut := OutFile;
  StringChangeEx(SafeCli, '''', '''''', True);
  StringChangeEx(SafeOut, '''', '''''', True);
  PsCmd :=
    '-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -Command ' +
    '"$p = Start-Process -FilePath ''' + SafeCli + ''' -ArgumentList ''status'' -NoNewWindow -PassThru -RedirectStandardOutput ''' + SafeOut + ''' -RedirectStandardError ([IO.Path]::GetTempFileName()); ' +
    'if ($p -and -not $p.WaitForExit(2500)) { try { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue } catch {} }"';
  if Exec('powershell.exe', PsCmd, '', SW_HIDE, ewWaitUntilTerminated, ErrCode) then begin
    if FileExists(OutFile) and LoadStringFromFile(OutFile, OutAnsi) then begin
      LowerText := Lowercase(String(OutAnsi));
      Result := (Pos('logged in', LowerText) > 0) and (Pos('not logged in', LowerText) = 0);
    end;
  end;
end;

function HasCmdSwitch(const Name: String): Boolean;
var
  I: Integer;
  Target, Arg: String;
begin
  Result := False;
  Target := '/' + Uppercase(Name);
  for I := 1 to ParamCount do begin
    Arg := Uppercase(ParamStr(I));
    if (Arg = Target) or (Pos(Target + '=', Arg) = 1) then begin
      Result := True;
      Exit;
    end;
  end;
end;

function ShouldRelaunchSilentUpdate(): Boolean;
begin
  Result := WizardSilent() and (HasCmdSwitch('LAUNCHAFTERUPDATE') or HasCmdSwitch('RESTARTAPPLICATIONS'));
end;

function ShouldCreateDesktopIcon(): Boolean;
begin
  Result := (ChkDesktop = nil) or ChkDesktop.Checked;
end;

function ShouldEnableAutostart(): Boolean;
begin
  Result := (ChkAutostart <> nil) and ChkAutostart.Checked;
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
    if P = 0 then Break;
    Delete(Sub, 1, P + Length(Marker) - 1);
    P := Pos('https://', Sub);
    if P = 0 then Break;
    Delete(Sub, 1, P - 1);
    Q := Pos('"', Sub);
    if Q = 0 then Break;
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
  if not TryDownloadFromUrl('https://windscribe.com/install/desktop/windows', 'WindscribeSetup.exe', 'Downloading official Windscribe Desktop App...') then begin
    JsonPath := ExpandConstant('{tmp}\ws_release.json');
    if TryDownloadFromUrl('https://api.github.com/repos/Windscribe/Desktop-App/releases/latest', 'ws_release.json', 'Checking Windscribe GitHub Releases...') then begin
      if LoadStringFromFile(JsonPath, JsonAnsi) then begin
        GithubUrl := ExtractFirstWindscribeExeUrl(String(JsonAnsi));
        if GithubUrl <> '' then
          TryDownloadFromUrl(GithubUrl, 'WindscribeSetup.exe', 'Downloading Windscribe from GitHub Releases...');
      end;
    end;
  end;
  if FileExists(SetupPath) then begin
    if ShellExec('', SetupPath, '/SILENT /NORESTART', '', SW_SHOWNORMAL, ewWaitUntilTerminated, ErrCode) then
      Result := HasWindscribeCli();
  end;
end;

procedure UpdateInstallDirLabel();
begin
  if LblInstallDir <> nil then
    LblInstallDir.Caption := 'Install to: ' + WizardForm.DirEdit.Text;
end;

procedure OnChangeDirClick(Sender: TObject);
var
  Chosen: String;
begin
  Chosen := WizardForm.DirEdit.Text;
  if BrowseForFolder('Select the folder where TunnelScout should be installed:', Chosen, True) then begin
    WizardForm.DirEdit.Text := Chosen;
    UpdateInstallDirLabel();
  end;
end;

procedure InitializeWizard;
var
  ContentLeft, ContentWidth, TopY, FooterTop: Integer;
begin
  WindscribePresent := HasWindscribeCli();
  WindscribeLoggedIn := IsWindscribeLoggedIn(WindscribeCliPath);
  DownloadPage := CreateDownloadPage('Installing Prerequisites', 'Fetching official Windscribe Desktop App...', nil);
  DownloadPage.ShowBaseNameInsteadOfUrl := True;

  ContentLeft := WizardForm.WelcomeLabel2.Left;
  ContentWidth := WizardForm.WelcomePage.ClientWidth - ContentLeft - ScaleX(20);

  WizardForm.WelcomeLabel1.Anchors := [akLeft, akTop, akRight];
  WizardForm.WelcomeLabel1.Width := ContentWidth;
  WizardForm.WelcomeLabel1.AutoSize := True;
  WizardForm.WelcomeLabel1.Caption := 'TunnelScout {#AppVersion}';

  WizardForm.WelcomeLabel2.Anchors := [akLeft, akTop, akRight];
  WizardForm.WelcomeLabel2.Top := WizardForm.WelcomeLabel1.Top + WizardForm.WelcomeLabel1.Height + ScaleY(10);
  WizardForm.WelcomeLabel2.Width := ContentWidth;
  WizardForm.WelcomeLabel2.AutoSize := True;
  if WindscribePresent then
    WizardForm.WelcomeLabel2.Caption :=
      'Find the fastest Windscribe servers, protocols, ports, and real HTTPS speeds on your network — ready to install in seconds.'
  else
    WizardForm.WelcomeLabel2.Caption :=
      'TunnelScout works with the official Windscribe desktop app. Setup can fetch and install Windscribe for you or install TunnelScout first.';

  // Compact Velvet status banner
  TopY := WizardForm.WelcomeLabel2.Top + WizardForm.WelcomeLabel2.Height + ScaleY(14);
  StatusPanel := TPanel.Create(WizardForm);
  StatusPanel.Parent := WizardForm.WelcomePage;
  StatusPanel.ParentBackground := False;
  StatusPanel.BevelOuter := bvNone;
  StatusPanel.Color := $00221E20;
  StatusPanel.Left := ContentLeft;
  StatusPanel.Top := TopY;
  StatusPanel.Width := ContentWidth;
  StatusPanel.Height := ScaleY(32);
  StatusPanel.Anchors := [akLeft, akTop, akRight];

  StatusLabel := TNewStaticText.Create(WizardForm);
  StatusLabel.Parent := StatusPanel;
  StatusLabel.Left := ScaleX(12);
  StatusLabel.Top := ScaleY(8);
  StatusLabel.Width := ContentWidth - ScaleX(24);
  StatusLabel.Font.Style := [fsBold];
  if WindscribePresent then begin
    StatusLabel.Font.Color := $008DD658;
    StatusLabel.Caption := '●  Windscribe CLI detected — ready to scout';
  end else begin
    StatusLabel.Font.Color := $006DC4F2;
    StatusLabel.Caption := '●  Windscribe Desktop App not detected on this PC';
  end;

  TopY := TopY + StatusPanel.Height + ScaleY(16);

  ChkDesktop := TNewCheckBox.Create(WizardForm);
  ChkDesktop.Parent := WizardForm.WelcomePage;
  ChkDesktop.Left := ContentLeft;
  ChkDesktop.Top := TopY;
  ChkDesktop.Width := ContentWidth;
  ChkDesktop.Caption := 'Create a Desktop shortcut';
  ChkDesktop.Checked := True;
  TopY := TopY + ScaleY(23);

  ChkAutostart := TNewCheckBox.Create(WizardForm);
  ChkAutostart.Parent := WizardForm.WelcomePage;
  ChkAutostart.Left := ContentLeft;
  ChkAutostart.Top := TopY;
  ChkAutostart.Width := ContentWidth;
  ChkAutostart.Caption := 'Start TunnelScout minimized when Windows starts';
  ChkAutostart.Checked := False;
  TopY := TopY + ScaleY(23);

  if not WindscribePresent then begin
    ChkDownloadWS := TNewCheckBox.Create(WizardForm);
    ChkDownloadWS.Parent := WizardForm.WelcomePage;
    ChkDownloadWS.Left := ContentLeft;
    ChkDownloadWS.Top := TopY;
    ChkDownloadWS.Width := ContentWidth;
    ChkDownloadWS.Caption := 'Download & install official Windscribe Desktop App';
    ChkDownloadWS.Checked := True;
    TopY := TopY + ScaleY(23);
  end;

  if (not WindscribePresent) or (not WindscribeLoggedIn) then begin
    ChkReferral := TNewCheckBox.Create(WizardForm);
    ChkReferral.Parent := WizardForm.WelcomePage;
    ChkReferral.Left := ContentLeft;
    ChkReferral.Top := TopY;
    ChkReferral.Width := ContentWidth;
    ChkReferral.Caption := 'Open Windscribe free signup (+1 GB/month bonus)';
    ChkReferral.Checked := not WindscribePresent;
  end;

  // Compact bottom install-path row with Change... button
  FooterTop := WizardForm.WelcomePage.ClientHeight - ScaleY(34);
  BtnChangeDir := TNewButton.Create(WizardForm);
  BtnChangeDir.Parent := WizardForm.WelcomePage;
  BtnChangeDir.Width := ScaleX(78);
  BtnChangeDir.Height := ScaleY(24);
  BtnChangeDir.Left := ContentLeft + ContentWidth - BtnChangeDir.Width;
  BtnChangeDir.Top := FooterTop - ScaleY(3);
  BtnChangeDir.Anchors := [akRight, akBottom];
  BtnChangeDir.Caption := 'Change...';
  BtnChangeDir.OnClick := @OnChangeDirClick;

  LblInstallDir := TNewStaticText.Create(WizardForm);
  LblInstallDir.Parent := WizardForm.WelcomePage;
  LblInstallDir.Left := ContentLeft;
  LblInstallDir.Top := FooterTop + ScaleY(2);
  LblInstallDir.Width := ContentWidth - BtnChangeDir.Width - ScaleX(10);
  LblInstallDir.AutoSize := False;
  LblInstallDir.Height := ScaleY(20);
  LblInstallDir.Anchors := [akLeft, akRight, akBottom];
  LblInstallDir.Font.Color := $00A39C92;
  UpdateInstallDirLabel();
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
    if (ChkReferral <> nil) and ChkReferral.Checked and (not WizardSilent()) then
      ShellExec('open', 'https://windscribe.com/yo/dblis5jh', '', '', SW_SHOWNORMAL, ewNoWait, ErrCode);
    if (not WindscribePresent) and (ChkDownloadWS <> nil) and ChkDownloadWS.Checked and (not WizardSilent()) then begin
      if not DownloadAndInstallWindscribe() then
        MsgBox('Could not download Windscribe automatically. Install Windscribe from windscribe.com/download afterwards.', mbInformation, MB_OK)
      else
        WindscribePresent := True;
    end;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ErrCode: Integer;
begin
  Result := '';
  if FileExists(ExpandConstant('{app}\TunnelScout.exe')) then begin
    Exec(ExpandConstant('{app}\TunnelScout.exe'), '--quit-running', '', SW_HIDE, ewWaitUntilTerminated, ErrCode);
    Sleep(200);
  end;
  Exec('taskkill.exe', '/F /IM TunnelScout.exe', '', SW_HIDE, ewWaitUntilTerminated, ErrCode);
  Sleep(250);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usUninstall then
    RegDeleteValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run', 'TunnelScout');

  if (CurUninstallStep = usPostUninstall) and (not UninstallSilent()) then begin
    DataDir := ExpandConstant('{localappdata}\TunnelScout');
    if DirExists(DataDir) then begin
      if MsgBox('Also delete your saved TunnelScout route history, profiles, and settings?' + #13#10 + #13#10 + DataDir, mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(DataDir, True, True, True);
    end;
  end;
end;
