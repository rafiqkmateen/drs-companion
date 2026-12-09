[Code]
{ The rule for "Also remove your settings, logs and browser data?" at uninstall.

  It removes only Companion's own named files in the install folder, then
  Companion's browser profile folder, then the install folder if it is empty.
  It never deletes a whole folder by pattern, and it never follows a junction
  or link: one found is left alone and counted.
  The rule takes every path as a parameter, so its test never needs the real
  folders (tests\test_removal_rule.iss). It needs shortcut_rule.iss included
  first (DrsFolderForbidden, DrsPathInside). }

const
  DrsReparsePoint = $400;  { FILE_ATTRIBUTE_REPARSE_POINT }
  DrsProfileRoot = 'DRS Companion profiles';

{ The attributes of Path itself (a link is not followed). False if missing. }
function DrsItemAttributes(const Path: String; var Attr: DWORD): Boolean;
var
  F: TFindRec;
begin
  Result := False;
  Attr := 0;
  if FindFirst(RemoveBackslashUnlessRoot(Path), F) then
    try
      Attr := F.Attributes;
      Result := True;
    finally
      FindClose(F);
    end;
end;

function DrsIsLink(const Path: String): Boolean;
var
  Attr: DWORD;
begin
  Result := DrsItemAttributes(Path, Attr) and (Attr and DrsReparsePoint <> 0);
end;

function DrsAllDigits(const S: String): Boolean;
var
  I: Integer;
begin
  Result := S <> '';
  for I := 1 to Length(S) do
    if (S[I] < '0') or (S[I] > '9') then
      Result := False;
end;

{ True for a file name Companion itself writes in its install folder. }
function DrsSettingsFileName(const Name: String): Boolean;
var
  N: String;
  Inner: String;
begin
  N := Lowercase(Name);
  Result := (N = 'config.json') or (N = 'config.json.tmp') or
    (N = 'config.unreadable.json') or
    (N = 'own_projects.json') or (N = 'own_projects.json.tmp') or
    (N = 'motion_memory.json') or (N = 'motion_memory.json.tmp') or
    (N = 'drs_companion.render.json') or
    (N = 'browser.txt') or (N = 'add_shortcut.txt') or (N = 'no_shortcut.txt') or
    (N = 'drs_companion.log') or (N = 'drs_companion.previous.log') or
    (N = 'drs_companion.activity.log') or (N = 'drs_companion.activity.previous.log');
  if Result then
    Exit;
  { config.unreadable (N).json, N all digits }
  if (Length(N) > Length('config.unreadable ().json')) and
     (Copy(N, 1, Length('config.unreadable (')) = 'config.unreadable (') and
     (Copy(N, Length(N) - Length(').json') + 1, Length(').json')) = ').json') then begin
    Inner := Copy(N, Length('config.unreadable (') + 1,
      Length(N) - Length('config.unreadable (') - Length(').json'));
    Result := DrsAllDigits(Inner);
  end;
end;

{ The uninstall box, unticked. True only when ticked and OK was pressed;
  closing the box keeps. It only asks: it removes nothing. }
function DrsAskRemovalBox: Boolean;
var
  Form: TSetupForm;
  Box: TNewCheckBox;
  OkButton: TNewButton;
begin
  Form := CreateCustomForm(ScaleX(400), ScaleY(84), False, True);
  try
    Form.Caption := 'Uninstall DRS Companion';
    Box := TNewCheckBox.Create(Form);
    Box.Parent := Form;
    Box.Left := ScaleX(12);
    Box.Top := ScaleY(14);
    Box.Width := Form.ClientWidth - ScaleX(24);
    Box.Height := ScaleY(21);
    Box.Caption := 'Also remove your settings, logs and browser data?';
    Box.Checked := False;
    OkButton := TNewButton.Create(Form);
    OkButton.Parent := Form;
    OkButton.Caption := 'OK';
    OkButton.Width := Form.CalculateButtonWidth([OkButton.Caption]);
    OkButton.Height := ScaleY(23);
    OkButton.Left := Form.ClientWidth - OkButton.Width - ScaleX(12);
    OkButton.Top := Form.ClientHeight - ScaleY(23 + 12);
    OkButton.ModalResult := mrOk;
    OkButton.Default := True;
    Form.ActiveControl := Box;
    Result := (Form.ShowModal = mrOk) and Box.Checked;
  finally
    Form.Free;
  end;
end;

{ True for C:\... or \\server\...; a relative path or a bare 'C:' is not. }
function DrsFullPath(const Path: String): Boolean;
var
  P: String;
begin
  P := Trim(Path);
  Result := ((Length(P) >= 3) and (P[2] = ':') and (P[3] = '\')) or
    ((Length(P) > 2) and (Copy(P, 1, 2) = '\\'));
end;

{ Why the paths are refused, or '' when they may be used. Paths only:
  nothing is read or changed. }
function DrsRemovalRefusal(const AppDir, ProfileDir, OldDir: String): String;
var
  P: String;
begin
  Result := '';
  if (Trim(AppDir) = '') or (Trim(ProfileDir) = '') or (Trim(OldDir) = '') then begin
    Result := 'a folder is not known';
    Exit;
  end;
  if not DrsFullPath(AppDir) or not DrsFullPath(ProfileDir) or not DrsFullPath(OldDir) then begin
    Result := 'a folder is not a full path';
    Exit;
  end;
  if Length(AddBackslash(ExpandFileName(AppDir))) < 4 then begin
    Result := 'the install folder is a drive';
    Exit;
  end;
  if DrsFolderForbidden(AppDir, OldDir) then begin
    Result := 'the install folder is or holds ' + OldDir;
    Exit;
  end;
  P := RemoveBackslashUnlessRoot(ExpandFileName(ProfileDir));
  if CompareText(ExtractFileName(P), DrsProfileRoot) <> 0 then begin
    Result := 'the profile folder is not named ' + DrsProfileRoot;
    Exit;
  end;
  if (CompareText(AddBackslash(P), AddBackslash(ExpandFileName(OldDir))) = 0) or
     DrsPathInside(P, OldDir) or DrsPathInside(OldDir, P) then begin
    Result := 'the profile folder is or holds ' + OldDir;
    Exit;
  end;
  if (CompareText(AddBackslash(P), AddBackslash(ExpandFileName(AppDir))) = 0) or
     DrsPathInside(AppDir, P) then begin
    Result := 'the install folder is or is inside the profile folder';
    Exit;
  end;
end;

{ Deletes what is inside Dir, then Dir. Links are left alone and counted. }
procedure DrsDeleteTree(const Dir: String; var Removed, Failed, LinksLeft: Integer);
var
  F: TFindRec;
  Item: String;
begin
  if FindFirst(AddBackslash(Dir) + '*', F) then
    try
      repeat
        if (F.Name <> '.') and (F.Name <> '..') then begin
          Item := AddBackslash(Dir) + F.Name;
          if F.Attributes and DrsReparsePoint <> 0 then begin
            Log('Left alone (a link): ' + Item);
            LinksLeft := LinksLeft + 1;
          end else if F.Attributes and FILE_ATTRIBUTE_DIRECTORY <> 0 then
            DrsDeleteTree(Item, Removed, Failed, LinksLeft)
          else if DeleteFile(Item) then
            Removed := Removed + 1
          else begin
            Log('Could not remove ' + Item);
            Failed := Failed + 1;
          end;
        end;
      until not FindNext(F);
    finally
      FindClose(F);
    end;
  if RemoveDir(Dir) then
    Removed := Removed + 1
  else
    Log('Folder left (not empty or in use): ' + Dir);
end;

{ The removal. Returns '' when it ran, else why nothing was touched.
  Removed counts files and folders removed; Failed, files that could not be
  removed (for example in use); LinksLeft, links left alone. }
function DrsRemoveSettings(const AppDir, ProfileDir, OldDir: String;
  var Removed, Failed, LinksLeft: Integer): String;
var
  F: TFindRec;
  App, Prof, Item: String;
begin
  Removed := 0;
  Failed := 0;
  LinksLeft := 0;
  Result := DrsRemovalRefusal(AppDir, ProfileDir, OldDir);
  if Result <> '' then begin
    Log('Settings not removed: ' + Result + '.');
    Exit;
  end;
  App := RemoveBackslashUnlessRoot(ExpandFileName(AppDir));
  Prof := RemoveBackslashUnlessRoot(ExpandFileName(ProfileDir));

  { 1. Companion's own named files, in the install folder only }
  if DirExists(App) then begin
    if DrsIsLink(App) then begin
      Log('Left alone (a link): ' + App);
      LinksLeft := LinksLeft + 1;
    end else if FindFirst(AddBackslash(App) + '*', F) then
      try
        repeat
          Item := AddBackslash(App) + F.Name;
          if (F.Attributes and FILE_ATTRIBUTE_DIRECTORY = 0) and
             DrsSettingsFileName(F.Name) then begin
            if F.Attributes and DrsReparsePoint <> 0 then begin
              Log('Left alone (a link): ' + Item);
              LinksLeft := LinksLeft + 1;
            end else if DeleteFile(Item) then begin
              Log('Removed ' + Item);
              Removed := Removed + 1;
            end else begin
              Log('Could not remove ' + Item);
              Failed := Failed + 1;
            end;
          end;
        until not FindNext(F);
      finally
        FindClose(F);
      end;
  end;

  { 2. Companion's browser profile folder }
  if DirExists(Prof) then begin
    if DrsIsLink(Prof) then begin
      Log('Left alone (a link): ' + Prof);
      LinksLeft := LinksLeft + 1;
    end else begin
      DrsDeleteTree(Prof, Removed, Failed, LinksLeft);
      if not DirExists(Prof) then
        Log('Removed ' + Prof);
    end;
  end;

  { 3. The install folder, only if it is now empty }
  if DirExists(App) and not DrsIsLink(App) then
    if RemoveDir(App) then begin
      Log('Removed the empty folder ' + App);
      Removed := Removed + 1;
    end else
      Log('Install folder kept (not empty yet): ' + App);
end;
