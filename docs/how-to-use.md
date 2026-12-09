# How to use Companion

Companion (DRS Companion) drives DRS (DaVinci Resolve Studio). Some buttons and messages on
screen call DRS "Resolve" or "DaVinci Resolve"; this guide quotes them as they appear. The
pictures come from practice mode, with made-up clips and photos.

## What you need
- DRS Studio 21.2 or newer (the paid version), which you install yourself. Companion cannot be
  used with any other DRS: see [If your DRS is not the right one](#if-your-drs-is-not-the-right-one)
- Companion, installed with its setup file; see [Install Companion](install-guide.md)
- Google Chrome or Microsoft Edge, which shows Companion's screens

## Set up once
1. Run the setup file ([Install Companion](install-guide.md)).
2. Switch on scripting in DRS yourself:
   **Preferences > System > General > External scripting using: Local**. Save.
   Companion never changes this setting. If it cannot connect, it shows these steps again.
3. Start Companion from the Start menu.
4. Choose where your exports go.
5. Choose your render presets, and any color files you want. None is chosen until you pick.

## Open the screens
Start **DRS Companion** from the Start menu, or double-click the desktop icon setup made.
Companion opens in a window of the browser you picked, Chrome or Edge, with three tabs: **Drone
editor**, **Still photo** and **Photos**. A command window may flash briefly; none stays open.
(If Python's windowless starter, `pyw` or `pythonw`, is not found, a command window stays open;
leave it open.)

If Companion stops with a problem, a Windows message box says so. The details are in
`DRS_Companion.log` in the Companion folder (`%LOCALAPPDATA%\Programs\DRS Companion`). Each
start without a command window adds to that log and keeps the earlier starts. A log over about
1 MB at start becomes `DRS_Companion.previous.log` (replacing the older one) and a new log
begins. If the browser you picked is not found, a message gives its download address and
Companion does not start. Install the browser, then start Companion again.

Every line of the activity list (**Show activity**) is also written, with the date and time, to
`DRS_Companion.activity.log` in the same Companion folder, so it is still there after Companion
closes. Over about 1 MB it becomes `DRS_Companion.activity.previous.log` (replacing the older
one) and a new file begins.

Messages on screen are in plain words, such as "The app hit an error, so this step stopped. The
details are in DRS_Companion.log."; the technical details go to `DRS_Companion.log`.

To try the screens on a practice project, with no DRS, run this in the Companion folder:

```powershell
py -3 -m drs_companion --demo
```

To stop, press **Close Companion** in the top bar: it saves your settings, stops Companion and
closes its window. While DRS is working it refuses, with "Resolve is still working (...);
Companion stays open until it finishes." While **Plan cuts** is working it does close: the
planning is stopped and no cuts are kept (to stop only the planning, press **Stop** in the
bottom bar instead). Closing the browser window also stops Companion; if DRS
is still working, Companion runs on until it has finished (planning is stopped, as above).

The top bar counts the videos and photos in the current bin (timelines and photo albums are not
counted). The not-connected message goes away once DRS connects. An old Done or Stopped bar, and
the top-bar message, clear when you start something new (such as **Refresh**, **Import folder**,
**Plan cuts**, a build or a photo action). The build buttons stay available on the Done bar.
A press that Companion refuses before doing any work (DRS working, not connected, nothing selected
and so on) keeps the Done bar and the notice; the reason for the refusal shows over the notice
for a few seconds. Once work has started, a failure does not bring an old Done bar back.

Each time Companion starts after the first, it checks the desktop shortcut: if you moved the
Companion folder it repairs its own shortcut, and on a different computer (a copied folder) it
adds one. A shortcut of another program with the same name is left alone. Running the setup file
again with **Create a desktop icon** selected puts a missing icon back. If you clear it, Companion
adds none.

The browser window uses its own profile, kept apart from your usual browsing in
`%LOCALAPPDATA%\DRS Companion profiles`, and is started with sync switched off.

A long message in the top bar is shortened with "..."; point at it to read all of it.

The top bar shows Companion's version number beside its name. **Help** opens a small box with
**Open the guide** (this guide; if Windows has no program for `.md` files it opens in Notepad) and
**Open the log folder** (the folder with `DRS_Companion.log` and the activity file), and the box
**Check online for a newer Companion each time it starts** (see [Newer versions](#newer-versions)).

Only one Companion runs at a time. Starting it again while it runs shows "DRS Companion is already
running." After you close its window, Companion stops within a few seconds, so wait a moment
before starting it again. If you closed its window while DRS was rendering, Companion keeps
running until the render ends and then closes by itself; start it again after that.

**When a stuck copy blocks a start.** If you closed Companion's window while DRS was stuck (not
answering), that copy cannot stop by itself. Start Companion again: once the old copy has not
answered for 25 seconds, a box says "DRS Companion is already open, but it has not answered for
25 seconds, so DRS is probably stuck. Close that copy of Companion and start a new one? DRS is
left as it is."

- **Yes** closes the old copy and starts a new one. The picks and cut list the old copy held are
  gone; DRS is not touched. If the old copy was rendering, the new one says how that render
  ended (see **How the last render ended** below); when it cannot tell, look in the folder
  yourself. If DRS is still stuck, see **Not responding** under
  [If something goes wrong](#if-something-goes-wrong).
- **No** starts nothing and leaves the old copy as it is.

When DRS is only busy (its window still answers Windows, for example while it plays a timeline or
shows an error box), there is no box. A message says "DRS Companion is already open and is waiting
for DRS, which is busy" and nothing is started: pause DRS or answer its box, and the open
Companion answers again. If DRS's window does not answer either, the box comes; if DRS was in fact
only playing, press **No** and pause playback. In the first 25 seconds you get "DRS Companion is
already running." instead, so wait a little and start it again.

**How the last render ended.** If Companion was closed while a render ran (for example a stuck copy
closed with **Yes**), the next Companion asks DRS about that render once it connects with the
project open. It only reads, and says in the activity list whether the render finished, failed or
was stopped, is still rendering, or that it cannot tell; then check the file it names. It says
"finished" only when DRS says so and every file is there. It cannot tell when another project is
open, when a photo album is current in DRS, when DRS no longer knows the render, or when DRS
says it is still rendering but no hidden render copy of DRS is running. "Still
rendering" is checked again at the next start. If that message keeps coming back, close
DRS (if it does not close, end **DaVinci Resolve** in Task Manager), wait a few seconds, then
start Companion again.

While Companion builds, renders, plans cuts or exports photos, it keeps the PC from going to
sleep (the screen may still turn off). Closing a laptop's lid can still put it to sleep, as set
in Windows. While DRS is shown as not answering (or Companion shows **Not responding**), it no
longer keeps the PC awake, so the PC sleeps as usual if you walk away. When a job that took 20
seconds or more ends, Companion's taskbar button flashes until you look at it.

When Companion starts, the screen says **Contacting DaVinci Resolve** (top bar: **Contacting
DRS**) until DRS first answers, usually within a few seconds. Companion asks DRS nothing until its
own screen is fully shown, so even when DRS is already stuck you get the **Not responding** box
with **End DRS** and **Close Companion** (see "If something goes wrong").

## If your DRS is not the right one

Companion works only with **DaVinci Resolve Studio 21.2 or newer**. Each time it connects to DRS
(by itself, at **Refresh** or **Try again**, after **Launch DRS**, or after DRS stopped answering)
it first reads only the name and version of DRS. With the free version, a version older than 21.2,
or a DRS that does not say, Companion shows **Companion cannot be used with this DaVinci
Resolve**, with **Needed** and **You have**. Nothing else is read from DRS and nothing in DRS is
changed. Only **Try again**, **Refresh** (it checks again, like **Try again**) and **Close
Companion** work, and **Show activity** still opens the list; every other button is off. This stays
so even while DRS is not answering. When DRS did not answer clearly, it may have crashed or not be
answering. Look at DRS for an error box. If DRS does not respond, close it (if it will not close,
end **DaVinci Resolve** in Task Manager), then press **Launch DRS** in Companion. Companion keeps
checking by itself, so a passing hiccup clears on its own. After that DRS closes, or while a DRS
starts or runs without answering, Companion shows **Waiting for DaVinci Resolve Studio 21.2 or
newer**. Until DaVinci Resolve Studio 21.2 or newer answers, only **Try again** and **Close
Companion** work, and **Launch DRS** only once DRS has closed. If DRS runs but does not answer, the
screen shows the steps: in DRS, set **External scripting using** to **Local** (Preferences >
System > General), press **Save**, then press **Try again**.
Once DaVinci Resolve Studio 21.2 or newer is open, Companion notices by itself and carries on.

## Newer versions

When Companion starts, it goes online once to ask GitHub whether a newer Companion is out. This
is the only time Companion goes online. It sends no personal details, and the check runs on the
side, so it never delays Companion's start or close; without the internet nothing is said and Companion works as usual. If there is a newer one, the
top bar shows **Version ... is out: see what is new** beside the version number. It opens the
DRS Companion download page in your browser. Nothing is downloaded or installed by itself: to
update, download the new setup file and run it (this version's is
`DRS_Companion_Setup_0.4.19.exe`).

To switch the check off, press **Help** and clear **Check online for a newer Companion each time
it starts**. Companion then never asks, and the notice is hidden. Select the box again to switch
it back on; it asks at the next start.

## Close or launch DRS
While Companion is connected, the top bar holds **Close DRS**. While it is not, the screen in the
middle has the one **Launch DRS** button. While DRS is starting there is no Launch button.

![The screen shown when Companion cannot reach DRS](pictures/not-connected.png)

**Close DRS** asks first. Press **OK** to go ahead, or **Cancel** to leave DRS open. Companion
then saves the open project and closes DRS. An empty untitled project that was never saved
closes without saving. Companion itself stays open. Your selected clips, the cut list, the
**Finishing** switches and the title are cleared; timing, transitions, color files, render
presets and export folder stay.

To go on, press **Launch DRS**. While DRS is still starting, the screen says so and Companion
does not contact DRS at all (contacting DRS while it starts can stop DRS answering until it is
restarted); pressing **Refresh** then also waits. Companion connects by itself once DRS is ready,
usually 10 to 40 seconds after DRS opens; you do not need to press **Refresh**. If DRS is running
but still not answering about 3 minutes after that, it says so in plain words. **Launch DRS** stays off until DRS has closed, or
for at most 2 minutes.

Companion also notices by itself, within a few seconds, when you open DRS yourself, when you
open or switch a project in DRS, and when DRS closes or stops answering. The top-bar badge then
shows **Connected** or not connected to match, with a short message. When DRS comes back, the
photo list is read again. When DRS is waiting for a project to be opened (its project list is
showing), Companion says so and minimizes its own window once, so it does not hide DRS; when a
project is open again the message goes and Companion reads DRS again.

Companion does not close DRS in these cases:
- DRS is rendering
- the open project has never been saved and has work in it (save it in DRS under a name first)
- the open project cannot be saved

**Close DRS** is also off while Companion is working. If DRS has not closed after 60 seconds,
Companion says so; DRS may be showing its own message. If DRS is still running a minute after
Companion asked it to close, Companion ends the DRS program the same way **End DRS** does (the
open project was saved first) and says so. Unlike **End DRS**, it leaves a hidden render copy of
DRS that may still be writing a video. A crash report window that DRS opened is left open
for you to answer. **Close Companion** still works throughout.

**A hidden render copy left from before.** When DRS renders, it starts a hidden copy of itself
that can stay running after DRS closes, and while it is there a new DRS does not answer. Companion
ends such a copy by itself only when it has written nothing at all for about 9 seconds. If it may
still be writing a video, Companion leaves it:
- After **Close DRS**, a message says so. Wait for the copy to finish before you press **Launch
  DRS**.
- At **Launch DRS**, DRS is not started and the card **DRS may still be writing a video** shows.
  Nothing happens by itself: wait for the copy to finish, then press **Launch DRS** again. Once
  Companion sees the copy has gone, the card goes.
- While a DRS that is already open waits for the copy, the same card shows. Companion carries on
  by itself once the copy has finished.

If it never finishes, press **End it anyway** and then **OK**; the video it was writing may then
be unfinished. This was tried only with the stand-in DRS, not on a real render.

New in 0.4.7: Companion lets go of DRS before asking it to close. If DRS crashes while closing,
Companion ends it after a few seconds instead of a minute. This is not proven to stop the crash.

## Projects: open or delete
**Projects** in the top bar lists the projects in DRS's current project folder (the folder DRS's
own project list shows; projects inside other folders are not listed). The open one says
**(open)** (not when the open project is DRS's blank, never-saved Untitled Project).

![The Projects list with one project selected to delete](pictures/projects.png)

- **Open** on a row opens that project. Companion saves the open project first, as for **New
  project**, and then starts fresh for the new one. If you have picks or cuts, it asks first.
- **Delete:** select one or more projects, press **Delete**, and read the question. It names every
  selected project. **Deleting cannot be undone, and there is no backup copy**, the same as
  deleting in DRS. Press **OK** to delete or **Cancel** to keep them. Footage files are not
  touched. Large projects can take a minute.
- If the open project is selected, Companion saves it and closes it first (DRS then shows a blank
  Untitled Project), and once it is deleted clears its picks and cut list. If it cannot be
  saved, it is not deleted; if it was closed but DRS did not delete it, its picks and cut list
  stay. A project of the same name opened from another project folder is left open. Projects
  not selected are never closed or changed.
- Companion forgets its own notes (selected transitions) for a deleted project only when it is
  sure they belong to that very project. Otherwise they stay, as a few unused lines in its
  settings: for example for notes saved before version 0.4.12 about a project not opened since.
- Afterwards the list is read again. Any project that was not deleted is named, with the reason.

**Delete** and **Open** act only on the project you saw in the list. Before changing anything,
Companion checks that DRS still gives that name the same creation date. If it does not (for
example DRS now shows another project folder of the same name, holding a project of the same
name), it says "Companion could not confirm that ... in DRS is the project that was listed" and
nothing is deleted or opened. Press **Projects** again.

If DRS gives no project dates, Companion refuses **Delete** and **Open** and says "DRS did not
give its projects' creation dates ...": delete or open the project in DRS instead. This was tried
only on DRS 21.2.1, which does give the dates.

Companion deletes nothing in these cases:
- DRS is rendering, building or exporting photos (**Projects** is off while Companion works)
- DRS's project folder changed since the list was shown (open **Projects** again)
- any selected project cannot be confirmed as the one listed (see above): none are deleted
- DRS's blank, never-saved Untitled Project is open and a saved project also called Untitled
  Project is selected: open another project in DRS first (the question says so)

A selected project that is no longer in the folder is named, and the others are deleted.

Blackmagic Cloud and shared network projects have not been checked.

## Color files and render presets
Companion comes with none chosen. Its menus list what DRS on your computer has. With nothing
chosen, the video's color file menu says **None (no color file)** and the other menus say **Not
chosen**; you can pick **Not chosen** again at any time. Two color files with the same name are
shown with their folder, so you can tell them apart. There are three:

- **Color file (LUT)** and **Render preset**, under **Color and export** in the Drone editor, for
  your video
- **Render preset for the still**, on the **Still photo** tab

Photos get no color file (from 0.4.18): see Photos.

![The Color and export menus in the Drone editor](pictures/color-and-export.png)

Your choices are remembered, including when another project is opened. The color file menu is
filled when Companion starts; after adding a color file to DRS, press **Refresh** to see it.
Check your first export before you rely on a color file or preset.

The video's color file is optional. With **None (no color file)**, no color file is applied, and
the timeline is built and, if you asked, rendered. If a color file you chose for video cannot be
found, its menu marks it **(not found)** and nothing is built until it is back, or you choose
another or **None (no color file)**.

The color file you choose goes on every clip of the new timeline, as chosen. Nothing checks that
it matches how the clips were shot (Companion does not detect log footage, and Resolve does not
check a clip's color profile either).

## Make a drone edit

![The Drone editor with a planned cut list](pictures/drone-editor.png)

1. Open DRS and a project. Companion connects by itself (or press **Refresh**). To start a new project, press
   **New project**, type a name (the box starts empty) and press **Create project** (the open project is saved first; the new project is saved
   straight away, so it is in the **Projects** list). A never-saved project that already has work in it is refused: save it in DRS under a name first.
2. Press **Import folder** and choose your footage (video and photo files). The folder box
   starts where you last picked a folder (or the nearest folder above it that still exists, else
   Downloads). If the folder has no video or photo files of its own, Companion looks in the
   folders inside it, up to 3 levels down (for example `DCIM\100MEDIA`), and says how many it
   found; hidden and system folders and links to other places are skipped. If those folders
   hold more than 500 files, nothing is imported: pick the folder that holds the clips. If the
   folder has still photos, Companion also puts them in a new photo album and lists them in the
   **Photos** tab, without importing them twice.
3. Select your clips, or press **Auto-pick top 2** (it ranks by resolution, 10-bit or log, and
   usable length; clips too short for the spare frames rank last). The Clips heading shows what
   you picked and its full length, such as "2 of 5 picked · 18 s". Each clip has a small picture
   from its middle, made by DRS. The pictures arrive a few at a time while Companion is not busy
   and DRS is not rendering (a button pressed meanwhile can wait a moment while DRS makes one);
   the first time DRS gives no picture for a clip, Companion stops asking, writes a line about it
   in the activity list, and that clip keeps a plain box. Every picture request is written in the
   activity list (clip, size, answer, time). **Refresh** asks again for the clips that have none.
   After about a minute of making pictures Companion stops asking until the clip list is next
   read (for example at **Refresh**).
4. Check the length (under **Timing**) and **Transitions for Plan cuts**. Under **Color and
   export**, choose a color file if you want one (it is optional), and a render preset if you will
   render. **Build and render** needs a render preset.
5. Choose **Automatic** or **Marked in Resolve**, then press **Plan cuts**. With **Automatic**,
   Companion reads each clip's motion; the bottom bar shows "Reading clip 1 of 2" with a
   percentage and about how long is left. Long videos can take several minutes. Press **Stop**
   in the bottom bar to stop: no new cuts are planned and your cut list stays as it was.
   Companion remembers what it read from each video, so planning the same unchanged videos
   again is quick ("Remembered 2 of 2 videos"); a video that was changed is read again. What it
   remembers is kept in `motion_memory.json` in the Companion folder, and trims itself: a video
   that is gone or changed while its drive is plugged in is forgotten, so is anything not used
   for 90 days, and it keeps at most 300 videos. Videos on network drives are only forgotten
   after 90 days. A reading that was stopped or failed is never kept.
6. In the cut list, move, trim or remove cuts, and set each one's transition under
   **This cut's transition**.
7. Press **Build timeline only** to look first, or **Build and render**.

Every build makes a new, uniquely named timeline. If a step fails, the activity log names the
new timeline and says it is incomplete, and nothing is rendered. Videos go to your export
folder. When the render ends, Companion opens DRS's Edit page with the new timeline current
(not while DRS is still rendering). A build is refused, with your picks and cuts kept, when the
project open in DRS is not the one the cuts were planned in, for example while DRS shows its
project list.

**How long the edit can be.** Under **Timing**, type **Total length (seconds)**: any whole number
from 1 to 3600 (one hour). It starts at 58. The bar above the cut list marks your target and is
drawn to the longer of the target and the cuts; from one minute up its times read like 1:30. If
the cuts add up to more than the target, Companion says so and the build buttons stay off until
you shorten or remove cuts, or raise the target.

**Footage at a fractional frame rate, such as 59.94 frames a second:** press **New project** in
Companion, import the clips, and build there before any timeline is made in that project.
Companion sets the frame rate only in a project it made that has no timeline yet. In any other
project at another rate it makes nothing and says so. Companion remembers the projects it made
even after you close and reopen it.

**A new or different project starts fresh.** This happens when you press **New project**, or when
Companion sees another project open while it is running (by itself, or at **Refresh**; the activity
log then says "Another project is open (...), so Companion started fresh"). It clears selected
clips, the cut list, Finishing switches and title, the **Also render** box, the photo list, the
Photos folder you chose and the Done bar. Timing, transitions and **Automatic** or **Marked in
Resolve** go back to their defaults; the selected transitions become that project's own (see
**Transitions**). The export folder, the color files and the render presets
stay. If DRS is still working, this waits for a later **Refresh**. Looking at another bin of the
same project keeps everything.

DRS's empty untitled project (`Untitled Project`, with no timeline), which DRS shows while it
starts, is not treated as a project: going to it or leaving it resets nothing. When a project
opens after it, Companion connects and reads the photo list again.

In the Drone editor:
- The left column holds **Clips**, **Timing**, **Transitions for Plan cuts**, **Color and
  export** and **Finishing**, with one scroll bar for the whole column. Open **Timing**,
  **Transitions for Plan cuts** or **Color and export** to change them.
- Click a cut to see it large (the picture is shown whole, not cropped). **Use earlier footage**
  and **Use later footage** slide it along its clip without changing its length.
- **Finishing** can add **Steadier shots**, **Automatic color balance** and an **Opening title**
  (type its words) to the new timeline.
- With a Finishing switch on, **Build and render** builds and finishes the timeline, then renders
  it. If a finishing step fails, nothing is rendered and the message says so.
- When it is done, the result lists each finishing step. "Automatic color balance: done (Resolve
  said yes; the app cannot read it back)" means DRS accepted it; Companion has no way to check
  the picture. If DRS turns it down at first, Companion asks again a few times, for all the
  clips together, and waits no more than 15 seconds in all however many clips there are. A clip
  DRS still turns down after that is reported as failed.
- If you changed the cut list by hand, **Plan cuts** asks first: OK replaces your list, Cancel
  keeps it.
- While DRS builds or renders, **Refresh**, **Close DRS**, **New project**, **Import folder**
  and the build buttons are off, so the project cannot be switched mid-render. They come back
  when it is done.

## Choose the parts yourself
In DRS, set In and Out on a clip. For several parts from one clip, add markers and give each
one a length. In Companion, select the clip, choose **Marked in Resolve** and press
**Plan cuts**. Every marker longer than one frame becomes a part; a clip with no such marker uses
its In and Out marks. The spare frames are still needed on both sides.

## Transitions
There are two controls.

**Transitions for Plan cuts** (left column) is a list to select from, used when you press **Plan cuts**:
Companion alternates the selected ones between the cuts. It holds 98 of DRS's built-in video
transitions, in the groups **Dissolve**, **Iris**, **Motion**, **Shape**, **Wipe** and **Fusion
Transitions**. None are selected at first; with none selected, **Plan cuts** makes straight cuts and
says so beside the button ("No transitions selected: cuts will be straight."), with **Choose
transitions** to open the list. Each project keeps its own selection, also after closing and starting
Companion again: going back to a project brings its selection back, and a project with none saved
starts with none. A long name ends in "..." on screen; point at it to read all of it. **Length
in frames** (**Shortest** and **Longest**) is under the list. Changing the selection does not change
a cut list already planned.

![The transition list](pictures/transitions.png)

**This cut's transition** (beside the large picture) sets the transition after the selected cut.
Its menu has **Straight cut** and every transition that works, selected or not, in A to Z order,
with the length in frames next to it. The last cut has none.

**Packs.** Install a transition pack in DRS, restart DRS, then press **Refresh**. Its
transitions appear under **More transitions (installed packs)**, grouped by pack, none selected at
first. One with the same name as a built-in is not listed twice; the activity log names it.

A transition DRS refuses during a build, built-in or pack, is hidden from the transition list, **Plan
cuts** and the per-cut choice (**This cut's transition**) until Companion is started again. The
activity log line says it "does not work". A cut already set to it still shows its name; choose
another for that cut. It stays selected for the next start.

## Still photo from a video
The **Still photo** tab holds only the **Still photo** card: it saves photos from the video.

![The Still photo tab](pictures/still-photo.png)

- **Photo from the video:** park the playhead on the frame, press **Export photo** (or **Grab
  still** to put it in DRS's Gallery). The photo is saved as a new file that never replaces
  another. The photo, and its extra render, go to the `Pictures` folder inside your export
  folder, made when first needed. If you chose a folder with **Browse** on the **Photos** tab,
  they go there instead. Videos still go to the export folder. The bar says "Saved the photo
  ..." and, with the extra render, also names the rendered file.
- **Also render with this render preset:** also renders that frame with the preset in **Render
  preset for the still**, from a new copy of your timeline that stays in the project. Your own
  timeline keeps its In and Out marks. Afterwards Companion asks DRS to set its render range back
  to the whole timeline, but no DRS call can read the range back to show it. With the box selected
  and no preset chosen, nothing is saved.
- If DRS will not go back to the Edit page after setting up that render, Companion does not
  switch back to your timeline (doing that on the Deliver page can change its marks) and renders
  nothing. The photo is saved; DRS is left showing Companion's copy. Open the Edit page, then
  open your timeline from the Media Pool.
- Once the extra render has started, Companion opens the Edit page and makes your own timeline
  current again. DRS shows the copy a moment after the start, so Companion also switches back
  while the render runs and once more when it ends. If that fails, the render goes on and
  Companion only warns; open your timeline from the Media Pool on the Edit page.
- When the extra render has finished and your timeline is current again, Companion removes its
  own finished job from DRS's render queue. The rendered file stays. A job that failed or was
  stopped stays in the queue so you can see it.

## Photos
The **Photos** tab exports the photos you select.

![The Photos tab](pictures/photos.png)

1. In DRS, open a project that has been saved under a name.
2. In Companion, open **Photos** and press **Import photos** (or use **Import folder**). The
   photos go into DRS, in a new album named `DRS Companion photos` with the date and time. When
   Companion connects or the project changes, the list fills from the newest such album of that
   project only (not from earlier ones), with nothing selected. If DRS stops and comes back,
   Companion reads the photo list again by itself, with nothing selected.
3. Select the photos to export (**Select all** and **Invert** help). None are selected at first. Click
   a photo to see it larger; it is shown whole. Each photo's picture is the small one stored
   inside the photo file (raw photos such as DNG hold one) and is read straight from the file;
   DRS is not asked, so big raw photos cannot overload DRS's graphics card. A photo with no such
   picture shows its name only. The box **Show the small picture stored in each photo file**
   under **Save as** switches the pictures off and on; the choice is remembered.
4. Under **Save as**, the folder is `Pictures` inside your export folder, made at export time. Press **Browse** to choose another.
5. Press **Export selected photos**. The number on the button is the number selected.

**Make the album only** makes a new album named `DRS Companion album` with the date and time,
holding the selected photos. It adds no color file and renders nothing. The button is off until a
photo is selected.

### What the export does
- Makes a new album named `DRS Companion export` with the date and time, holding only the selected
  photos. Every export makes a new one, and it stays in the project.
- Photos with the same name, such as `a.dng` and `a.tif` or two `a.jpg` from different folders,
  cannot share one album's render: DRS would write them to one file. Companion then makes one
  more album for each repeat of a name (the album's name ends " (2)", " (3)" and so on) and
  renders all the albums together. See the file names below.
- Saves the project.
- Puts no color file on any photo, of any type (from 0.4.18). Raw DNG photos export as Resolve
  shows them, without the DJI conversion (on the one DNG tried in real DRS the picture looked normal, not flat). A photo that already has a color
  file in DRS keeps it, is exported as it is, and is named in the result.
- Renders 16-bit PNG files at original size, named `<photo name> DRS <date> <time>.png`. For
  photos with the same name, the first gets that name, the second ends
  `<photo name> DRS <date> <time> (2).png`, the third ` (3).png`, so none replaces another.
  Companion sends these settings itself. It does not use your render presets, which DRS cannot
  load for an album.
- Afterwards, opens the Edit page first, then makes your timeline current again, so its In and
  Out marks stay as they were. If the Edit page will not open, Companion does not switch
  timelines and says so. In a project with no timeline there is nothing to go back to, so the
  export album stays current in DRS.

Your photo files on disk are not changed.

While it runs, the buttons are off; you can still click a photo to look at it. The percentage may
stay at 0 while DRS works.

**Done** appears only when DRS reports the job complete and every file passes: it is there, not
empty, a whole 16-bit PNG at the photo's size, written by this export, with no unexpected file
beside it from the same export. The activity log lists each file and its size. **Open folder**
shows them.

### Nothing is exported if
- no photo is selected, a folder you chose is missing, or the `Pictures` folder cannot be made
- the project has never been saved, or DRS is already rendering (if you did not start a render, an old job may be stuck in DRS after it was ended mid-render: open the Deliver page, delete the old job from the render queue, then try again)
- a selected photo belongs to another project than the one now open
- a selected photo is no longer in the Media Pool (Companion finds each photo by the id it read
  when it listed it, never by name). Press **Refresh** to list the photos again
- a file with one of the new names is already there, or (rare) two selected photos would still
  get the same file name

### Photo export messages

| You see | It means, and what to do |
| --- | --- |
| "Resolve has not answered for ... seconds" | A photo export step has had no answer for 45 seconds or more. Companion is still waiting and has stopped nothing. Look at DRS |
| "Resolve has not answered for 10 minutes" | The export has still not started. It may yet; if it does, Companion follows it. If it then fails, the reason appears in the Photos note. Look at DRS |
| "the app stopped the photo render in Resolve" | Nothing changed for 90 seconds, or the whole render passed 2 minutes plus 30 seconds per photo. Until the percent first moves (one very large photo can read 0% until it is done), both limits are 10 minutes instead. Companion told DRS to stop rendering. The message names the files that were good when it stopped; DRS may still finish one later, so check the folder. Restart DRS before the next export: after a stopped render it may start no new ones |
| "Render unknown: The render could not be checked" | Companion lost track of a render while DRS carried on. Wait; **Export selected photos** says "still rendering" until DRS has ended, then works again. Companion does not check the file DRS finishes, so look in the folder |
| "the render job reads Failed" (or Cancelled), or "no longer lists the render job" | DRS ended or dropped the job. The message names any good files |
| "Resolve says the job is complete, but not every file is good" | The message says which files are wrong and why |
| "Nothing was exported: ... The new album ... was left in the project" (or "The new albums ... were left") | It failed before rendering. The message gives the reason. If DRS is left on the Photo or Deliver page, open the Edit page |

Companion does not retry. Check DRS's render queue, then press **Export selected photos** again; it
uses a new album and new file names.

## Known limits
- Each photo export leaves its `DRS Companion export` album (or albums) in the project. Its
  render jobs are removed from DRS's render queue once the export has finished and your timeline
  is current again; the jobs of an export that failed, was stopped, or comes from before
  Companion was restarted stay.
- Two DRS project folders with the same name at different places look alike. **Delete** and
  **Open** check each project's creation date, but a copy made by exporting and importing a
  project that was never changed can carry the same date as the original. With projects of the
  same name in two folders, deleting one can also, in a rare case, forget the transitions
  selected for the other.
- If DRS gives no project creation dates, **Delete** and **Open** in the Projects list are
  refused; do them in DRS instead. Only DRS 21.2.1 was tried.
- "Render unknown" means Companion could not check a render (video, still or photo export). DRS
  may still finish it, and Companion does not check that file. Look in the folder and the render
  queue.
- After the extra still photo render, Companion asks DRS to set the render range back to the
  whole timeline but cannot read it back. Check the range on the Deliver page before your next
  render.
- A video render with no change for 20 minutes is reported but not stopped.
- Very large videos can make DRS itself fail while it makes the small pictures for Companion's
  clip list. It was seen once, on a computer with an 8 GB graphics card, with 6016 x 3384,
  59.94 frames-per-second, H.265 10-bit videos: DRS showed a graphics card error, those videos
  got no picture. DRS's own log showed the same error on an earlier day. Since 0.4.6, Companion
  stops asking at the first empty picture and **Refresh** asks again; photo pictures no longer
  come from DRS at all, which removed the crash seen with big raw photos (DRS was made to fail
  by asking it for pictures of 8184 x 6136 photos). Close DRS now ends a DRS that does not close.

## If something goes wrong

| You see | Do this |
| --- | --- |
| Disconnected | Open DRS, check External scripting is Local, press Try again |
| **Not responding** at the top, with "No answer for 45 seconds: DRS may be busy or stuck." | Look at DRS for an error box. Wait: the screen goes back by itself once DRS answers. A box offers two buttons: **End DRS** (it asks first; unsaved work in DRS is lost; Companion comes back by itself, then press **Launch DRS**) and **Close Companion** (Companion is force-closed and DRS is left as it is). The other buttons do nothing until then, except **Close Companion** in the top bar, which does the same as the one in the box |
| "DaVinci Resolve is waiting for a project to be opened: its project list is showing in the DRS window." | Open a project in DRS's project list. Companion minimizes its own window once so you can see DRS (bring it back any time; it stays), and carries on by itself once a project is open |
| "DaVinci Resolve is starting. Companion connects by itself once DRS is ready." | Wait. Companion does not contact DRS until it has finished starting (at most about 2 minutes), then connects by itself |
| "DaVinci Resolve is running but has not answered Companion for 3 minutes" | Check that External scripting is set to Local in DRS (Preferences > System > General), then press **Refresh** |
| "DaVinci Resolve has closed." | Press **Launch DRS** to open it again; Companion connects by itself. This also shows when DRS closes or ends while Companion was waiting for it to answer |
| "DaVinci Resolve is not open." | Press **Launch DRS**, or open DRS yourself; Companion connects by itself |
| "DRS Companion is already running." | Companion is already open: look for it on the taskbar. If you have just closed its window, wait a few seconds; if you closed it during a render, wait until the render ends. Then start it again. If DRS is stuck, wait half a minute and start Companion again: it then offers to close the stuck copy. If it keeps saying this, close DRS (if it does not close, end **DaVinci Resolve** in Task Manager), wait a few seconds, then start Companion again |
| A box: "DRS Companion is already open, but it has not answered for 25 seconds ..." | Press **Yes** to close that copy and start a new one (DRS is left as it is). Press **No** if DRS is only playing a timeline, then pause it |
| "DRS Companion is already open and is waiting for DRS, which is busy ..." | DRS may be playing a timeline or showing an error box. Pause DRS or answer its box; the open Companion then answers again. If it comes back once DRS is idle, close DRS, wait a few seconds, then start Companion again |
| A card **DRS may still be writing a video** | A hidden render copy of DRS from before may still be rendering. If the card has a **Launch DRS** button, press it again once the copy has finished; nothing happens by itself. Without that button, DRS is already open and Companion carries on by itself once the copy has finished. If it never finishes, press **End it anyway**, then **OK** |
| "Companion cannot end the hidden render copy of DRS from here." | Press **End DRS** if Companion shows it (it also ends DRS), or end **DaVinci Resolve** in Task Manager |
| "The hidden render copy of DRS could not be ended, so DRS was not started." | End **DaVinci Resolve** in Task Manager, then press **Launch DRS** |
| "Companion could not confirm that ... in DRS is the project that was listed" | Nothing was deleted or opened. Check which project folder DRS shows, press **Projects** again and select again. If it keeps saying this, open or delete the project in DRS |
| "DRS did not give its projects' creation dates ..." | Nothing was changed. Open or delete the project in DRS itself |
| "Companion is still starting" | Wait a moment; it contacts DRS by itself |
| "DaVinci Resolve stopped answering." | If DRS has closed, press **Launch DRS**. If it is still open, wait: Companion connects again by itself if DRS answers within 3 minutes. Otherwise press **Refresh** |
| "The app hit an error, so ... stopped. The details are in DRS_Companion.log." | Try again. If it happens again, read `DRS_Companion.log` in the Companion folder |
| Companion will not connect though DRS is open, or a render fails with "Failed to render background job" | A copy of DRS from earlier may still be running in the background. Restart Windows, then open DRS again |
| "Google Chrome was not found" or "Microsoft Edge was not found" | Install that browser from the address in the message, then start Companion again |
| "The chosen color file (LUT) ... cannot be found right now, so nothing was built." | Put the color file back and try again, or choose another or **None (no color file)** under **Color and export** |
| "Choose a render preset first." | Pick one under **Color and export**, then build again |
| "No render preset is chosen for the still photo" | Pick one on the **Still photo** tab, or clear **Also render with this render preset** |
| "The render preset ... is not in Resolve" | Pick another from the menu |
| A color file you added is not in the menu | Press **Refresh** |
| "Plan cuts was stopped; no new cuts were planned." | You pressed **Stop**. Your cut list is as it was; press **Plan cuts** again when you are ready |
| "More than 500 media files are in the folders inside ..." | Nothing was imported. Press **Import folder** again and pick the folder that holds the clips |
| "Companion could not keep what it read from the videos" | Planning still worked; the next **Plan cuts** reads the videos again. Check that the Companion folder can be written to |
| The project has never been saved | Save it in DRS under a name, then try again |
| "DaVinci Resolve is rendering. Companion does not close it while it renders; nothing was changed." | Wait for the render to finish, then press **Close DRS** again |
| "The open project could not be saved, so DRS was not closed." | Look at DRS, save the project there, then try again |
| "DRS did not agree to close." | Look at DRS, then press **Refresh** |
| "DRS has not closed after 60 seconds" or "DRS is still running after Companion asked it to close" | Answer any message DRS is showing, then press **Refresh** |
| "DaVinci Resolve did not close by itself, so Companion ended it." | Nothing: the project was saved before. Press **Launch DRS** to open DRS again |
| "DaVinci Resolve is busy (for example playing or loading) and is not answering Companion yet." | Wait, or pause playback in DRS. Companion connects again by itself once DRS is free |
| A card **DRS is busy** (and **DRS busy** at the top) while a timeline plays | DRS's window still answers Windows, so DRS is only busy. Wait, or pause playback in DRS: Companion comes back by itself within a few seconds. Only **Close Companion** is offered. If the card says **Companion is not answering** instead, use the buttons on it as described above |
| A card **DRS has crashed** (and **DRS crashed** at the top) | DRS's crash report window is open. Press **Ignore** or **Send** there: Companion comes back by itself, then press **Launch DRS**. Companion leaves that window open. Tried only with a look-alike window, not a real DRS crash |
| "DRS is still closing; wait until it has closed." | Wait, then try again |
| "DRS was opened again while Companion stayed open and is not answering it." | Close DRS and Companion, then start Companion and press **Launch DRS** |
| "DaVinci Resolve is not answering. Look at DRS for an error box, or a window that has closed." | Answer or close any box in DRS. Companion connects again by itself once DRS answers; if DRS has closed its window but still runs, end it and press **Launch DRS** |
| "Resolve did not open the ... page. DRS may be showing a message box or its project list" | Look in the DRS window, close the box or open your project, then try again |
| "Untitled Project is the name DRS gives a project that was never saved" | Type another name for the new project |
| "The project open in DRS is not the one these cuts were planned in" | Open that project in DRS, then build again; your picks and cuts are kept |
| "Use a whole number from 1 to 3600." | Type a total length in that range |
| "The cuts add up to ... s, over your ... s target." | Shorten or remove cuts, or raise the total length |
| A clip is too short | Use a longer clip, or lower the spare frames |
| The build buttons are off | Press Plan cuts, then fix any flagged cut. While DRS works they are off anyway |
| "Nothing was made: ... this project's timelines cannot be set to that rate" | Press New project in Companion, import the clips again and build there first |
| "Another project is open (...), so Companion started fresh" (activity log), or "The cut list was cleared: it was planned in the project ..." | A different project is open. Pick your clips and press Plan cuts |
| "Companion stopped with a problem" (message box) | Read `DRS_Companion.log` in the Companion folder |
| "You changed the cut list by hand" | Press OK to plan again and replace your list, or Cancel to keep it |
| "A photo album is current in Resolve, so its video render presets cannot be read now" | If a preset is chosen, nothing to do: Companion keeps it and checks it again before it renders. If none is chosen, open your timeline in DRS, press **Refresh**, then choose one |
| A transition is missing | Install its pack in DRS, restart DRS, press Refresh |
| Cuts are evenly spaced | Read the activity log for the reason. If ffmpeg is missing, run setup again, then start Companion again |
| A render "has shown no change for 20 minutes" | Companion has not stopped it. Look at DRS's render queue |
| "The photo export is still rendering" | Wait for it to finish. Once DRS has ended it, Companion notices at your next action |
| "Resolve still has a photo album ... in force" | Open the timeline named in the message in DRS, then try again |
| "Companion cannot be used with this DaVinci Resolve" | Install or open DaVinci Resolve Studio 21.2 or newer, then press **Try again** (Companion also notices by itself). If it says DRS may have crashed or not be answering, close DRS (if it will not close, end **DaVinci Resolve** in Task Manager), then press **Launch DRS** |
| "DRS's project folder changed since the list was shown" | Press **Projects** again and select again |
| "The project list has changed since it was shown" | Look at the list again and select again |
| "DRS's blank Untitled Project is open; open another project in DRS first" | Open another project in DRS first, then delete the saved Untitled Project |
| "... could not be closed, so it was not deleted" or "DRS did not delete ..." | Look at DRS for a message, press **Projects** and try again, or delete it in DRS |
| "Companion's finished render job ... stays in DRS's render queue" | Nothing needed. You can remove it in DRS's render queue |

## What Companion changes in your project
Your existing timelines are never changed. Each edit makes a new timeline. Companion does change
these in your project: rendering loads render settings; a new project saves the open one first, then saves itself;
**Close DRS** saves the open one before closing; building sets the frame rate of a project
Companion made, before its first timeline; **Import folder**, **Import photos** and **Make the
album only** add photo albums; and photo export adds an album (more than one when photos share a
name) and saves the project; it puts no color file on any photo. If its photo render stalls, Companion tells DRS to
stop rendering. Companion removes its own finished photo render jobs from DRS's render queue.
**Open** in the Projects list saves the open project first. **Delete** in the Projects list
deletes only the projects you selected and confirmed, with no backup copy.
