; Test for setup's download rule (download_rule.iss): Python and ffmpeg are
; fetched one at a time, a failed or unverified ffmpeg never stops setup or
; throws away a good Python, and an ffmpeg already installed is never fetched.
;
; This is NOT the setup file. It installs nothing and makes no uninstaller.
; It stops in InitializeSetup and writes results.txt into the folder given
; by /WORK=. Its downloads go to its own temporary folder.
; /BASE= is the address of a small local web server that serves the folder
; <WORK>\serve (the file it serves is written by this test). A bad address
; (example.invalid, which never exists) proves a download that cannot happen.
;
; Run (after compiling into installer\out\tests):
;   python -m http.server 8765 --bind 127.0.0.1 --directory "<WORK>\serve"
;   test_download_rule.exe /VERYSILENT /SUPPRESSMSGBOXES /WORK="<WORK>" /BASE=http://127.0.0.1:8765/

[Setup]
AppName=DRS Companion download rule test
AppVersion=1
CreateAppDir=no
Uninstallable=no
PrivilegesRequired=lowest
DisableReadyPage=yes
OutputDir=..\out\tests
OutputBaseFilename=test_download_rule

#include "..\download_rule.iss"

[Code]
const
  BadUrl = 'https://example.invalid/x.7z';
  ZeroSha = '0000000000000000000000000000000000000000000000000000000000000000';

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

procedure MakeFile(const Path, Text: String);
begin
  ForceDirectories(ExtractFileDir(Path));
  SaveStringToFile(Path, Text, False);
end;

function Tmp(const Name: String): String;
begin
  Result := ExpandConstant('{tmp}\') + Name;
end;

function InitializeSetup(): Boolean;
var
  Work, Base, Served, Sha, Why, Text, R: String;
  Size: Int64;
  I: Integer;
  PyOk, FfOk, FfMissing: Boolean;
begin
  Result := False;
  Results := TStringList.Create;
  try
    Work := ExpandConstant('{param:WORK|}');
    Base := ExpandConstant('{param:BASE|}');
    if (Work = '') or (Base = '') then begin
      Log('No /WORK= or /BASE= given; nothing tested.');
      Exit;
    end;
    Work := RemoveBackslashUnlessRoot(Work);

    { The served file and its true hash and size }
    Text := '';
    for I := 1 to 200 do
      Text := Text + 'DRS Companion download test line ' + IntToStr(I) + #13#10;
    Served := Work + '\serve\small.bin';
    MakeFile(Served, Text);
    Sha := GetSHA256OfFile(Served);
    FileSize64(Served, Size);

    { Is ffmpeg already installed? }
    Check('ffmpeg needed: empty folder', DrsFfmpegNeeded(Work + '\app1'), '');
    MakeFile(Work + '\app2\bin\ffmpeg.exe', 'keep me');
    Check('ffmpeg not needed: already there', not DrsFfmpegNeeded(Work + '\app2'), '');
    ForceDirectories(Work + '\app3\bin\ffmpeg.exe');
    Check('ffmpeg needed: a folder with its name', DrsFfmpegNeeded(Work + '\app3'), '');
    Check('ffmpeg needed: no folder given', DrsFfmpegNeeded(''), '');

    { One file at a time }
    Check('bad address: refused', not DrsFetchOne(BadUrl, 'bad.7z', ZeroSha, 10, Why), Why);
    Check('bad address: says why', Why <> '', '');
    Check('bad address: no file left', not FileExists(Tmp('bad.7z')), '');

    Check('good file: fetched', DrsFetchOne(Base + 'small.bin', 'good.bin', Sha, Size, Why), Why);
    Check('good file: same bytes', FileExists(Tmp('good.bin')) and
      (GetSHA256OfFile(Tmp('good.bin')) = Sha), '');

    Check('wrong hash: refused',
      not DrsFetchOne(Base + 'small.bin', 'hash.bin', ZeroSha, Size, Why), Why);
    Check('wrong hash: no file left', not FileExists(Tmp('hash.bin')), '');

    Check('wrong size: refused',
      not DrsFetchOne(Base + 'small.bin', 'size.bin', Sha, Size + 1, Why), Why);
    Check('wrong size: no file left', not FileExists(Tmp('size.bin')), '');

    Check('not on the server: refused',
      not DrsFetchOne(Base + 'missing.bin', 'missing.bin', Sha, Size, Why), Why);
    Check('not on the server: no file left', not FileExists(Tmp('missing.bin')), '');

    { The check after the wizard's download page }
    MakeFile(Tmp('page_ok.bin'), Text);
    Check('page check: right size kept', DrsCheckFetched('page_ok.bin', Size, Why) and
      FileExists(Tmp('page_ok.bin')), Why);
    MakeFile(Tmp('page_bad.bin'), 'short');
    Check('page check: wrong size refused', not DrsCheckFetched('page_bad.bin', Size, Why), '');
    Check('page check: wrong size removed', not FileExists(Tmp('page_bad.bin')), '');
    Check('page check: missing refused', not DrsCheckFetched('page_none.bin', Size, Why), '');

    { Silent setup: Python good, ffmpeg address dead }
    PyOk := False; FfOk := False; FfMissing := False;
    R := DrsSilentFetch(True, True, Base + 'small.bin', 'py1.exe', Sha, Size,
      BadUrl, 'ff1.7z', Sha, Size, PyOk, FfOk, FfMissing);
    Check('dead ffmpeg: setup goes on', R = '', R);
    Check('dead ffmpeg: Python kept and verified', PyOk and FileExists(Tmp('py1.exe')) and
      (GetSHA256OfFile(Tmp('py1.exe')) = Sha), '');
    Check('dead ffmpeg: marked missing', FfMissing and not FfOk, '');
    Check('dead ffmpeg: no file left', not FileExists(Tmp('ff1.7z')), '');

    { Silent setup: Python good, ffmpeg fails its hash }
    PyOk := False; FfOk := False; FfMissing := False;
    R := DrsSilentFetch(True, True, Base + 'small.bin', 'py2.exe', Sha, Size,
      Base + 'small.bin', 'ff2.7z', ZeroSha, Size, PyOk, FfOk, FfMissing);
    Check('unverified ffmpeg: setup goes on', R = '', R);
    Check('unverified ffmpeg: never used', FfMissing and not FfOk and
      not FileExists(Tmp('ff2.7z')), '');
    Check('unverified ffmpeg: Python kept', PyOk and FileExists(Tmp('py2.exe')), '');

    { Silent setup: both good }
    PyOk := False; FfOk := False; FfMissing := False;
    R := DrsSilentFetch(True, True, Base + 'small.bin', 'py3.exe', Sha, Size,
      Base + 'small.bin', 'ff3.7z', Sha, Size, PyOk, FfOk, FfMissing);
    Check('both good: fetched', (R = '') and PyOk and FfOk and not FfMissing and
      FileExists(Tmp('ff3.7z')), R);

    { Silent setup: Python fails, so setup stops and ffmpeg is not fetched }
    PyOk := False; FfOk := False; FfMissing := False;
    R := DrsSilentFetch(True, True, BadUrl, 'py4.exe', Sha, Size,
      Base + 'small.bin', 'ff4.7z', Sha, Size, PyOk, FfOk, FfMissing);
    Check('dead Python: setup stops', R <> '', '');
    Check('dead Python: ffmpeg not fetched', not FfOk and not FfMissing and
      not FileExists(Tmp('ff4.7z')), '');

    { Silent setup: ffmpeg already installed, Python already here }
    PyOk := False; FfOk := False; FfMissing := False;
    R := DrsSilentFetch(False, False, BadUrl, 'py5.exe', Sha, Size,
      BadUrl, 'ff5.7z', Sha, Size, PyOk, FfOk, FfMissing);
    Check('nothing needed: nothing fetched, nothing missing',
      (R = '') and not PyOk and not FfOk and not FfMissing, R);

    { Silent setup run again: a verified Python is not fetched again }
    PyOk := True; FfOk := False; FfMissing := False;
    R := DrsSilentFetch(True, True, BadUrl, 'py1.exe', Sha, Size,
      Base + 'small.bin', 'ff6.7z', Sha, Size, PyOk, FfOk, FfMissing);
    Check('already fetched: Python not fetched again', (R = '') and PyOk and FfOk, R);

    if Failures = 0 then
      Results.Add('ALL PASS (' + IntToStr(Results.Count) + ' checks)')
    else
      Results.Add('FAILURES: ' + IntToStr(Failures));
    Results.SaveToFile(Work + '\results.txt');
  finally
    Results.Free;
  end;
end;
