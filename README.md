# DRS Companion

A free Windows app that drives DaVinci Resolve Studio through its official Python scripting, so
repetitive editing work takes a few clicks. Designed and directed by Rafiq, built with Claude.

## ⚠️ Read this before you download

**You need DaVinci Resolve Studio 21.2 or newer, the paid version. With the free or an older
version, Companion cannot be used.**

- Windows 10 or 11, 64-bit (tried only on Windows 11), with Chrome or Edge.
- The setup file is not signed, so Windows may warn you. If you trust it, press **More info**,
  then **Run anyway**.
- Resolve has sometimes crashed while closing after being used with Companion.
- If you use Companion to close Resolve and it is still open after 60 seconds, it is forced
  closed. Your project is saved first.
- Companion does not respond while Resolve plays a timeline. Pause to carry on.
- Tried with only one color file (LUT).
- Companion goes online to check for a newer version of itself. You can switch that off.

## Download

**[DRS_Companion_Setup_0.4.11.exe](https://github.com/rafiqkmateen/drs-companion/releases/download/v0.4.11/DRS_Companion_Setup_0.4.11.exe)**

SHA-256: `27D908DBDE26CA1E01457F22A7A297982B0001B313F34F0F30DB7E8BA3817C63`

To check the file before you run it, in PowerShell:

```powershell
Get-FileHash .\DRS_Companion_Setup_0.4.11.exe -Algorithm SHA256
```

Then follow the [install guide](docs/install-guide.md). In Resolve, set **Preferences > System >
General > External scripting using** to **Local** once.

## What it does

- **Drone editor:** pick your best clips, plan jump cuts at the strongest motion (or at the parts
  you marked in Resolve), review them in an editable cut list, then build a new timeline with
  transitions and your color file and render it with your render preset.
- **Still photo:** grab a still or export the current frame as a photo.
- **Photos:** import photos into a new album, select them and export them as 16-bit PNG files.

![The Drone editor in practice mode](docs/front-page.png)

[How to use it](docs/how-to-use.md). The pictures come from practice mode, with made-up clips.

## Architecture

Python standard library only. The screens are a local web page shown in a Chrome or Edge window.

| Part | What it holds |
| --- | --- |
| `drs_companion/logic` | Decisions and file handling (paths, settings, cut planning, transitions, motion). No Resolve, no window |
| `drs_companion/adapter` | The only code that talks to Resolve. Every call runs on one worker thread |
| `drs_companion/web` | The local web server, the controller and the page |
| `drs_companion/rescue.py` | A separate small process that can still act when a Resolve call hangs |
| `drs_companion/testing` | A fake Resolve for tests and practice mode |
| `installer` | The Inno Setup script and its download, removal and shortcut rules |

Design choices worth reading in the code:

- **The server is local and locked down.** It listens on 127.0.0.1, needs a token made for each
  start, refuses a wrong Host or a foreign Origin, sends no CORS headers and serves a fixed list
  of files ([server.py](drs_companion/web/server.py)).
- **Your existing timelines are not changed.** Automated edits go on a new, uniquely named
  timeline. Companion does save your project, add photo albums, put your color file on raw
  photos that have none, and delete projects you select and confirm, with no backup. Each step
  checks Resolve's answer and reads back what it set where the API allows
  ([resolve_adapter.py](drs_companion/adapter/resolve_adapter.py)).
- **Requirements fail closed.** A Resolve that is too old, is not Studio or does not identify
  itself is asked only its name, version and whether it is Studio.
- **The API surface is written down.** The app uses only the calls in
  [api_table.py](drs_companion/adapter/api_table.py), and the fake Resolve refuses any other.
- **Downloads are verified.** Setup fetches Python (only if needed) from python.org and ffmpeg
  from its publisher's GitHub release, and checks the size and SHA-256 of each before using it.
- **One internet request.** At start, Companion asks GitHub whether a newer release exists. It
  sends nothing about you or your work beyond what any web request shows, downloads nothing and
  can be switched off.

## How it is tested

- 1,375 automated tests (`unittest`), run against the fake Resolve, so no Resolve is needed.
- The installer's rules have their own small test programs in `installer/tests`.
- Version 0.4.9 was walked through by script on real DaVinci Resolve Studio 21.2.1. One fault was
  found, fixed in 0.4.10 and checked again there. 0.4.11 then changed how the screens fit the
  window, which was checked in the browser.
- The 0.4.11 setup file was run on a GitHub computer (Windows Server) with Python removed, both
  silently and by clicking through its pages, each once normally and once with the ffmpeg
  download blocked. All four runs passed the start-up check.

## Run it from the source

You need Windows, Python 3.10 or newer and Chrome or Edge. Practice mode needs no Resolve:

```powershell
py -3 -m drs_companion --demo
```

Run the tests:

```powershell
py -3 -m unittest discover -s tests -t .
```

Build the setup file with Inno Setup 6.7 from `installer/DRS_Companion.iss`.

## Honest limits

Besides the points at the top:

- The block on an old or free Resolve is proven only with the fake Resolve; neither was tried.
- If you close Companion's window while Resolve is hung, Companion cannot start again until
  Resolve is closed.
- A project renamed in Resolve while Companion was closed, with a new one then made under the old
  name: deleting the new one also forgets the transitions selected for the renamed one.
- Resolve's project folders are told apart by name only, so same-named folders holding
  same-named projects can be confused. If you switch between such folders after Companion shows
  the project list, **Delete can remove the wrong project, and no copy is kept**.
- If the folder you pick has no media of its own, Import folder looks up to 3 folder levels down;
  if it finds more than 500 files there, it imports nothing.
- Two photos with the same name (for example a JPG and a TIF) cannot be exported together.
- Photo previews were tried with files from one camera maker.
- Keeping the computer awake through a long render has not been proven.
- The first start checks online for a newer version before you can switch that off.
- A color file or render preset other than the ones tried may behave differently: check your
  first export.

## License

MIT; see [LICENSE](LICENSE). Not affiliated with, endorsed by or sponsored by Blackmagic Design.
DaVinci Resolve is a trademark of Blackmagic Design Pty Ltd. No third-party transition packs,
effects, Python or ffmpeg are included.
