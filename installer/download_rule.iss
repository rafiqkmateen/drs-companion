[Code]
{ The rule for setup's downloads (Python and ffmpeg).

  Each file is fetched on its own, so one that fails never throws away the
  other. A file counts only when Inno checked its SHA-256 while downloading
  and its size is right; a file that fails either check is deleted, so it can
  never be used. ffmpeg is fetched only when the install folder has none:
  an ffmpeg already there is kept. A failed ffmpeg never stops setup
  (Companion then spaces cuts evenly); a failed Python does, because
  Companion cannot run without it.
  Every address and name is a parameter, so its test can use a bad address
  and a small local server (tests\test_download_rule.iss). }

{ True when AppDir has no bin\ffmpeg.exe file, so setup should fetch it. }
function DrsFfmpegNeeded(const AppDir: String): Boolean;
begin
  Result := (Trim(AppDir) = '') or not FileExists(AddBackslash(AppDir) + 'bin\ffmpeg.exe');
end;

{ True when Name is in the temporary folder with exactly Size bytes. Otherwise the file
  is deleted, Why says so, and False. }
function DrsCheckFetched(const Name: String; const Size: Int64; var Why: String): Boolean;
var
  Path: String;
  Got: Int64;
begin
  Why := '';
  Path := ExpandConstant('{tmp}\') + Name;
  Result := FileSize64(Path, Got) and (Got = Size);
  if not Result then begin
    if FileExists(Path) then
      Why := 'it has the wrong size'
    else
      Why := 'the file is not there';
    DeleteFile(Path);
    Log(Name + ' not used: ' + Why + '.');
  end;
end;

{ Downloads Url into the temporary folder as Name, with its SHA-256 and size checks. True only
  when both passed. Otherwise any file of that name is deleted, Why says what
  went wrong, and False. Never raises. }
function DrsFetchOne(const Url, Name, Sha: String; const Size: Int64; var Why: String): Boolean;
begin
  Result := False;
  Why := '';
  Log('Downloading ' + Url);
  try
    DownloadTemporaryFile(Url, Name, Sha, nil);
    Result := DrsCheckFetched(Name, Size, Why);
  except
    Why := GetExceptionMessage;
    DeleteFile(ExpandConstant('{tmp}\') + Name);
    Log('Download of ' + Name + ' failed: ' + Why);
  end;
end;

{ Silent setup's downloads, one at a time. Python first when NeedPy and not
  already fetched (PyOk); if it fails, the reason is returned (setup stops)
  and ffmpeg is not tried. Then ffmpeg when NeedFf and not already fetched
  (FfOk); if it fails, FfMissing is set and setup goes on. Returns '' when
  setup may go on. }
function DrsSilentFetch(const NeedPy, NeedFf: Boolean;
  const PyUrl, PyName, PySha: String; const PySize: Int64;
  const FfUrl, FfName, FfSha: String; const FfSize: Int64;
  var PyOk, FfOk, FfMissing: Boolean): String;
var
  Why: String;
begin
  Result := '';
  if NeedPy and not PyOk then begin
    PyOk := DrsFetchOne(PyUrl, PyName, PySha, PySize, Why);
    if not PyOk then begin
      Result := 'The Python download failed: ' + Why;
      Log(Result);
      Exit;
    end;
  end;
  if NeedFf and not FfOk then begin
    FfOk := DrsFetchOne(FfUrl, FfName, FfSha, FfSize, Why);
    FfMissing := not FfOk;
    if FfMissing then
      Log('ffmpeg could not be downloaded (' + Why + '); setup goes on without it.');
  end;
end;
