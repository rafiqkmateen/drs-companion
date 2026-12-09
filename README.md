# DRS Companion

A free Windows app that drives DaVinci Resolve Studio through its official Python scripting, so
repetitive editing work takes a few clicks. Designed and directed by Rafiq, built with Claude.

## ⚠️ Read this before you download

**You need DaVinci Resolve Studio 21.2 or newer, the paid version. With the free or an older
version, Companion cannot be used.**

- Windows 10 or 11, 64-bit (tried only on Windows 11), with Chrome or Edge.
- An RTX 5070 or better graphics card is recommended, not required. Tried on an RTX 5070 Ti
  (12 GB) and an RTX 4060 (8 GB); on the 4060, Resolve stopped with its graphics error 702.
- The setup file is not signed, so Windows may warn you. If you trust it, press **More info**,
  then **Run anyway**.
- Resolve has sometimes crashed while closing after being used with Companion.
- If you use Companion to close Resolve and it is still open after 60 seconds, it is forced
  closed. Your project is saved first. A hidden render copy of Resolve that may still be writing
  a video is left running (checked with the fake Resolve only).
- **End DRS** ends every Resolve program but its crash report window, a hidden render copy
  included, without checking what it is doing.
- Companion does not respond while Resolve plays a timeline. Pause to carry on.
- Tried with only one color file (LUT).
- From 0.4.18, photos get no color file. Raw DNG photos export as Resolve shows them, without
  the DJI conversion. A photo that already has a color file keeps it and is named.
- From 0.4.19, the four "Resolve is already rendering" messages say how to clear a stuck old job:
  open the Deliver page and delete the old job from the render queue. Companion does not delete
  it for you.
- Companion goes online to check for a newer version of itself. You can switch that off.

## Download

**[DRS_Companion_Setup_0.4.19.exe](https://github.com/rafiqkmateen/drs-companion/releases/download/v0.4.19/DRS_Companion_Setup_0.4.19.exe)**

SHA-256: `A19E2977C14B8905E1016E0D827A31F2D349BB6DF082948473C480CBA2A9D993`

To check the file before you run it, in PowerShell:

```powershell
Get-FileHash .\DRS_Companion_Setup_0.4.19.exe -Algorithm SHA256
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
  timeline. Companion does save your project, add photo albums and delete projects you select and confirm, with no backup. Each step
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

- 1,671 automated tests (`unittest`), run against the fake Resolve, so no Resolve is needed.
- The installer's rules have their own small test programs in `installer/tests`.
- Version 0.4.9 was walked through by script on real DaVinci Resolve Studio 21.2.1. One fault was
  found, fixed in 0.4.10 and checked again there. 0.4.11 then changed how the screens fit the
  window, which was checked in the browser.
- For 0.4.12, two things its fixes rest on were tried on real Resolve Studio 21.2.1 with
  throwaway projects: how a project's creation date behaves, and how Resolve names the files of
  two photos with the same name. Three of the four fixes were then checked there. After Resolve
  was switched to a same-named project folder with a same-named project, Delete and Open were
  refused. Two photos with the same name gave two files, both with the color file. With Resolve
  frozen, a new start asked, closed the stuck copy and started, then waited until Resolve
  answered. The fourth, keeping another project's selected transitions when you delete, was
  checked only with the fake Resolve.
- At a render, Resolve starts a hidden second copy of itself that can stay after you quit. Left
  there, it stopped Companion from connecting: Companion kept saying Resolve was starting, and a
  Resolve opened again from Windows never answered. Fixed in 0.4.13 and 0.4.14 and checked on real
  Resolve Studio 21.2.1: with a copy left behind, Companion cleared it and connected, both when
  Companion was already open and when it was started after Resolve; **Close DRS** after a render
  left nothing running. On the test PC copies stayed behind after renders that failed, not after
  ones that succeeded, so some of these checks held a copy in place on purpose. A copy left by
  ending Resolve by force in the middle of a render was gone by itself about two minutes later.
  Companion ends only a hidden copy that is older than the running Resolve, or one left over when
  you press **Close DRS** or **Launch DRS**. From 0.4.17 it first looks whether the copy is still
  writing: one that may be is left running, Launch DRS waits, and the screen offers **End it
  anyway**, which asks first. That check was tried only with the fake Resolve and stand-in
  programs. Its line between idle and writing (no growth at all for about 9 seconds) was set from
  write counts measured on six real renders on Resolve Studio 21.2.1.
- For 0.4.16, on real Resolve Studio 21.2.1. By real mouse click, on a build before Delete and
  Open gained their extra checks: the Open and Delete questions (Cancel and OK), the Close DRS
  question (Cancel), the log folder button, and the import and export folder boxes. The photo
  box was opened from the page, not by a click. With the extra checks, Delete and Open were run
  by script and refused nothing they should allow. With Live Save off, a change survived
  Companion switching projects. While Resolve plays, the busy screen showed. With Resolve's
  crash report window still open after a crash, **Launch DRS** started Resolve and Companion
  connected in about 90 seconds instead of 10 minutes.
- Two 0.4.16 changes guard faults that were not reproduced. A box that sticks out under the
  taskbar is moved back on screen (a box pushed there on purpose was moved back). While Resolve
  quits, the likely path now words its message without scripting advice; that wording was shown
  only with the fake Resolve, and real quits showed the usual words.
- The 0.4.16 setup file was run on a GitHub computer (Windows Server) with Python removed, both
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
- Delete and Open make sure of a project by its name and creation date, and refuse if Resolve's
  project library or the project's last-saved date has changed since the list was shown. The
  last-saved date of the project open in Resolve is not compared, because Live Save changes it.
  For that project a copy made by exporting and importing it unchanged can carry the same
  creation date: under the same name in a same-named project folder it could be taken for the
  original. Delete keeps no copy.
- If Resolve gives no project creation dates, Delete and Open are refused and you do them in
  Resolve instead. Tried only on Resolve 21.2.1, which does give the dates.
- With projects of the same name in two Resolve project folders, deleting one can in a rare case
  also forget the transitions selected for the other.
- If a running Companion has not answered for 25 seconds, starting it again asks whether to close
  that copy. From 0.4.17, when Resolve's window still answers Windows (for example while it plays
  a timeline or shows an error box), it does not ask: it says Resolve is busy and starts nothing.
  Pause Resolve or answer its box. This was checked with the fake Resolve only. While Resolve
  itself is frozen, the new copy waits until Resolve answers; what it shows during that wait has
  not been seen.
- If Companion was closed during a render (for example a stuck copy closed by a new start), the
  next Companion asks Resolve about that render, without changing anything, and says whether it
  finished, failed or was stopped, is still rendering, or cannot tell. Checked with the fake
  Resolve only.
- If the folder you pick has no media of its own, Import folder looks up to 3 folder levels down;
  if it finds more than 500 files there, it imports nothing.
- Companion leaves a left-over render copy that may still be writing, but **End DRS** and **End
  it anyway** end it. Resolve 21.2.1 would not quit in the middle of a render; if Resolve crashes
  during one, render that export again.
- If Resolve crashes, Companion most likely stops answering while Resolve's crash report window
  is open. If that is Resolve's only window, after 45 seconds Companion says **DRS has crashed**,
  and it leaves the window for you to answer. The card was tried with a look-alike. On one real
  crash Companion recognized Resolve's window, but the card itself was not seen.
- Photo previews were tried with files from one camera maker.
- Keeping the computer awake through a long render has not been proven.
- The first start checks online for a newer version before you can switch that off.
- A color file or render preset other than the ones tried may behave differently: check your
  first export.

## License

MIT; see [LICENSE](LICENSE). Not affiliated with, endorsed by or sponsored by Blackmagic Design.
DaVinci Resolve is a trademark of Blackmagic Design Pty Ltd. No third-party transition packs,
effects, Python or ffmpeg are included.
