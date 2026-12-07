[Code]
{ The setup page that asks Chrome or Edge. Its two choices are ordinary
  Windows radio buttons, drawn by Windows itself, so they scale with the
  display (the list style's own drawing showed cut circles on one PC). }

var
  DrsEdgeRadio, DrsChromeRadio: TNewRadioButton;

function DrsCreateBrowserPage(const AfterID: Integer): TWizardPage;
var
  Note: TNewStaticText;
begin
  Result := CreateCustomPage(AfterID, 'Browser',
    'Which browser should Companion open its screens in?');
  Note := TNewStaticText.Create(Result);
  Note.Parent := Result.Surface;
  Note.Left := 0;
  Note.Top := 0;
  Note.Width := Result.SurfaceWidth;
  Note.AutoSize := False;
  Note.WordWrap := True;
  Note.Caption := 'Companion does not include a browser. If the one you pick is not on ' +
    'this computer, setup tells you where to get it.';
  Note.AdjustHeight;

  DrsEdgeRadio := TNewRadioButton.Create(Result);
  DrsEdgeRadio.Parent := Result.Surface;
  DrsEdgeRadio.Left := 0;
  DrsEdgeRadio.Top := Note.Top + Note.Height + ScaleY(12);
  DrsEdgeRadio.Width := Result.SurfaceWidth;
  DrsEdgeRadio.Height := ScaleY(22);
  DrsEdgeRadio.Caption := 'Microsoft Edge';
  DrsEdgeRadio.Checked := True;

  DrsChromeRadio := TNewRadioButton.Create(Result);
  DrsChromeRadio.Parent := Result.Surface;
  DrsChromeRadio.Left := 0;
  DrsChromeRadio.Top := DrsEdgeRadio.Top + DrsEdgeRadio.Height + ScaleY(4);
  DrsChromeRadio.Width := Result.SurfaceWidth;
  DrsChromeRadio.Height := ScaleY(22);
  DrsChromeRadio.Caption := 'Google Chrome';
end;
