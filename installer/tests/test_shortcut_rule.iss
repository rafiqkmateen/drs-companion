; Test for the uninstall rule that removes the desktop "DRS Companion.lnk".
;
; This is NOT the setup file. It installs nothing, makes no uninstaller and
; never looks at the real desktop: every shortcut it makes lives under the
; folder given by /WORK=. It stops in InitializeSetup and writes results.txt
; into that folder.
;
; Run (after compiling into installer\out\tests):
;   test_shortcut_rule.exe /VERYSILENT /SUPPRESSMSGBOXES /WORK="<empty temp folder>"

[Setup]
AppName=DRS Companion shortcut rule test
AppVersion=1
CreateAppDir=no
Uninstallable=no
PrivilegesRequired=lowest
DisableReadyPage=yes
OutputDir=..\out\tests
OutputBaseFilename=test_shortcut_rule

#include "..\shortcut_rule.iss"

[Code]
var
  Results: TStringList;
  Failures: Integer;

procedure Check(const Name: String; const Ok: Boolean; const Detail: String);
begin
  if Ok then
    Results.Add('PASS ' + Name)
  else begin
    Results.Add('FAIL ' + Name + ' (' + Detail + ')');
    Failures := Failures + 1;
  end;
end;

procedure MakeFile(const Path: String);
begin
  ForceDirectories(ExtractFileDir(Path));
  SaveStringToFile(Path, '@echo off' + #13#10, False);
end;

procedure MakeLink(const LnkPath, Target: String);
var
  Shell, Link: Variant;
begin
  ForceDirectories(ExtractFileDir(LnkPath));
  Shell := CreateOleObject('WScript.Shell');
  Link := Shell.CreateShortcut(LnkPath);
  Link.TargetPath := Target;
  Link.Save;
end;

procedure RunCase(const Name, Desk, LnkTarget, AppDir, Want: String;
  const WantThere: Boolean);
var
  Lnk, Got: String;
begin
  Lnk := AddBackslash(Desk) + 'DRS Companion.lnk';
  DeleteFile(Lnk);
  if LnkTarget <> '' then
    MakeLink(Lnk, LnkTarget);
  Got := DrsRemoveOwnShortcut(Lnk, AppDir);
  Check(Name, (Got = Want) and (FileExists(Lnk) = WantThere),
    'got ' + Got + ', file there: ' + IntToStr(Ord(FileExists(Lnk))));
end;

function InitializeSetup(): Boolean;
var
  Work, App, Other, Desk, Lnk, Got, Target: String;
  Shell, Link: Variant;
begin
  Result := False;
  Results := TStringList.Create;
  try
    Work := ExpandConstant('{param:WORK|}');
    if Work = '' then begin
      Log('No /WORK= folder given; nothing tested.');
      Exit;
    end;
    Work := RemoveBackslashUnlessRoot(Work);
    App := Work + '\Programs\DRS Companion';
    Other := Work + '\Programs\DRS Companion Old';
    Desk := Work + '\desk';
    ForceDirectories(Desk);
    MakeFile(App + '\Launch_DRS_Companion.bat');
    MakeFile(Other + '\Launch_DRS_Companion.bat');
    MakeFile(Work + '\elsewhere\Launch_DRS_Companion.bat');

    { The pure path test }
    Check('inside', DrsPathInside(App + '\Launch_DRS_Companion.bat', App), '');
    Check('inside, folder given with backslash',
      DrsPathInside(App + '\Launch_DRS_Companion.bat', App + '\'), '');
    Check('case differs', DrsPathInside(Uppercase(App) + '\x.bat', App), '');
    Check('folder itself is not inside', not DrsPathInside(App, App), '');
    Check('sibling with same start', not DrsPathInside(Other + '\x.bat', App), '');
    Check('climbs out with ..',
      not DrsPathInside(App + '\..\DRS Companion Old\x.bat', App), '');
    Check('empty target', not DrsPathInside('', App), '');
    Check('empty folder', not DrsPathInside(App + '\x.bat', ''), '');

    { The install-folder guard (paths only, nothing is made) }
    Check('guard: the kept folder itself',
      DrsFolderForbidden(Work + '\DRS_Companion', Work + '\DRS_Companion'), '');
    Check('guard: inside the kept folder',
      DrsFolderForbidden(Work + '\DRS_Companion\x', Work + '\DRS_Companion'), '');
    Check('guard: its parent, where drs_companion would be it',
      DrsFolderForbidden(Work, Work + '\DRS_Companion'), '');
    Check('guard: its parent, other case',
      DrsFolderForbidden(Uppercase(Work) + '\', Work + '\DRS_Companion'), '');
    Check('guard: normal folder allowed',
      not DrsFolderForbidden(App, Work + '\DRS_Companion'), '');
    Check('guard: empty folder refused',
      DrsFolderForbidden('', Work + '\DRS_Companion'), '');

    { Real shortcut files, all under Work }
    RunCase('points into install: removed', Desk,
      App + '\Launch_DRS_Companion.bat', App, 'removed', False);
    RunCase('points into install, other case: removed', Desk,
      Uppercase(App) + '\Launch_DRS_Companion.bat', App, 'removed', False);
    RunCase('points to sibling folder: kept', Desk,
      Other + '\Launch_DRS_Companion.bat', App, 'kept', True);
    RunCase('points elsewhere: kept', Desk,
      Work + '\elsewhere\Launch_DRS_Companion.bat', App, 'kept', True);
    RunCase('no shortcut: nothing', Desk, '', App, 'none', False);

    { A file that is not a shortcut at all }
    Lnk := Desk + '\DRS Companion.lnk';
    DeleteFile(Lnk);
    SaveStringToFile(Lnk, 'this is not a shortcut', False);
    Got := DrsRemoveOwnShortcut(Lnk, App);
    Check('unreadable shortcut: kept', (Got = 'kept') and FileExists(Lnk),
      'got ' + Got);
    DeleteFile(Lnk);

    { Install folder unknown }
    MakeLink(Lnk, App + '\Launch_DRS_Companion.bat');
    Got := DrsRemoveOwnShortcut(Lnk, '');
    Check('install folder unknown: kept', (Got = 'kept') and FileExists(Lnk),
      'got ' + Got);
    DeleteFile(Lnk);

    { Setup's desktop icon: made with the setup file's icon, never over one }
    Got := DrsAddShortcut(Lnk, App);
    Check('add: made', (Got = 'created') and FileExists(Lnk), 'got ' + Got);
    Shell := CreateOleObject('WScript.Shell');
    Link := Shell.CreateShortcut(Lnk);
    Got := Link.TargetPath;
    Check('add: starts Companion',
      CompareText(Got, App + '\Launch_DRS_Companion.bat') = 0, Got);
    Got := Link.IconLocation;
    Check('add: setup file icon',
      CompareText(Got, App + '\drs_companion.ico,0') = 0, Got);
    Got := Link.WorkingDirectory;
    Check('add: starts in the folder', CompareText(Got, App) = 0, Got);
    Got := Link.Description;
    Check('add: described as Companion knows it',
      Got = 'DRS Companion - control app for DaVinci Resolve Studio', Got);
    DeleteFile(Lnk);
    MakeLink(Lnk, Work + '\elsewhere\Launch_DRS_Companion.bat');
    Got := DrsAddShortcut(Lnk, App);
    Check('add: one already there is kept', (Got = 'kept') and
      DrsShortcutTarget(Lnk, Target) and
      (CompareText(Target, Work + '\elsewhere\Launch_DRS_Companion.bat') = 0),
      'got ' + Got);
    DeleteFile(Lnk);

    if Failures = 0 then
      Results.Add('ALL PASS (' + IntToStr(Results.Count) + ' checks)')
    else
      Results.Add('FAILURES: ' + IntToStr(Failures));
    Results.SaveToFile(Work + '\results.txt');
  finally
    Results.Free;
  end;
end;
