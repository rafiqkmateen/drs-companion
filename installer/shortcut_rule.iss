; The rules for the desktop "DRS Companion.lnk".
;
; Setup makes that shortcut when its box is ticked, and only if nothing is
; there under that name. Uninstall removes it only when it points into the
; installed folder. Any other shortcut with the same name, or one that cannot
; be read, is left alone.
; The rules take both paths as parameters, so their test never needs the real
; desktop (tests\test_shortcut_rule.iss).

[Code]
{ True when Target is a file or folder strictly inside Folder. }
function DrsPathInside(const Target, Folder: String): Boolean;
var
  T, F: String;
begin
  Result := False;
  if (Trim(Target) = '') or (Trim(Folder) = '') then
    Exit;
  T := Target;
  F := Folder;
  StringChangeEx(T, '/', '\', True);
  StringChangeEx(F, '/', '\', True);
  T := ExpandFileName(T);
  F := AddBackslash(ExpandFileName(F));
  if (Length(F) < 4) or (Length(T) <= Length(F)) then
    Exit;  { never treat a drive root as the install folder }
  Result := CompareText(Copy(T, 1, Length(F)), F) = 0;
end;

{ Install-folder guard: True when installing into Dir would write into Old
  (%LOCALAPPDATA%\DRS_Companion). That covers Dir being Old or inside it,
  and Dir being Old's parent, where the code folder drs_companion would be Old
  because Windows ignores case. }
function DrsFolderForbidden(const Dir, Old: String): Boolean;
var
  Code: String;
begin
  Result := True;
  if (Trim(Dir) = '') or (Trim(Old) = '') then
    Exit;
  Code := AddBackslash(Dir) + 'drs_companion';
  Result := (CompareText(AddBackslash(ExpandFileName(Dir)), AddBackslash(ExpandFileName(Old))) = 0) or
    DrsPathInside(Dir, Old) or
    (CompareText(AddBackslash(ExpandFileName(Code)), AddBackslash(ExpandFileName(Old))) = 0) or
    DrsPathInside(Code, Old);
end;

{ Read a shortcut's target. False when it cannot be read. }
function DrsShortcutTarget(const LnkPath: String; var Target: String): Boolean;
var
  Shell, Link: Variant;
begin
  Result := False;
  Target := '';
  try
    Shell := CreateOleObject('WScript.Shell');
    Link := Shell.CreateShortcut(LnkPath);
    Target := Link.TargetPath;
    Result := Trim(Target) <> '';
  except
    Log('Could not read the shortcut ' + LnkPath + ': ' + GetExceptionMessage);
    Target := '';
    Result := False;
  end;
end;

{ Setup's desktop icon. It matches what Companion itself would write (see
  logic\shortcut.py). Returns 'created', 'kept' (something is already there)
  or 'failed'. }
function DrsAddShortcut(const LnkPath, AppDir: String): String;
var
  Dir: String;
begin
  if FileExists(LnkPath) then begin
    Log('Desktop shortcut left alone: one is already there.');
    Result := 'kept';
    Exit;
  end;
  Dir := RemoveBackslashUnlessRoot(AppDir);
  try
    CreateShellLink(LnkPath, 'DRS Companion - control app for DaVinci Resolve Studio',
      AddBackslash(Dir) + 'Launch_DRS_Companion.bat', '', Dir,
      AddBackslash(Dir) + 'drs_companion.ico', 0, SW_SHOWNORMAL);
    Result := 'created';
  except
    Log('Desktop shortcut could not be made: ' + GetExceptionMessage);
    Result := 'failed';
  end;
end;

{ Returns 'none' (no shortcut), 'removed', 'kept' or 'failed'. }
function DrsRemoveOwnShortcut(const LnkPath, AppDir: String): String;
var
  Target: String;
begin
  if not FileExists(LnkPath) then begin
    Result := 'none';
    Exit;
  end;
  if not DrsShortcutTarget(LnkPath, Target) then begin
    Log('Desktop shortcut left alone: it could not be read.');
    Result := 'kept';
    Exit;
  end;
  if not DrsPathInside(Target, AppDir) then begin
    Log('Desktop shortcut left alone: it points to ' + Target + ', not into ' + AppDir + '.');
    Result := 'kept';
    Exit;
  end;
  if DeleteFile(LnkPath) then begin
    Log('Desktop shortcut removed: it pointed to ' + Target + '.');
    Result := 'removed';
  end else begin
    Log('Desktop shortcut could not be removed: ' + LnkPath);
    Result := 'failed';
  end;
end;
