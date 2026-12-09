; DRS Companion setup file (Inno Setup 6.7.3).
;
; Installs Companion for one person, with no admin rights, into a writable
; folder. Settings (config.json, own_projects.json, motion_memory.json) and
; the log are written by Companion beside the program. Uninstall keeps them
; unless the person ticks "Also remove your settings, logs and browser data?"
; (never when silent).
;
; Setup and uninstall ask the person to close a running Companion
; (AppMutex: Companion holds a mutex of the same name while it runs).
; ffmpeg is fetched only when the install folder has none; if it cannot be
; fetched, setup still finishes and says so. A test build can point it at
; another address: ISCC /DFfUrl=<address> DRS_Companion.iss
;
; Switches besides Inno's own:
;   /BROWSER=edge|chrome   the browser Companion opens its screens in
;                          (default: the one already chosen, else edge)
;   /INSTALLPYTHON         silent mode only: allows installing Python when no
;                          Python 3.10+ with Tcl/Tk is found. Without it a
;                          silent setup stops with a log line instead.

#define AppName "DRS Companion"
#define AppVersion "0.4.19"

#define PyFile "python-3.14.10-amd64.exe"
#define PyUrl "https://www.python.org/ftp/python/3.14.10/python-3.14.10-amd64.exe"
#define PySha "92480239264744fe0386a1bd8275786fefa126e3129e56a68e22b52c73329965"
#define PySize "33498520"

#define FfFile "ffmpeg-9.0.2-full_build.7z"
#ifndef FfUrl
  #define FfUrl "https://github.com/GyanD/codexffmpeg/releases/download/9.0.2/ffmpeg-9.0.2-full_build.7z"
#endif
#define FfSha "f0e46253c70dfe902bac915dfb4224f0cf1b7c6eeab9da2ccc9a5581f9a71b13"
#define FfSize "168971636"
#define FfInner "ffmpeg-9.0.2-full_build\bin\ffmpeg.exe"

[Setup]
AppId={{B0C9BE18-2A02-4F57-9D67-F9EBA6131D2E}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppMutex=DRSCompanionRunning_B0C9BE18
DefaultDirName={localappdata}\Programs\DRS Companion
DefaultGroupName=DRS Companion
PrivilegesRequired=lowest
AllowNoIcons=yes
DisableProgramGroupPage=no
DisableWelcomePage=no
ArchitecturesAllowed=x64compatible
ArchiveExtraction=enhanced/nopassword
SetupIconFile=..\drs_companion.ico
UninstallDisplayIcon={app}\drs_companion.ico
UninstallDisplayName={#AppName}
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
SetupLogging=yes
OutputDir=out
OutputBaseFilename=DRS_Companion_Setup_{#AppVersion}

[Messages]
WelcomeLabel2=This will install [name/ver] on your computer.%n%nCompanion needs DRS Studio 21.2 or newer, which you install yourself; no setup file can provide it.%n%nSetup fetches ffmpeg and Python from their publishers, each only if it is not already here.

[Tasks]
Name: "desktopicon"; Description: "Create a desktop icon"

[Files]
Source: "..\drs_companion\*"; DestDir: "{app}\drs_companion"; Excludes: "__pycache__,*.pyc,*.pyo"; Flags: recursesubdirs ignoreversion
Source: "..\Launch_DRS_Companion.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\drs_companion.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\docs\install-guide.md"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist
Source: "..\docs\how-to-use.md"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist
Source: "..\docs\pictures\*.png"; DestDir: "{app}\pictures"; Flags: ignoreversion skipifsourcedoesntexist

[Icons]
Name: "{group}\DRS Companion"; Filename: "{app}\Launch_DRS_Companion.bat"; WorkingDir: "{app}"; IconFilename: "{app}\drs_companion.ico"; Comment: "Start DRS Companion"

[UninstallDelete]
; Made by Python or by setup's own code, not by the [Files] list above.
Type: filesandordirs; Name: "{app}\drs_companion"
Type: files; Name: "{app}\bin\ffmpeg.exe"
Type: files; Name: "{app}\add_shortcut.txt"
Type: files; Name: "{app}\no_shortcut.txt"
Type: dirifempty; Name: "{app}\bin"

#include "shortcut_rule.iss"
#include "removal_rule.iss"
#include "browser_page.iss"
#include "download_rule.iss"

[Code]
const
  ShortcutName = 'DRS Companion.lnk';
  EdgePage = 'https://www.microsoft.com/edge/download';
  ChromePage = 'https://www.google.com/chrome/';
  FfMissingText = 'ffmpeg could not be downloaded, so Plan cuts spaces cuts evenly. ' +
    'Run this setup again later to add it.';

var
  BrowserPage: TWizardPage;
  DownloadPage: TDownloadWizardPage;
  PyExe: String;          { full path of the Python Companion will use }
  PyState: String;        { 'ok', 'absent' or 'unsure' }
  DownloadsDone: Boolean; { the download step has run (Python good) }
  PyFetched: Boolean;     { the Python installer is downloaded and verified }
  FfFetched: Boolean;     { the ffmpeg archive is downloaded and verified }
  FfMissing: Boolean;     { ffmpeg was needed and could not be downloaded }
  BrowserPreset: Boolean;
  RemoveSettings: Boolean;  { uninstall: the person ticked the removal box }

{ ---------- small helpers ---------- }

function HasSwitch(const Name: String): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), '/' + Name) = 0 then
      Result := True;
end;

function TmpFile(const Name: String): String;
begin
  Result := ExpandConstant('{tmp}\') + Name;
end;

{ ---------- browser ---------- }

function ValidBrowser(const S: String): Boolean;
begin
  Result := (S = 'edge') or (S = 'chrome');
end;

function ReadBrowserFile(const Folder: String): String;
var
  S: AnsiString;
begin
  Result := '';
  if LoadStringFromFile(AddBackslash(Folder) + 'browser.txt', S) then begin
    Result := Lowercase(Trim(String(S)));
    if not ValidBrowser(Result) then
      Result := '';
  end;
end;

function BrowserSwitch: String;
begin
  Result := Lowercase(Trim(ExpandConstant('{param:BROWSER|}')));
  if not ValidBrowser(Result) then
    Result := '';
end;

{ The choice to write: the page in normal mode; in silent mode the switch,
  else the choice already saved (an upgrade keeps it), else edge. }
function ChosenBrowser: String;
begin
  if not WizardSilent then begin
    if DrsChromeRadio.Checked then
      Result := 'chrome'
    else
      Result := 'edge';
    Exit;
  end;
  Result := BrowserSwitch;
  if Result = '' then
    Result := ReadBrowserFile(ExpandConstant('{app}'));
  if Result = '' then
    Result := 'edge';
end;

function AppPathExists(const Exe: String): Boolean;
var
  P: String;
begin
  Result := False;
  if RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\App Paths\' + Exe, '', P) then
    Result := FileExists(RemoveQuotes(P));
  if (not Result) and RegQueryStringValue(HKLM, 'Software\Microsoft\Windows\CurrentVersion\App Paths\' + Exe, '', P) then
    Result := FileExists(RemoveQuotes(P));
end;

function BrowserInstalled(const Browser: String): Boolean;
begin
  if Browser = 'chrome' then
    Result := FileExists(ExpandConstant('{commonpf64}\Google\Chrome\Application\chrome.exe')) or
      FileExists(ExpandConstant('{commonpf32}\Google\Chrome\Application\chrome.exe')) or
      FileExists(ExpandConstant('{localappdata}\Google\Chrome\Application\chrome.exe')) or
      AppPathExists('chrome.exe')
  else
    Result := FileExists(ExpandConstant('{commonpf32}\Microsoft\Edge\Application\msedge.exe')) or
      FileExists(ExpandConstant('{commonpf64}\Microsoft\Edge\Application\msedge.exe')) or
      FileExists(ExpandConstant('{localappdata}\Microsoft\Edge\Application\msedge.exe')) or
      AppPathExists('msedge.exe');
end;

function BrowserTitle(const Browser: String): String;
begin
  if Browser = 'chrome' then
    Result := 'Google Chrome'
  else
    Result := 'Microsoft Edge';
end;

{ ---------- Python ---------- }

{ Runs Exe (with Pre, e.g. '-3' for py) and asks for 3.10+ and tkinter.
  Returns 0 ready, 1 version fine but no Tcl/Tk, 3 too old, -1 ran but
  gave no Python (for example py with no Python behind it, or the Microsoft
  Store placeholder), -2 could not be started at all.
  Full path in Found when it answered. }
function ProbePython(const Exe, Pre: String; var Found: String): Integer;
var
  RC: Integer;
  Output: TExecOutput;
  Ran: Boolean;
begin
  Result := -2;
  Found := '';
  try
    Ran := ExecAndCaptureOutput(Exe, Pre + ' -c "import sys; print(sys.executable); ' +
      'sys.exit(3) if sys.version_info < (3, 10) else None; import tkinter"',
      '', SW_SHOWNORMAL, ewWaitUntilTerminated, RC, Output);
  except
    Log('Python probe failed to start ' + Exe + ': ' + GetExceptionMessage);
    Ran := False;
  end;
  if not Ran then
    Exit;
  if GetArrayLength(Output.StdOut) > 0 then
    Found := Trim(Output.StdOut[0]);
  if (RC = 0) and FileExists(Found) then
    Result := 0
  else if RC = 3 then
    Result := 3
  else if (RC = 1) and FileExists(Found) then
    Result := 1
  else
    Result := -1;
  Log(Format('Python probe %s %s: result %d (exit %d), %s', [Exe, Pre, Result, RC, Found]));
end;

{ Mirrors Launch_DRS_Companion.bat: py -3 first, then python on PATH. }
procedure DetectPython;
var
  Exe, Found: String;
  R: Integer;
  Unsure: Boolean;
begin
  PyExe := '';
  Unsure := False;
  Exe := FileSearch('py.exe', GetEnv('PATH'));
  if Exe <> '' then begin
    R := ProbePython(Exe, '-3', Found);
    if R = 0 then begin
      PyExe := Found;
      PyState := 'ok';
      Exit;
    end;
    if R = 1 then begin
      { the launcher would use this Python, which has no Tcl/Tk }
      PyState := 'absent';
      Exit;
    end;
    if R = -2 then
      Unsure := True;
  end;
  Exe := FileSearch('python.exe', GetEnv('PATH'));
  if Exe <> '' then begin
    R := ProbePython(Exe, '', Found);
    if R = 0 then begin
      PyExe := Found;
      PyState := 'ok';
      Exit;
    end;
    if R = -2 then
      Unsure := True;
  end;
  if Unsure then
    PyState := 'unsure'
  else
    PyState := 'absent';
end;

function PythonTargetDir: String;
begin
  Result := ExpandConstant('{localappdata}\Programs\Python\Python314');
end;

function MayInstallPython: Boolean;
begin
  if PyState = 'ok' then
    Result := False
  else if WizardSilent then
    Result := (PyState = 'absent') and HasSwitch('INSTALLPYTHON')
  else
    Result := True;
end;

{ ---------- downloads ---------- }

{ ffmpeg is fetched only when the chosen folder has none (an upgrade keeps
  the one already there). }
function FfmpegNeeded: Boolean;
begin
  Result := DrsFfmpegNeeded(WizardDirValue);
end;

{ Silent mode (and any fallback): plain downloads, one at a time, with
  SHA-256 and size checks. Only a failed Python stops setup. }
function DownloadAll: String;
begin
  Result := DrsSilentFetch(MayInstallPython, FfmpegNeeded,
    '{#PyUrl}', '{#PyFile}', '{#PySha}', {#PySize},
    '{#FfUrl}', '{#FfFile}', '{#FfSha}', {#FfSize},
    PyFetched, FfFetched, FfMissing);
  if Result = '' then
    DownloadsDone := True;
end;

{ The wizard's download page, for one file. True when it was downloaded and
  passed its checks; Aborted when the person pressed Cancel. }
function PageFetch(const Url, Name, Sha: String; const Size: Int64;
  var Why: String; var Aborted: Boolean): Boolean;
begin
  Result := False;
  Why := '';
  Aborted := False;
  DownloadPage.Clear;
  DownloadPage.Add(Url, Name, Sha);
  DownloadPage.Show;
  try
    try
      DownloadPage.Download;
      Result := DrsCheckFetched(Name, Size, Why);
    except
      Aborted := DownloadPage.AbortedByUser;
      Why := GetExceptionMessage;
      DeleteFile(TmpFile(Name));
      Log('Download of ' + Name + ' failed: ' + Why);
    end;
  finally
    DownloadPage.Hide;
  end;
end;

{ Normal mode: Python, then ffmpeg, each on its own. A failed or stopped
  Python, or a stopped ffmpeg, keeps the person on the Ready page (a good
  download is kept for the next try); a failed ffmpeg is noted and setup
  goes on. }
function WizardDownloads: Boolean;
var
  Why: String;
  Aborted: Boolean;
begin
  Result := False;
  if MayInstallPython and not PyFetched then begin
    PyFetched := PageFetch('{#PyUrl}', '{#PyFile}', '{#PySha}', {#PySize}, Why, Aborted);
    if not PyFetched then begin
      if Aborted then
        Log('Download stopped by the user.')
      else
        SuppressibleMsgBox('The Python download failed: ' + AddPeriod(Why) +
          ' Setup cannot go on without Python.', mbCriticalError, MB_OK, IDOK);
      Exit;
    end;
  end;
  FfMissing := False;
  if FfmpegNeeded and not FfFetched then begin
    FfFetched := PageFetch('{#FfUrl}', '{#FfFile}', '{#FfSha}', {#FfSize}, Why, Aborted);
    if not FfFetched then begin
      if Aborted then begin
        Log('Download stopped by the user.');
        Exit;
      end;
      FfMissing := True;
      Log('ffmpeg could not be downloaded (' + Why + '); setup goes on without it.');
    end;
  end;
  DownloadsDone := True;
  Result := True;
end;

{ ---------- wizard ---------- }

function InitializeSetup: Boolean;
begin
  Result := True;
  Log('Companion needs DRS Studio 21.2 or newer, which the person installs.');
  DetectPython;
  Log('Python: ' + PyState + ' ' + PyExe);
  if WizardSilent and (PyState <> 'ok') and not MayInstallPython then begin
    Log('STOPPED: Python 3.10 or newer with Tcl/Tk was not found (' + PyState +
      '). A silent setup installs Python only when Python is truly absent ' +
      'and /INSTALLPYTHON is given.');
    Result := False;
  end;
end;

procedure InitializeWizard;
begin
  BrowserPage := DrsCreateBrowserPage(wpSelectDir);

  DownloadPage := CreateDownloadPage(SetupMessage(msgWizardPreparing),
    SetupMessage(msgPreparingDesc), nil);
  DownloadPage.ShowBaseNameInsteadOfUrl := True;
end;

procedure CurPageChanged(CurPageID: Integer);
var
  B: String;
begin
  if (CurPageID = BrowserPage.ID) and not BrowserPreset then begin
    BrowserPreset := True;  { once, so Back does not undo the person's pick }
    B := BrowserSwitch;
    if B = '' then
      B := ReadBrowserFile(WizardDirValue);
    if B = 'chrome' then
      DrsChromeRadio.Checked := True
    else if B = 'edge' then
      DrsEdgeRadio.Checked := True;
  end;
end;

function ForbiddenFolder(const Dir: String): Boolean;
begin
  Result := DrsFolderForbidden(Dir, ExpandConstant('{localappdata}\DRS_Companion'));
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  B: String;
  Err: Integer;
begin
  Result := True;
  if WizardSilent then
    Exit;  { silent checks happen in PrepareToInstall; nothing opens }

  if CurPageID = wpSelectDir then begin
    if ForbiddenFolder(WizardDirValue) then begin
      SuppressibleMsgBox('Please pick another folder. ' + WizardDirValue +
        ' is kept for other use.', mbError, MB_OK, IDOK);
      Result := False;
    end;
  end else if CurPageID = BrowserPage.ID then begin
    B := ChosenBrowser;
    if not BrowserInstalled(B) then
      if SuppressibleMsgBox(BrowserTitle(B) + ' was not found on this computer. ' +
        'Companion opens its screens in it, so please install it before you ' +
        'start Companion.' + #13#10#13#10 + 'Open its official download page now?',
        mbConfirmation, MB_YESNO, IDNO) = IDYES then
        if B = 'chrome' then
          ShellExecAsOriginalUser('open', ChromePage, '', '', SW_SHOWNORMAL, ewNoWait, Err)
        else
          ShellExecAsOriginalUser('open', EdgePage, '', '', SW_SHOWNORMAL, ewNoWait, Err);
  end else if CurPageID = wpReady then
    Result := WizardDownloads;
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo,
  MemoTypeInfo, MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
begin
  Result := MemoDirInfo + NewLine + NewLine;
  if MemoGroupInfo <> '' then
    Result := Result + MemoGroupInfo + NewLine + NewLine;
  if MemoTasksInfo <> '' then
    Result := Result + MemoTasksInfo + NewLine + NewLine;
  Result := Result + 'Browser:' + NewLine + Space + BrowserTitle(ChosenBrowser) + NewLine + NewLine;
  Result := Result + 'Downloads:' + NewLine;
  if FfmpegNeeded then
    Result := Result + Space + 'ffmpeg 9.0.2 (about 169 MB), checked before use; ' +
      'setup still finishes if it cannot be downloaded' + NewLine
  else
    Result := Result + Space + 'ffmpeg: already here, kept' + NewLine;
  if MayInstallPython then
    Result := Result + Space + 'Python 3.14.10 from python.org (about 32 MB), installed for you only' + NewLine
  else
    Result := Result + Space + 'Python: already here (' + PyExe + ')' + NewLine;
  Result := Result + NewLine + 'Companion needs DRS Studio 21.2 or newer.';
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if ForbiddenFolder(ExpandConstant('{app}')) then begin
    Result := 'Setup will not install into ' + ExpandConstant('{app}') + '. Please pick another folder.';
    Log('STOPPED: ' + Result);
    Exit;
  end;
  if (PyState <> 'ok') and not MayInstallPython then begin
    Result := 'Python 3.10 or newer with Tcl/Tk was not found, and setup may not install it here.';
    Log('STOPPED: ' + Result);
    Exit;
  end;
  if not DownloadsDone then
    Result := DownloadAll;
end;

{ ---------- after the files are copied ---------- }

procedure InstallPython;
var
  RC: Integer;
  Args, Found: String;
begin
  WizardForm.StatusLabel.Caption := 'Installing Python 3.14.10 for you...';
  if WizardSilent then
    Args := '/quiet'
  else
    Args := '/passive';
  Args := Args + ' InstallAllUsers=0 PrependPath=1 Include_tcltk=1 Include_launcher=1 ' +
    'InstallLauncherAllUsers=0 TargetDir="' + PythonTargetDir + '"';
  Log('Running the Python installer: ' + Args);
  if not Exec(TmpFile('{#PyFile}'), Args, '', SW_SHOWNORMAL, ewWaitUntilTerminated, RC) then
    RC := -1;
  Log('Python installer exit code: ' + IntToStr(RC));
  if (RC = 0) or (RC = 3010) then begin
    if ProbePython(AddBackslash(PythonTargetDir) + 'python.exe', '', Found) = 0 then
      PyExe := Found;
  end;
  if PyExe = '' then begin
    Log('Python could not be installed (exit code ' + IntToStr(RC) + ').');
    SuppressibleMsgBox('Python could not be installed. Install Python 3.10 or newer ' +
      'from python.org with "tcl/tk" and "Add python.exe to PATH" selected, then ' +
      'start Companion.', mbError, MB_OK, IDOK);
  end;
end;

{ Finds ...\bin\ffmpeg.exe below Dir, in case the archive's top folder name
  is not the expected one. }
function FindFfmpeg(const Dir: String): String;
var
  F: TFindRec;
begin
  Result := '';
  if FileExists(AddBackslash(Dir) + 'bin\ffmpeg.exe') then begin
    Result := AddBackslash(Dir) + 'bin\ffmpeg.exe';
    Exit;
  end;
  if FindFirst(AddBackslash(Dir) + '*', F) then
    try
      repeat
        if (F.Attributes and FILE_ATTRIBUTE_DIRECTORY <> 0) and
           (F.Name <> '.') and (F.Name <> '..') and (Result = '') then
          Result := FindFfmpeg(AddBackslash(Dir) + F.Name);
      until (Result <> '') or not FindNext(F);
    finally
      FindClose(F);
    end;
end;

procedure InstallFfmpeg;
var
  Work, Src, Dst: String;
  Ok: Boolean;
begin
  WizardForm.StatusLabel.Caption := 'Unpacking ffmpeg...';
  Work := TmpFile('ffmpeg');
  Src := AddBackslash(Work) + '{#FfInner}';
  Dst := ExpandConstant('{app}\bin\ffmpeg.exe');
  Ok := False;
  try
    ExtractArchive(TmpFile('{#FfFile}'), Work, '', True, nil);
    if not FileExists(Src) then
      Src := FindFfmpeg(Work);
    ForceDirectories(ExtractFileDir(Dst));
    Ok := FileExists(Src) and CopyFile(Src, Dst, False);
  except
    Log('ffmpeg unpack failed: ' + GetExceptionMessage);
  end;
  DelTree(Work, True, True, True);
  if Ok then
    Log('ffmpeg.exe placed in ' + Dst)
  else begin
    Log('ffmpeg.exe could not be placed in ' + Dst);
    SuppressibleMsgBox('ffmpeg could not be set up. Run this setup again to retry.',
      mbError, MB_OK, IDOK);
  end;
end;

procedure WriteBrowser;
var
  B: String;
begin
  B := ChosenBrowser;
  if SaveStringToFile(ExpandConstant('{app}\browser.txt'), B, False) then
    Log('browser.txt: ' + B)
  else
    Log('browser.txt could not be written.');
  { The next start adds the desktop shortcut again (uninstall removed it). }
  if not SaveStringToFile(ExpandConstant('{app}\add_shortcut.txt'), 'yes', False) then
    Log('add_shortcut.txt could not be written.');
  if not BrowserInstalled(B) then
    Log(BrowserTitle(B) + ' was not found; the person needs to install it.');
end;

{ The "Create a desktop icon" box. Unticked, a mark file tells Companion not
  to add the icon itself. }
procedure DesktopIcon;
var
  Mark: String;
begin
  Mark := ExpandConstant('{app}\no_shortcut.txt');
  if WizardIsTaskSelected('desktopicon') then begin
    DeleteFile(Mark);
    Log('Desktop shortcut: ' + DrsAddShortcut(
      ExpandConstant('{userdesktop}\') + ShortcutName, ExpandConstant('{app}')));
  end else if not SaveStringToFile(Mark, 'yes', False) then
    Log('no_shortcut.txt could not be written.');
end;

procedure RunCheck;
var
  RC, I: Integer;
  Output: TExecOutput;
  Ran: Boolean;
begin
  if PyExe = '' then
    Exit;
  try
    Ran := ExecAndCaptureOutput(PyExe, '-m drs_companion --check', ExpandConstant('{app}'),
      SW_SHOWNORMAL, ewWaitUntilTerminated, RC, Output);
  except
    Ran := False;
    Log('--check could not start: ' + GetExceptionMessage);
  end;
  if not Ran then
    Exit;
  for I := 0 to GetArrayLength(Output.StdOut) - 1 do
    Log('--check: ' + Output.StdOut[I]);
  for I := 0 to GetArrayLength(Output.StdErr) - 1 do
    Log('--check error: ' + Output.StdErr[I]);
  Log('--check exit code: ' + IntToStr(RC));
  if RC <> 0 then
    SuppressibleMsgBox('Companion''s start-up check found a problem. The setup log ' +
      'has the details.', mbError, MB_OK, IDOK);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then begin
    if MayInstallPython then
      InstallPython;
    if FfFetched then
      InstallFfmpeg
    else if not FfmpegNeeded then
      Log('ffmpeg already here, kept: ' + ExpandConstant('{app}\bin\ffmpeg.exe'));
    { The page still shows the last step's text; say what is happening now. }
    WizardForm.StatusLabel.Caption := 'Finishing setup...';
    WizardForm.FilenameLabel.Caption := '';
    WriteBrowser;
    DesktopIcon;
    RunCheck;
    WizardForm.StatusLabel.Caption := 'Setup is finished.';
    if FfMissing then begin
      WizardForm.StatusLabel.Caption := 'Setup is finished, without ffmpeg.';
      Log('Setup finished without ffmpeg: ' + FfMissingText);
    end;
    if FfMissing and not WizardSilent then
      SuppressibleMsgBox(FfMissingText, mbInformation, MB_OK, IDOK);
  end;
end;

{ ---------- uninstall ---------- }

{ The removal box, unticked. Never asked when silent or with
  /SUPPRESSMSGBOXES. Closing the box, or anything that goes wrong, keeps. }
function AskRemoveSettings: Boolean;
begin
  Result := False;
  if UninstallSilent or HasSwitch('SUPPRESSMSGBOXES') then
    Exit;
  try
    Result := DrsAskRemovalBox;
  except
    Log('Removal box failed, settings kept: ' + GetExceptionMessage);
    Result := False;
  end;
end;

procedure RemoveSettingsNow;
var
  Why, App, Prof: String;
  Removed, Failed, Links: Integer;
begin
  try
    App := ExpandConstant('{app}');
    Prof := ExpandConstant('{localappdata}\') + 'DRS Companion profiles';
    Why := DrsRemoveSettings(App, Prof, ExpandConstant('{localappdata}\DRS_Companion'),
      Removed, Failed, Links);
    if Why <> '' then
      MsgBox('Your settings were kept, because the folders could not be checked safely.',
        mbInformation, MB_OK)
    else if (Failed > 0) or (Links > 0) then
      MsgBox('Some of Companion''s files could not be removed, perhaps because ' +
        'Companion or its browser window is still open. Close them, then delete ' +
        'what is left in:' + #13#10 + App + #13#10 + Prof, mbInformation, MB_OK);
    Log('Settings removal: ' + IntToStr(Removed) + ' removed, ' + IntToStr(Failed) +
      ' could not be, ' + IntToStr(Links) + ' links left alone.');
  except
    Log('Settings removal stopped: ' + GetExceptionMessage);
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Lnk: String;
begin
  if CurUninstallStep = usUninstall then begin
    RemoveSettings := AskRemoveSettings;
    Log('Remove settings, logs and browser data: ' + IntToStr(Ord(RemoveSettings)));
    try
      Lnk := ExpandConstant('{userdesktop}\') + ShortcutName;
      DrsRemoveOwnShortcut(Lnk, ExpandConstant('{app}'));
    except
      Log('Desktop shortcut left alone: ' + GetExceptionMessage);
    end;
  end else if (CurUninstallStep = usPostUninstall) and RemoveSettings then
    RemoveSettingsNow
  else if (CurUninstallStep = usDone) and RemoveSettings then
    { Inno may remove its own uninstaller files only after the step above. }
    try
      if DirExists(ExpandConstant('{app}')) and not DrsIsLink(ExpandConstant('{app}')) and
         RemoveDir(ExpandConstant('{app}')) then
        Log('Removed the empty install folder.');
    except
      Log('Install folder left: ' + GetExceptionMessage);
    end;
end;
