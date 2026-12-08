# Install Companion

Companion (DRS Companion) is a Windows app that drives DRS (DaVinci Resolve Studio) through its
official Python scripting. It turns repetitive editing work into a few clicks:

- **Drone editor:** pick your best clips, plan jump cuts at the strongest motion (or at the
  parts you marked in DRS), and review them in an editable cut list. Then build a new
  timeline with DRS's built-in or your installed transitions and your color file (LUT), and
  render it with your render preset.
- **Still photo:** grab a still or export the current frame as a photo (optionally rendered
  with a render preset you pick).
- **Photos:** import photos into a new album, select them, and export them as 16-bit PNG files.

All three open as tabs in one Chrome or Edge window. [How to use Companion](how-to-use.md)
explains each one. The pictures in these guides come from practice mode, with made-up clips
and photos.

## What you need

- Windows 10 or 11, 64-bit
- **DRS Studio 21.2 or newer** (the paid version; the free version does not allow outside
  scripts). You install this yourself. The setup file cannot provide it. Companion checks it
  each time it connects to DRS: see [If your DRS is not the right one](#if-your-drs-is-not-the-right-one).
- Google Chrome or Microsoft Edge, which shows Companion's screens. Companion does not include
  a browser.
- An internet connection while setup runs. After that, Companion goes online for one thing only:
  to see whether a newer Companion is out (see [Newer versions](#newer-versions)). It works
  without the internet.

Setup fetches the rest from their publishers, one at a time, and checks each download before
using it. A download that fails its check is thrown away, never used:

- **ffmpeg** (about 169 MB to download), so automatic cuts can follow movement in your footage.
  If the Companion folder already has ffmpeg (for example when you install a newer Companion
  over an older one), setup keeps it and downloads nothing. If ffmpeg cannot be downloaded,
  setup still finishes and says **ffmpeg could not be downloaded, so Plan cuts spaces cuts
  evenly**; run setup again later to add it.
- **Python 3.14.10** (about 32 MB), only if Python 3.10 or newer with Tcl/Tk is not already on
  your computer. It is installed for you only. Companion cannot run without Python, so if it
  cannot be downloaded, setup stops. A failed ffmpeg download never throws away a good Python
  download.

## Install

1. Close Companion if it is open. Double-click the setup file, `DRS_Companion_Setup_0.4.16.exe`.
   If Companion 0.4.5 or newer is still running, setup asks you to close it, then press
   **OK**. Companion keeps running for a few seconds after its window is closed, so setup
   can still see it then: wait a moment and press **OK** again. Companion 0.4.4 and
   older cannot be noticed, so close it yourself first.
2. **Expect a warning.** The setup file is not signed, so Windows may say it comes from an
   **unknown publisher**. If you see **Windows protected your PC**, press **More info**, then
   **Run anyway**. Do this only if you got the file from someone you trust. The ffmpeg that
   setup fetches is not signed either.
3. Read the welcome page and press **Next**.
4. Leave the folder as it is (`%LOCALAPPDATA%\Programs\DRS Companion`) unless you need another.
   Companion saves its settings in this folder, so it must be one you can write to. No
   administrator password is needed for the usual folder.
5. Choose **Microsoft Edge** or **Google Chrome**. If the one you pick is not on your computer,
   setup says so and offers to open its official download page. Setup does not install the
   browser for you: install it before you start Companion.
6. Keep or change the Start menu folder.
7. Leave **Create a desktop icon** selected to get a **DRS Companion** icon on your desktop, with
   the same picture as the setup file. A different icon with the same name is never replaced.
8. Check the last page, which lists what will be downloaded (or says **ffmpeg: already here,
   kept** when the Companion folder already has ffmpeg), and press **Install**. The downloads
   and the unpacking can take a while. If Python is needed, its installer shows its own
   progress.
9. Start Companion from the desktop icon or the Start menu: **DRS Companion**. Setup does not
   start it for you.

To change the browser later, run the setup file again and pick the other one.

## Turn on scripting in DRS (once)

Do this yourself; Companion does not touch DRS's preferences.

1. In DRS, open **Preferences > System > General**.
2. Set **External scripting using** to **Local**.
3. Press **Save**.

If Companion cannot reach DRS, it shows these steps again, with **Try again** and **Launch
DRS**.

![The screen shown when Companion cannot reach DRS](pictures/not-connected.png)

## First start

Companion asks where your exports go. The box starts empty: type a folder or press **Browse**,
then press **Start**. The folder is created if it is missing. If a saved folder later cannot be
created (drive gone, no permission), you are asked again. Nothing is ever moved elsewhere
silently.

![The first start screen](pictures/first-start.png)

## Choose your color files and render presets

Companion comes with none chosen. The menus list the color files and render presets that DRS on
your computer has. Check your first export before you rely on a color file or preset.

| Menu | Where it is | Used for |
| --- | --- | --- |
| **Color file (LUT)** | Drone editor, under **Color and export** | The new video timeline. Optional |
| **Render preset** | Drone editor, under **Color and export** | Rendering your video. **Build and render** needs one |
| **Render preset for the still** | **Still photo** tab | The optional extra render of a still photo |
| **Color file (LUT) for raw photos (PNG and JPG get none)** | **Photos** tab | The photo export of raw photos, such as DNG files. PNG and JPG photos get no color file, so an export of only those needs none |

Your choices are remembered, and they stay when you open another project. A menu with nothing
chosen says **Not chosen**, except the video's color file menu, which says **None (no color
file)**: no color file is then applied, and the video is still built and, if you ask, rendered.
You can go back to **Not chosen** (or **None**) at any time. Two color files with the same name
are shown with their folder. If a color file
you chose for video cannot be found, it is marked **(not found)** and nothing is built until it is
back or you choose again.

![The Color and export menus in the Drone editor](pictures/color-and-export.png)

The color file menus are filled when Companion starts. After adding a color file to DRS, press
**Refresh**.

## Practice without DRS

To try the screens on a practice project, with no DRS, open PowerShell in the Companion folder
(`%LOCALAPPDATA%\Programs\DRS Companion`) and run:

```powershell
py -3 -m drs_companion --demo
```

Practice mode keeps its settings in a temporary folder and leaves your own settings and desktop
alone. Its clips are not real files: a stand-in pretends to read them, so you can see Plan
cuts' progress bar and its **Stop** button, and a second Plan cuts of the same clips uses what
it remembers.

## If your DRS is not the right one

Companion works only with **DaVinci Resolve Studio 21.2 or newer**. Each time it connects to DRS
(by itself, at **Refresh** or **Try again**, after **Launch DRS**, or after DRS stopped answering)
it first reads only the name and version of DRS. With the free version, a version older than 21.2,
or a DRS that does not say, it shows **Companion cannot be used with this DaVinci Resolve**, with
what is needed and what you have. Nothing else is read from DRS and nothing in DRS is changed;
only **Try again**, **Refresh** (it checks again, like **Try again**) and **Close Companion**
work, and **Show activity** still opens the list, even while DRS is not answering. Install or open
DaVinci Resolve Studio 21.2 or newer: Companion notices by itself and carries on. If it says DRS
may have crashed or not be answering, close DRS (if it will not close, end **DaVinci Resolve** in
Task Manager), then press **Launch DRS** in Companion. After that DRS closes, or while a DRS starts
or runs without answering, Companion shows **Waiting for DaVinci Resolve Studio 21.2 or newer**.
Until DaVinci Resolve Studio 21.2 or newer answers, only **Try again** and **Close Companion**
work, and **Launch DRS** only once DRS has closed. If DRS runs but does not answer, the screen
shows the steps: in DRS, set **External scripting using** to **Local** (Preferences > System >
General), press **Save**, then press **Try again**.

## Newer versions

When Companion starts, it goes online once to ask GitHub whether a newer Companion is out. It
sends no personal details, and the check runs on the side, so it never delays Companion's start
or close; without the internet nothing is said and Companion works as usual. If there is a newer one, the top bar shows **Version ... is out: see
what is new**, which opens the DRS Companion download page in your browser. Nothing is
downloaded or installed by itself: to update, download the new setup file and run it.

To switch this off, press **Help** and clear **Check online for a newer Companion each time it
starts**. Companion then never asks, and shows no notice. Select the box again to switch it back
on (it asks at the next start).

## If something goes wrong

| You see | Do this |
| --- | --- |
| "DRS Companion needs Python 3.10 or later" | Run setup again, or install Python from python.org with "Add python.exe to PATH" and "tcl/tk" selected |
| "Google Chrome was not found" or "Microsoft Edge was not found" | Install that browser from the address in the message, or run setup again and pick the other one. Then start Companion again |
| "ffmpeg could not be downloaded" or "ffmpeg could not be set up" (during setup), or cuts are always evenly spaced | Companion works, but spaces cuts evenly. Run setup again later (it keeps your settings), then start Companion again. The activity log says why cuts were evenly spaced |
| "Setup has detected that DRS Companion is currently running" (or "Uninstall has detected ...") | Close Companion (its window, or **Close Companion**), wait a few seconds, then press **OK**. If you closed its window while it was rendering, it closes by itself when the render ends. If setup keeps saying this, DRS may be stuck: close DRS (if it does not close, end **DaVinci Resolve** in Task Manager), wait a few seconds, then press **OK** |
| "Companion's start-up check found a problem" (during setup) | Open the setup log, a file named `Setup Log ...` in your temporary folder (`%TEMP%`) |
| "Companion stopped with a problem" | Read `DRS_Companion.log` in the Companion folder |
| "DRS Companion is already running." | Look for it on the taskbar. If you have just closed its window, wait a few seconds and start it again |
| A box: "DRS Companion is already open, but it has not answered for 25 seconds ..." | A copy of Companion is stuck, usually because DRS is. **Yes** closes that copy and starts a new one; DRS is left as it is. If DRS is only playing a timeline, press **No** and pause it |
| "Companion could not confirm that ... in DRS is the project that was listed" (after **Delete** or **Open** in **Projects**) | Nothing was deleted or opened. Press **Projects** again and select again; see [Projects: open or delete](how-to-use.md#projects-open-or-delete) |
| Two photos with the same name were exported | Nothing is wrong: the second file's name ends ` (2).png`; see [Photos](how-to-use.md#photos) |
| Disconnected | Open DRS, check **External scripting using** is **Local**, press **Try again** |

## Uninstall

Close Companion first. Then open **Windows Settings > Apps**, find **DRS Companion** in the list
of installed apps and choose **Uninstall**. If Companion 0.4.5 or newer is still running,
uninstall asks you to close it, then press **OK**. After its window is closed, Companion keeps
running for a few seconds, so wait a moment before you press **OK**.

First you are asked whether you are sure you want to remove DRS Companion; choose **Yes**.
A second box then asks **Also remove your settings, logs and browser data?** It starts
not selected. Select it or leave it, then press **OK**.

Uninstall removes Companion's program files, its copy of ffmpeg, and the desktop shortcut if
that shortcut starts this installed copy.

**Not selected (the usual choice), your settings are kept.** These stay behind:

- in the Companion folder: your settings (`config.json`), the list of projects Companion made
  (`own_projects.json`), what Plan cuts remembers from your videos (`motion_memory.json`, which
  trims itself), your browser choice (`browser.txt`) and the logs, including the activity log
- Companion's own browser profiles, in `%LOCALAPPDATA%\DRS Companion profiles`

If you install again into the same folder, your settings are used again, and setup makes the
desktop icon again if its box is selected.

**Selected**, uninstall also removes those settings files and logs from the Companion folder,
then the folder `%LOCALAPPDATA%\DRS Companion profiles`, then the Companion folder itself if
nothing else is left in it. It removes only Companion's own files by name: anything else you
put in the Companion folder stays, and so does the folder. The browser profiles are shared by
every copy of Companion on this computer for your Windows account, so another copy starts with
a fresh browser window afterwards.

Either way, uninstall never removes:

- Python, if setup installed it (remove it from the same list if you do not want it)
- your exports, your DRS projects or anything in DRS

If Companion or its browser window is still open, some files cannot be removed; uninstall says
so and names the folders. Close them and delete what is left yourself. A silent uninstall
always keeps your settings.

A silent setup or silent uninstall (`/VERYSILENT /SUPPRESSMSGBOXES`) run while Companion 0.4.5
or newer is open (or was closed a few seconds ago) changes nothing and
ends with exit code 1; close Companion, wait a few seconds and run it again.

## License

MIT; see the `LICENSE` file in the Companion folder. Not affiliated with, endorsed by or
sponsored by Blackmagic Design. DaVinci Resolve is a trademark of Blackmagic Design Pty Ltd. No
third-party transition packs or effects are included.
