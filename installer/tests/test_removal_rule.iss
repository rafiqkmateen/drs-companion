; Test for the uninstall rule that removes settings, logs and browser data
; (removal_rule.iss).
;
; This is NOT the setup file. It installs nothing, makes no uninstaller and
; never looks at the real folders: every file, folder and junction it makes
; lives under the folder given by /WORK=. It stops in InitializeSetup and
; writes results.txt into that folder.
; RedirectionGuard is off here so that the junction checks prove the rule's
; own link check, not Windows' protection.
;
; Run (after compiling into installer\out\tests):
;   test_removal_rule.exe /VERYSILENT /SUPPRESSMSGBOXES /WORK="<empty temp folder>"

[Setup]
AppName=DRS Companion removal rule test
AppVersion=1
CreateAppDir=no
Uninstallable=no
PrivilegesRequired=lowest
DisableReadyPage=yes
RedirectionGuard=no
OutputDir=..\out\tests
OutputBaseFilename=test_removal_rule

#include "..\shortcut_rule.iss"
#include "..\removal_rule.iss"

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
  SaveStringToFile(Path, 'x', False);
end;

function MakeJunction(const Link, Target: String): Boolean;
var
  RC: Integer;
begin
  ForceDirectories(ExtractFileDir(Link));
  Result := Exec(ExpandConstant('{cmd}'), '/c mklink /J "' + Link + '" "' + Target + '"',
    '', SW_HIDE, ewWaitUntilTerminated, RC) and (RC = 0) and DrsIsLink(Link);
end;

const
  Named = 'config.json|config.json.tmp|config.unreadable.json|config.unreadable (2).json|' +
    'config.unreadable (12).json|own_projects.json|own_projects.json.tmp|browser.txt|' +
    'add_shortcut.txt|no_shortcut.txt|DRS_Companion.log|DRS_Companion.previous.log|' +
    'DRS_Companion.activity.log|DRS_Companion.activity.previous.log|' +
    'motion_memory.json|motion_memory.json.tmp|DRS_Companion.render.json';
  Kept = 'config.unreadable (2a).json|config.unreadable ( 2).json|config.unreadable ().json|' +
    'config.json.bak|Launch_DRS_Companion.bat|notes.txt|my_config.json|' +
    'motion_memory.json.bak|my_motion_memory.json|DRS_Companion.render.json.bak';

function Part(const List: String; const Index: Integer): String;
var
  S: String;
  I, P: Integer;
begin
  S := List + '|';
  for I := 0 to Index - 1 do begin
    P := Pos('|', S);
    S := Copy(S, P + 1, Length(S));
  end;
  P := Pos('|', S);
  if P > 0 then
    Result := Copy(S, 1, P - 1)
  else
    Result := '';
end;

procedure MakeAll(const Dir, List: String);
var
  I: Integer;
begin
  I := 0;
  while Part(List, I) <> '' do begin
    MakeFile(AddBackslash(Dir) + Part(List, I));
    I := I + 1;
  end;
end;

function CountThere(const Dir, List: String): Integer;
var
  I: Integer;
begin
  Result := 0;
  I := 0;
  while Part(List, I) <> '' do begin
    if FileExists(AddBackslash(Dir) + Part(List, I)) then
      Result := Result + 1;
    I := I + 1;
  end;
end;

function ListCount(const List: String): Integer;
begin
  Result := 0;
  while Part(List, Result) <> '' do
    Result := Result + 1;
end;

{ A fresh case folder: install folder with named files (and Kept when
  WithKept), a profile folder with two browser profiles, and the old
  underscore folder with a sentinel. }
procedure Fresh(const W: String; const WithKept: Boolean);
begin
  MakeAll(W + '\Programs\DRS Companion', Named);
  if WithKept then
    MakeAll(W + '\Programs\DRS Companion', Kept);
  MakeFile(W + '\Local\DRS Companion profiles\Edge\Default\Preferences');
  MakeFile(W + '\Local\DRS Companion profiles\Chrome\Default\Preferences');
  MakeFile(W + '\Local\DRS_Companion\EdgeProfile\sentinel.txt');
  MakeFile(W + '\Local\DRS_Companion\config.json');
end;

procedure Refused(const Name, W, AppDir, ProfileDir: String);
var
  R: String;
  Removed, Failed, Links: Integer;
begin
  Fresh(W, False);
  R := DrsRemoveSettings(AppDir, ProfileDir, W + '\Local\DRS_Companion', Removed, Failed, Links);
  Check(Name, (R <> '') and (Removed = 0) and
    (CountThere(W + '\Programs\DRS Companion', Named) = ListCount(Named)) and
    FileExists(W + '\Local\DRS Companion profiles\Edge\Default\Preferences') and
    FileExists(W + '\Local\DRS_Companion\EdgeProfile\sentinel.txt') and
    FileExists(W + '\Local\DRS_Companion\config.json'),
    'got "' + R + '", removed ' + IntToStr(Removed));
end;

function InitializeSetup(): Boolean;
var
  Work, W, App, Prof, Old, R: String;
  Removed, Failed, Links: Integer;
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

    { File names }
    Check('name: config.json', DrsSettingsFileName('config.json'), '');
    Check('name: other case', DrsSettingsFileName('Config.JSON'), '');
    Check('name: activity log', DrsSettingsFileName('DRS_Companion.activity.log'), '');
    Check('name: activity previous log',
      DrsSettingsFileName('DRS_Companion.activity.previous.log'), '');
    Check('name: unreadable (2)', DrsSettingsFileName('config.unreadable (2).json'), '');
    Check('name: unreadable (12)', DrsSettingsFileName('config.unreadable (12).json'), '');
    Check('name: not unreadable (2a)', not DrsSettingsFileName('config.unreadable (2a).json'), '');
    Check('name: not unreadable ( 2)', not DrsSettingsFileName('config.unreadable ( 2).json'), '');
    Check('name: not unreadable ()', not DrsSettingsFileName('config.unreadable ().json'), '');
    Check('name: not unreadable (2).json.bak',
      not DrsSettingsFileName('config.unreadable (2).json.bak'), '');
    Check('name: not config.json.bak', not DrsSettingsFileName('config.json.bak'), '');
    Check('name: not my_config.json', not DrsSettingsFileName('my_config.json'), '');
    Check('name: not the launcher', not DrsSettingsFileName('Launch_DRS_Companion.bat'), '');
    Check('name: not ffmpeg', not DrsSettingsFileName('ffmpeg.exe'), '');
    Check('name: motion memory', DrsSettingsFileName('motion_memory.json'), '');
    Check('name: motion memory, other case', DrsSettingsFileName('Motion_Memory.JSON'), '');
    Check('name: motion memory temp', DrsSettingsFileName('motion_memory.json.tmp'), '');
    Check('name: not motion memory .bak', not DrsSettingsFileName('motion_memory.json.bak'), '');
    Check('name: not my_motion_memory.json',
      not DrsSettingsFileName('my_motion_memory.json'), '');

    { Refusals, paths only }
    Old := Work + '\Local\DRS_Companion';
    Prof := Work + '\Local\DRS Companion profiles';
    Check('refuse: empty install folder', DrsRemovalRefusal('', Prof, Old) <> '', '');
    Check('refuse: empty profile folder',
      DrsRemovalRefusal(Work + '\Programs\DRS Companion', '', Old) <> '', '');
    Check('refuse: empty old folder',
      DrsRemovalRefusal(Work + '\Programs\DRS Companion', Prof, '') <> '', '');
    Check('refuse: install folder is a drive', DrsRemovalRefusal('C:\', Prof, Old) <> '', '');
    Check('refuse: install folder is a drive, no backslash',
      DrsRemovalRefusal('C:', Prof, Old) <> '', '');
    Check('refuse: relative install folder',
      DrsRemovalRefusal('Programs\DRS Companion', Prof, Old) <> '', '');
    Check('refuse: profile folder is a drive', DrsRemovalRefusal(
      Work + '\Programs\DRS Companion', 'C:\', Old) <> '', '');
    Check('allowed: normal paths', DrsRemovalRefusal(
      Work + '\Programs\DRS Companion', Prof, Old) = '', DrsRemovalRefusal(
      Work + '\Programs\DRS Companion', Prof, Old));

    { Refusals with real folders: nothing may be touched }
    W := Work + '\r1';
    Refused('refuse: install folder is DRS_Companion', W,
      W + '\Local\DRS_Companion', W + '\Local\DRS Companion profiles');
    W := Work + '\r2';
    Refused('refuse: install folder is DRS_Companion, other case', W,
      W + '\Local\drs_companion', W + '\Local\DRS Companion profiles');
    W := Work + '\r3';
    Refused('refuse: install folder inside DRS_Companion', W,
      W + '\Local\DRS_Companion\EdgeProfile', W + '\Local\DRS Companion profiles');
    W := Work + '\r4';
    Refused('refuse: install folder holds DRS_Companion', W,
      W + '\Local', W + '\Local\DRS Companion profiles');
    W := Work + '\r5';
    Refused('refuse: profile folder is DRS_Companion', W,
      W + '\Programs\DRS Companion', W + '\Local\DRS_Companion');
    W := Work + '\r6';
    MakeFile(W + '\Local\DRS_Companion\DRS Companion profiles\x.txt');
    Refused('refuse: profile folder inside DRS_Companion', W,
      W + '\Programs\DRS Companion', W + '\Local\DRS_Companion\DRS Companion profiles');
    Check('refuse: profile folder inside DRS_Companion, its file kept',
      FileExists(W + '\Local\DRS_Companion\DRS Companion profiles\x.txt'), '');
    W := Work + '\r7';
    Refused('refuse: profile folder wrongly named', W,
      W + '\Programs\DRS Companion', W + '\Local\DRS Companion profile');
    W := Work + '\r8';
    Refused('refuse: profile folder is its parent', W,
      W + '\Programs\DRS Companion', W + '\Local');
    W := Work + '\r10';
    MakeAll(W + '\Local\DRS Companion profiles\Programs\DRS Companion', Named);
    Refused('refuse: install folder inside the profile folder', W,
      W + '\Local\DRS Companion profiles\Programs\DRS Companion',
      W + '\Local\DRS Companion profiles');
    Check('refuse: install folder inside the profile folder, its files kept', CountThere(
      W + '\Local\DRS Companion profiles\Programs\DRS Companion', Named) = ListCount(Named), '');
    W := Work + '\r11';
    Refused('refuse: install folder is the profile folder', W,
      W + '\Local\DRS Companion profiles', W + '\Local\DRS Companion profiles');
    W := Work + '\r9';
    Refused('refuse: install folder empty', W, '', W + '\Local\DRS Companion profiles');

    { Normal removal with other files present: those stay, folder stays }
    W := Work + '\n1';
    App := W + '\Programs\DRS Companion';
    Prof := W + '\Local\DRS Companion profiles';
    Fresh(W, True);
    ForceDirectories(App + '\drs_companion');
    MakeFile(App + '\bin\ffmpeg.exe');
    MakeFile(App + '\browser.txt.d\keep.txt');
    R := DrsRemoveSettings(App, Prof, W + '\Local\DRS_Companion', Removed, Failed, Links);
    Check('normal: ran', R = '', R);
    Check('normal: every named file removed', CountThere(App, Named) = 0,
      IntToStr(CountThere(App, Named)) + ' left');
    Check('normal: other files kept', CountThere(App, Kept) = ListCount(Kept),
      IntToStr(CountThere(App, Kept)) + ' kept');
    Check('normal: other folders kept', FileExists(App + '\bin\ffmpeg.exe') and
      DirExists(App + '\drs_companion') and FileExists(App + '\browser.txt.d\keep.txt'), '');
    Check('normal: profile folder removed', not DirExists(Prof), '');
    Check('normal: install folder kept (not empty)', DirExists(App), '');
    Check('normal: DRS_Companion untouched',
      FileExists(W + '\Local\DRS_Companion\EdgeProfile\sentinel.txt') and
      FileExists(W + '\Local\DRS_Companion\config.json'), '');
    Check('normal: no failures, no links', (Failed = 0) and (Links = 0),
      IntToStr(Failed) + ' failed, ' + IntToStr(Links) + ' links');

    { A folder with a listed name is left }
    W := Work + '\n2';
    App := W + '\Programs\DRS Companion';
    MakeFile(App + '\own_projects.json\inside.txt');
    MakeFile(App + '\config.json');
    R := DrsRemoveSettings(App, W + '\Local\DRS Companion profiles',
      W + '\Local\DRS_Companion', Removed, Failed, Links);
    Check('folder with a listed name: left',
      (R = '') and FileExists(App + '\own_projects.json\inside.txt') and
      not FileExists(App + '\config.json') and DirExists(App), R);

    { Only named files: the install folder goes too }
    W := Work + '\n3';
    App := W + '\Programs\DRS Companion';
    Fresh(W, False);
    R := DrsRemoveSettings(App, W + '\Local\DRS Companion profiles',
      W + '\Local\DRS_Companion', Removed, Failed, Links);
    Check('empty afterwards: install folder removed', (R = '') and not DirExists(App), R);

    { Nothing there: runs, removes nothing }
    W := Work + '\n4';
    R := DrsRemoveSettings(W + '\Programs\DRS Companion', W + '\Local\DRS Companion profiles',
      W + '\Local\DRS_Companion', Removed, Failed, Links);
    Check('nothing there: fine', (R = '') and (Removed = 0) and (Failed = 0), R);

    { A junction inside the profile folder is not followed }
    W := Work + '\j1';
    App := W + '\Programs\DRS Companion';
    Prof := W + '\Local\DRS Companion profiles';
    Fresh(W, False);
    MakeFile(W + '\outside\sentinel.txt');
    if not MakeJunction(Prof + '\Edge\Default\Linked', W + '\outside') then
      Check('junction in profile: made', False, 'mklink failed')
    else begin
      R := DrsRemoveSettings(App, Prof, W + '\Local\DRS_Companion', Removed, Failed, Links);
      Check('junction in profile: target untouched', FileExists(W + '\outside\sentinel.txt'), R);
      Check('junction in profile: counted', Links = 1, IntToStr(Links));
      Check('junction in profile: link left', DrsIsLink(Prof + '\Edge\Default\Linked'), '');
      Check('junction in profile: rest removed',
        not FileExists(Prof + '\Edge\Default\Preferences') and not DirExists(Prof + '\Chrome'), '');
      Check('junction in profile: install folder still removed', not DirExists(App), '');
    end;

    { The profile folder itself is a junction }
    W := Work + '\j2';
    App := W + '\Programs\DRS Companion';
    Prof := W + '\Local\DRS Companion profiles';
    MakeAll(App, Named);
    MakeFile(W + '\elsewhere\Edge\sentinel.txt');
    if not MakeJunction(Prof, W + '\elsewhere') then
      Check('profile folder is a junction: made', False, 'mklink failed')
    else begin
      R := DrsRemoveSettings(App, Prof, W + '\Local\DRS_Companion', Removed, Failed, Links);
      Check('profile folder is a junction: target untouched',
        FileExists(W + '\elsewhere\Edge\sentinel.txt') and DrsIsLink(Prof) and (Links = 1),
        R + ' links ' + IntToStr(Links));
      Check('profile folder is a junction: named files still removed',
        CountThere(App, Named) = 0, '');
    end;

    { The install folder itself is a junction }
    W := Work + '\j3';
    App := W + '\Programs\DRS Companion';
    MakeAll(W + '\realapp', Named);
    if not MakeJunction(App, W + '\realapp') then
      Check('install folder is a junction: made', False, 'mklink failed')
    else begin
      R := DrsRemoveSettings(App, W + '\Local\DRS Companion profiles',
        W + '\Local\DRS_Companion', Removed, Failed, Links);
      Check('install folder is a junction: target untouched',
        (CountThere(W + '\realapp', Named) = ListCount(Named)) and DrsIsLink(App) and (Links = 1),
        R + ' links ' + IntToStr(Links));
    end;

    { A file in use is counted, the rest still goes }
    W := Work + '\u1';
    App := W + '\Programs\DRS Companion';
    Fresh(W, False);
    MakeFile(App + '\notes.txt');
    if not Exec(ExpandConstant('{cmd}'), '/c attrib +r "' + App + '\config.json"', '', SW_HIDE,
      ewWaitUntilTerminated, Failed) then
      Check('read-only file: made', False, 'attrib failed')
    else begin
      R := DrsRemoveSettings(App, W + '\Local\DRS Companion profiles',
        W + '\Local\DRS_Companion', Removed, Failed, Links);
      Check('file that cannot be removed: counted, rest removed',
        (Failed = 1) and FileExists(App + '\config.json') and
        (CountThere(App, Named) = 1) and DirExists(App), IntToStr(Failed) + ' failed');
      Exec(ExpandConstant('{cmd}'), '/c attrib -r "' + App + '\config.json"', '', SW_HIDE,
        ewWaitUntilTerminated, Failed);
    end;

    if Failures = 0 then
      Results.Add('ALL PASS (' + IntToStr(Results.Count) + ' checks)')
    else
      Results.Add('FAILURES: ' + IntToStr(Failures));
    Results.SaveToFile(Work + '\results.txt');
  finally
    Results.Free;
  end;
end;
