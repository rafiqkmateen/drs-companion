"""A fake DaVinci Resolve for tests and picture runs.

It refuses any call, argument or dict key that the app's own API table
(``drs_companion.adapter.api_table``) does not list, so it works where
Blackmagic's ``.pyi`` is absent (for example on GitHub). Its behaviour is a
small model of Resolve: projects, a Media Pool, timelines, items,
transitions, LUTs and render jobs. Behaviour beyond the table (for example
the handle rule for transitions) is an assumption, not checked against
Resolve; checks on real DRS settle it.

Test hooks (lower-case, not part of Resolve's API):

* ``failures["Class.Method"] = value`` makes that call return ``value``
  (a callable gets the bound arguments);
* ``readback_override[type] = other`` makes a new transition read back as
  ``other`` (for the working check);
* ``importable`` is the set of file paths ImportMedia will accept;
* ``add_unsaved_project`` opens a never-saved project (SaveProject on it
  is refused, standing in for Resolve's blocking box); the project
  manager's ``folder``, ``close_then`` and ``delete_lags`` shape the
  Projects list calls (see FakeProjectManager);
* ``rendering_elsewhere`` and ``create_sets_current`` switch
  those behaviours; ``append_returns_audio`` makes ``AppendToTimeline``
  return the sound items too (21.2.0.6 returns only the video item);
* ``source_start_reads_low`` are the starts GetSourceStartFrame reads one
  low at a fractional clip rate, ``preset_formats`` maps a preset name to
  the file type it writes, ``deleted_jobs`` records DeleteRenderJob;
* ``photo_sizes`` gives an imported photo's "Resolution" by file name,
  ``photo_page_refuses`` the presets that do not load on the Photo page
  (nor without a current timeline); ``page`` is Resolve's page, moved to
  "deliver" by AddRenderJob, where new timelines are
  refused (all seen in 21.2.0.6);
* photo albums follow the crash-guard probe on 21.2.0.6 (2026-11-30):
  SetCurrentPhotoAlbum makes an album current; it stays current through
  every page change; only SetCurrentTimeline clears it (even for the
  timeline already current; ``album_sticks`` makes it stay, a hook for
  the refusal path). The Deliver page's preset list shows only the 8
  photo presets while it is in album mode, and that mode is decided when
  Deliver is entered (or at once by SetCurrentTimeline/SetCurrentPhotoAlbum
  on Deliver). SetRenderSettings with SelectAllFrames, MarkIn or MarkOut
  while an album is current CRASHES: ``crashed`` is set and every later
  call raises FakeResolveCrashed (seen 2026-11-30 0605). An album job
  writes one PNG per photo (``photo_writer(path, w, h)`` replaces the
  writer) on the read before it reads Complete, as the files appeared
  before Complete in the trial; StopRendering cancels running jobs;
* ``render_start_switches``: StartRendering makes the job's timeline
  current and shows the Deliver page; ``render_switch_late`` (on, as
  DRS does it a moment after the start) delays that to the next
  GetRenderJobStatus;
* ``calls`` records every call as ``(class, method, args)``;
* ``refusals`` records every refused call, so tests can check that an
  error they expected was not really a refusal in disguise.

The table, not the ``.pyi``, is what it checks against; the table is
compared with the ``.pyi`` only where Resolve is installed
(``tests/test_api_table.py``). Where the fake is kinder than Resolve may be
(unproven on real DRS): renders finish within three status
reads (writing their file, replacing one of the same name, as seen),
and ``AppendToTimeline`` places all or nothing.
(``SetRenderSettings`` is strict on purpose: it writes the render range
onto the current timeline's marks.)
``create_sets_current`` and ``fresh_wrappers`` switch the other two (a new
timeline made current; the same objects on
every read).
"""

from __future__ import annotations

import base64
import copy
import datetime
import functools
import itertools
import ntpath
import os
import re
import struct
import zlib

from drs_companion.adapter import api_table as api
from drs_companion.logic.luts import ALBUM_RENDER_PRESETS
from drs_companion.logic.cutlist import source_frames_for, timeline_frames_in
from drs_companion.logic.timecode import frames_to_timecode, parse_fps
from drs_companion.logic.transitions import BUILT_INS

# A 1 x 1 pixel PNG, used as every exported picture.
_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGA"
    "WjR9awAAAABJRU5ErkJggg==")
_ids = itertools.count(1)
_DATE_BASE = datetime.datetime(2026, 12, 1, 9, 0, 0)


TITLE_SECONDS = 5  # a Text+ title's length (125 frames at 25, 300 at 59.94)
_PHOTO_TYPES = (".dng", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".heic")
_VIDEO_FORMATS = ("mp4", "mov")


class FakeApiError(Exception):
    """Raised when code asks the fake for something the table lacks."""


def builtin_pairs(extra=()):
    """Return (name, category) of every shipped built-in, then ``extra``."""
    pairs = [(t.name, t.category) for t in BUILT_INS]
    return pairs + [p for p in extra if p not in pairs]


class FakeResolveCrashed(Exception):
    """Resolve crashed (marks sent with a photo album current)."""


def _png_chunk(kind, body):
    return struct.pack(">I", len(body)) + kind + body + \
        struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)


def write_photo_png(path, width, height, depth=16):
    """Write a small PNG whose header says ``width`` x ``height``, RGB.

    Only the header and the end marker are real; the picture data is a
    stand-in (a full 12288x6912 16-bit file is about 500 MB).
    """
    header = struct.pack(">IIBBBBB", int(width), int(height), int(depth), 2,
                         0, 0, 0)
    data = zlib.compress(b"\0" * 4096) + b"\0" * 2048
    with open(path, "wb") as handle:
        handle.write(b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", header) +
                     _png_chunk(b"IDAT", data) + _png_chunk(b"IEND", b""))


def _check_keys(typed, value, where):
    if not isinstance(value, dict):
        raise FakeApiError("%s expects a dict (%s)." % (where, typed))
    unknown = set(value) - set(api.KEYS[typed])
    if unknown:
        raise FakeApiError("%s: %s has no key(s) %s in the app's API table."
                           % (where, typed, sorted(unknown)))


def _bind(cls_name, method, args, kwargs):
    """Match arguments to the table's parameters, refusing anything else."""
    where = "%s.%s" % (cls_name, method)
    params = api.CALLS.get(cls_name, {}).get(method)
    if params is None:
        params = api.LIVE_SCRIPT_CALLS.get(cls_name, {}).get(method)
    if params is None:
        params = api.FUSION_CALLS.get(cls_name, {}).get(method)
    if params is None:
        params = api.DEPRECATED_CALLS.get(cls_name, {}).get(method)
    if params is None:
        raise FakeApiError("%s is not in the app's API table." % where)
    names = [p[0] for p in params]
    if len(args) > len(params):
        raise FakeApiError("%s takes at most %d argument(s)." %
                           (where, len(params)))
    bound = dict(zip(names, args))
    for key, value in kwargs.items():
        if key not in names:
            raise FakeApiError("%s has no parameter %r." % (where, key))
        if key in bound:
            raise FakeApiError("%s got %r twice." % (where, key))
        bound[key] = value
    for name, required in params:
        if required and name not in bound:
            raise FakeApiError("%s needs %r." % (where, name))
    for name, value in bound.items():
        typed = api.DICT_ARGS.get((cls_name, method, name))
        if typed is None or value is None:
            continue
        typed_name, is_list = typed
        if is_list:
            if not isinstance(value, list):
                raise FakeApiError("%s expects a list for %r." %
                                   (where, name))
            for item in value:
                _check_keys(typed_name, item, where)
        else:
            _check_keys(typed_name, value, where)
    return bound


def api_call(func):
    """Mark a fake method as a Resolve call: check, record, allow failure."""
    @functools.wraps(func)
    def wrapper(self, *args, **kwargs):
        world = self._world
        hold = getattr(world, "hold", None)
        if hold is not None:  # a hung DRS: no answer until it is set
            hold.wait()
        gone = getattr(world, "has_quit", False) or \
            getattr(world, "crashed", False)
        if gone and getattr(world, "dead_calls_are_none", False):
            # Real DRS after it died or quit: each method reads as None,
            # so calling it raises this TypeError (a test PC, 2026-12-04).
            raise TypeError("'NoneType' object is not callable")
        if getattr(world, "has_quit", False):
            raise FakeResolveCrashed("Resolve has quit; %s.%s got no "
                                     "answer." % (self._API, func.__name__))
        if getattr(world, "crashed", False):
            raise FakeResolveCrashed("Resolve has crashed; %s.%s got no "
                                     "answer." % (self._API, func.__name__))
        try:
            bound = _bind(self._API, func.__name__, args, kwargs)
        except FakeApiError as error:
            world.refusals.append(str(error))
            raise
        world.calls.append((self._API, func.__name__, tuple(args)))
        key = "%s.%s" % (self._API, func.__name__)
        if key in world.failures:
            value = world.failures[key]
            return value(self, **bound) if callable(value) else \
                copy.deepcopy(value)
        return func(self, **bound)
    return wrapper


class _Fake:
    """Base for fake Resolve objects; unknown calls raise FakeApiError."""

    _API = ""

    def __getattr__(self, name):
        """Refuse any attribute that is not a modelled Resolve call."""
        if name.startswith("_"):
            raise AttributeError(name)
        message = "%s.%s is not in the app's API table." % (self._API, name)
        world = self.__dict__.get("_world")
        if world is not None and "refusals" in world.__dict__:
            world.refusals.append(message)
        raise FakeApiError(message)


class FakeGalleryStill(_Fake):
    """A still grabbed into the Gallery."""

    _API = "GalleryStill"

    def __init__(self, world):
        """Belong to ``world``."""
        self._world = world


class FakeGraph(_Fake):
    """The colour node graph of one timeline item (one node)."""

    _API = "Graph"

    def __init__(self, world, project):
        """Start with no LUT set."""
        self._world = world
        self._project = project
        self._luts = {}

    @api_call
    def GetNumNodes(self):
        """Return 1: the fake graph has one node."""
        return 1

    @api_call
    def SetLUT(self, nodeIndex, lutPath):
        """Set a LUT Resolve knows (after RefreshLUTList) on node 1."""
        if nodeIndex != 1 or not self._project.luts_refreshed:
            return False
        wanted = str(lutPath).replace("/", "\\").casefold()
        for lut in self._world.luts:
            if lut.casefold() == wanted:
                self._luts[nodeIndex] = lut
                return True
        return False

    @api_call
    def GetLUT(self, nodeIndex):
        """Return the LUT path relative to the LUT folder, or ""."""
        return self._luts.get(nodeIndex, "")


class FakeFusionOutput(_Fake):
    """A tool's output, as ``input.GetConnectedOutput()`` returns it."""

    _API = "FusionOutput"

    def __init__(self, world, tool):
        """Belong to ``tool``."""
        self._world = world
        self._tool = tool

    @api_call
    def GetTool(self):
        """Return the tool this output belongs to."""
        return self._tool


class FakeFusionInput(_Fake):
    """A tool's input, reached as an attribute (``tool.Input``)."""

    _API = "FusionInput"

    def __init__(self, world, source):
        """Hold the tool connected to this input, or None."""
        self._world = world
        self._source = source

    @api_call
    def GetConnectedOutput(self):
        """Return the connected tool's output, or None."""
        if self._source is None:
            return None
        return FakeFusionOutput(self._world, self._source)


class FakeFusionTool(_Fake):
    """A Fusion tool: Text+ (``StyledText``) or a MediaOut (``Input``)."""

    _API = "FusionTool"

    def __init__(self, world, kind, inputs=None, source=None):
        """``inputs`` are its values; ``source`` feeds its ``Input``."""
        self._world = world
        self.kind = kind
        self.inputs = dict(inputs or {})
        self._source = source

    def __getattr__(self, name):
        """Image inputs are attributes, as in the Fusion reference."""
        if name == "Input" and self.kind == "MediaOut":
            return FakeFusionInput(self._world, self._source)
        return _Fake.__getattr__(self, name)

    @api_call
    def SetInput(self, id, value, frame=None):  # noqa: A002 (Fusion's name)
        """Set an input; a wrong ID changes nothing, as the reference says."""
        if id in self.inputs:
            self.inputs[id] = value
        return True

    @api_call
    def GetInput(self, id, frame=None):  # noqa: A002 (Fusion's name)
        """Return an input's value, or None for an ID the tool lacks."""
        return self.inputs.get(id)


class FakeFusionComp(_Fake):
    """A Fusion title's comp: a Text+ tool feeding ``MediaOut1``."""

    _API = "FusionComp"

    def __init__(self, world):
        """Make the two tools of an Edit page Text+ title."""
        self._world = world
        text = FakeFusionTool(world, "TextPlus",
                              {api.FUSION_TEXT_INPUT: "Custom Title"})
        self.tools = {api.FUSION_MEDIA_OUT: FakeFusionTool(
            world, "MediaOut", source=text), "_text": text}

    def text_tool(self):
        """Test helper: the Text+ tool (its name is not documented)."""
        return self.tools["_text"]

    @api_call
    def FindTool(self, name):
        """Return the tool of that name, or None."""
        if name.startswith("_"):
            return None
        return self.tools.get(name)


class FakeMediaPoolItem(_Fake):
    """A clip in the Media Pool."""

    _API = "MediaPoolItem"

    def __init__(self, world, properties, markers=None, mark_in_out=None):
        """Hold clip properties and marks; keys must be in the API table."""
        self._world = world
        _check_keys("ClipProperties", properties, "fixture clip properties")
        for info in (markers or {}).values():
            _check_keys("MarkerInfo", info, "fixture marker")
        _check_keys("MarkInOut", mark_in_out or {}, "fixture marks")
        for span in (mark_in_out or {}).values():
            _check_keys("MarkInOutRange", span, "fixture marks")
        self.properties = dict(properties)
        self.markers = dict(markers or {})
        self.mark_in_out = dict(mark_in_out or {})
        self.uid = "clip-%d" % next(_ids)
        self.photo_album = None  # set on a photo album clip (test hook)

    @property
    def frames(self):
        """Return the clip length in frames."""
        try:
            return int(self.properties.get("Frames") or 0)
        except ValueError:
            return 0

    @property
    def has_audio(self):
        """Return True when the clip type includes audio."""
        return "Audio" in str(self.properties.get("Type") or "")

    @property
    def fps(self):
        """Return the clip frame rate (25 when not set)."""
        return parse_fps(self.properties.get("FPS")) or 25.0

    def export_picture(self, frame_offset, options):
        """Test helper behind ExportFrame: a 1 x 1 PNG, file or text."""
        options = options or {}
        if not 0 <= int(frame_offset) < max(1, self.frames):
            return {"success": False, "error": "Frame offset out of range"}
        if options.get("outputType", "encodedString") == "file":
            path = options.get("filePath")
            if not path:
                return {"success": False, "error": "filePath is required"}
            with open(path, "xb") as handle:
                handle.write(_PNG)
            return {"success": True, "width": 1, "height": 1}
        picture = _PNG
        maker = getattr(self._world, "picture_maker", None)
        if maker:
            picture = maker(self, int(frame_offset),
                            options.get("maxDimension") or 64)
        return {"success": True,
                "data": base64.b64encode(picture).decode("ascii"),
                "width": 1, "height": 1}

    @api_call
    def GetName(self):
        """Return the clip name."""
        return str(self.properties.get("Clip Name") or "")

    @api_call
    def GetUniqueId(self):
        """Return the clip's unique id."""
        return self.uid

    @api_call
    def GetClipProperty(self, propertyName=None, options=None):
        """Return all clip properties, or one when named."""
        if propertyName is None:
            return dict(self.properties)
        return self.properties.get(propertyName, "")

    @api_call
    def GetMarkers(self):
        """Return the markers as frame -> marker info."""
        return copy.deepcopy(self.markers)

    @api_call
    def GetMarkInOut(self):
        """Return the In and Out marks."""
        return copy.deepcopy(self.mark_in_out)

    @api_call
    def AddMarker(self, frameId, color, name, note, duration,
                  customData=None):
        """Live-script call: add a marker (frame -> info)."""
        if frameId in self.markers or duration < 1:
            return False
        self.markers[frameId] = {"color": color, "name": name, "note": note,
                                 "duration": duration,
                                 "customData": customData or ""}
        return True

    @api_call
    def SetMarkInOut(self, markIn, markOut, markType=None):
        """Live-script call: set the In and Out marks."""
        span = {"in": markIn, "out": markOut}
        kinds = ["video", "audio"] if markType in (None, "all") else \
            [markType]
        for kind in kinds:
            self.mark_in_out[kind] = dict(span)
        return True

    @api_call
    def ExportFrame(self, frameOffset, exportFrameOptions=None):
        """Export the frame at ``frameOffset`` as a picture."""
        return self.export_picture(frameOffset, exportFrameOptions)


class FakeFolder(_Fake):
    """A Media Pool bin."""

    _API = "Folder"

    def __init__(self, world, name):
        """Start empty."""
        self._world = world
        self.name = name
        self.clips = []
        self.subfolders = []

    def add_clip(self, item):
        """Test hook: put a clip in this bin and return it."""
        self.clips.append(item)
        return item

    @api_call
    def GetName(self):
        """Return the bin name."""
        return self.name

    @api_call
    def GetClipList(self):
        """Return the clips in the bin."""
        return list(self.clips)

    @api_call
    def GetSubFolderList(self):
        """Return the bins inside this bin."""
        return list(self.subfolders)


class FakeTimelineItem(_Fake):
    """A clip or transition on a timeline track."""

    _API = "TimelineItem"

    def __init__(self, world, timeline, kind, clip=None, source_start=0,
                 source_end=0, record=0, track=1, properties=None):
        """Place an item; ``source_end`` is the last source frame used."""
        self._world = world
        self.timeline = timeline
        self.kind = kind
        self.clip = clip
        self.source_start = source_start
        self.source_end = source_end
        self.record = record
        self.track = track
        self.properties = dict(properties or {})
        self.linked = []
        self.graph = FakeGraph(world, timeline.project)
        self.comps = []  # Fusion comps (a Fusion title has one)
        self.uid = "item-%d" % next(_ids)

    @property
    def duration(self):
        """Return the length on the timeline in frames."""
        if self.kind == "transition":
            return int(self.properties.get("TransitionDuration") or 0)
        return timeline_frames_in(self.source_end - self.source_start + 1,
                                  self.clip.fps, self.timeline.fps)

    @api_call
    def GetName(self):
        """Return the clip name, or the transition type."""
        if self.kind == "transition":
            return str(self.properties.get("TransitionType"))
        return self.clip.GetName() if self.clip else ""

    @api_call
    def GetType(self):
        """Return "video", "audio" or "transition"."""
        return self.kind

    @api_call
    def GetUniqueId(self):
        """Return the item's unique id."""
        return self.uid

    @api_call
    def AddTransition(self, transitionOptions):
        """Add a known transition if the source has room for it."""
        options = transitionOptions
        name = options.get("type")
        category = options.get("category")
        position = options.get("position", "end")
        alignment = options.get("alignment", "center")
        duration = options.get("duration") or 12
        if self.kind == "transition" or not name or \
                position not in api.TRANSITION_POSITIONS or \
                alignment not in api.TRANSITION_ALIGNMENTS or \
                (category and category not in api.TRANSITION_CATEGORIES):
            return None
        known = [c for n, c in self._world.transitions if n == name]
        if not known or (category and category not in known):
            return None
        # Assumption: duration is in timeline frames and needs that much
        # unused source time on the item's side (half when centred).
        side = (int(duration) + 1) // 2 if alignment == "center" else \
            int(duration)
        side = source_frames_for(side, self.clip.fps, self.timeline.fps)
        room = self.source_start if position == "start" else \
            self.clip.frames - (self.source_end + 1)
        if room < side:
            return None
        override = self._world.readback_override.get(name, name)
        made = FakeTimelineItem(
            self._world, self.timeline, "transition", properties={
                "TransitionType": override,
                "TransitionCategory": category or known[0],
                "TransitionDuration": int(duration),
                "TransitionAlignment": alignment})
        self.timeline.transitions.append(made)
        return made

    @api_call
    def GetProperties(self):
        """Return the item's properties."""
        return dict(self.properties)

    @api_call
    def GetStart(self, subframePrecision=False):
        """Return the first timeline frame."""
        return self.record

    @api_call
    def GetEnd(self, subframePrecision=False):
        """Return the timeline frame after the last one."""
        return self.record + self.duration

    @api_call
    def GetDuration(self, subframePrecision=False):
        """Return the length in frames."""
        return self.duration

    @api_call
    def GetSourceStartFrame(self):
        """Return the first source frame used, as Resolve 21.2.0.6 reads it.

        Seen live: at a fractional clip rate (59.94) some starts read one
        low (asked 61 read 60, 121 read 120, 122 read 121, 154 read 153);
        ``source_start_reads_low`` holds those starts.
        """
        fps = self.clip.fps if self.clip else 25.0
        if abs(fps - round(fps)) > 1e-6 and \
                self.source_start in self._world.source_start_reads_low:
            return self.source_start - 1
        return self.source_start

    @api_call
    def GetSourceEndFrame(self):
        """Return start + length, as 21.2.0.6 usually did (unreliable).

        At the clip's end it held at the last frame (frames - 1).
        """
        end = self.source_end + 1
        if self.clip and end >= self.clip.frames:
            return self.clip.frames - 1
        return end

    @api_call
    def GetLeftOffset(self, subframePrecision=False):
        """Return the unused source before the item, in timeline frames.

        Seen live: floor(start x timeline fps / clip fps); exact at the
        same rate.
        """
        if not self.clip:
            return 0
        return timeline_frames_in(self.source_start, self.clip.fps,
                                  self.timeline.fps)

    @api_call
    def GetRightOffset(self, subframePrecision=False):
        """Return the unused source frames after the item."""
        if not self.clip:
            return 0
        return self.clip.frames - (self.source_end + 1)

    @api_call
    def GetMediaPoolItem(self):
        """Return the Media Pool clip behind the item."""
        return self.clip

    @api_call
    def GetNodeGraph(self, layerIdx=None):
        """Return the item's colour node graph."""
        return self.graph

    @api_call
    def GetLinkedItems(self):
        """Return the items linked to this one (video with its audio)."""
        return list(self.linked)

    @api_call
    def GetTrackTypeAndIndex(self):
        """Return [track type, track index]."""
        return [self.kind, self.track]

    @api_call
    def ApplyAutoColor(self):
        """Record automatic color on a clip (nothing to read back)."""
        self.properties["_auto_color"] = True
        return self.kind == "video"

    @api_call
    def Stabilize(self):
        """Record stabilizing on a video clip."""
        self.properties["_stabilized"] = True
        return self.kind == "video"

    @api_call
    def GetFusionCompByIndex(self, compIndex):
        """Return the item's Fusion comp (1-based), or None."""
        if not 1 <= compIndex <= len(self.comps):
            return None
        return self.comps[compIndex - 1]


class FakeTimeline(_Fake):
    """A timeline with video and audio tracks."""

    _API = "Timeline"
    START_FRAME = 90000  # 01:00:00:00 at 25 fps

    def __init__(self, world, project, name):
        """Start with one empty video and one empty audio track."""
        self._world = world
        self.project = project
        self.name = name
        self.uid = "timeline-%d" % next(_ids)
        self.tracks = {"video": [[]], "audio": [[]], "subtitle": []}
        self.locked = {}
        self.transitions = []
        self.settings = {"useCustomSettings": "0",
                         "timelineFrameRate": project.frame_rate,
                         "timelineResolutionWidth": "1920",
                         "timelineResolutionHeight": "1080"}
        self.current = self.START_FRAME
        self.mark_in_out = {}
        self.as_clip = FakeMediaPoolItem(world, {"Clip Name": name,
                                                 "Type": "Timeline"})

    def find(self, item):
        """Test helper: the stored item with the same id as ``item``."""
        for stored in self.all_items() + self.transitions:
            if stored.uid == item.uid:
                return stored
        return None

    def track_end(self, kind, index):
        """Test helper: the first free frame on a track."""
        items = self.tracks[kind][index - 1]
        return max([i.record + i.duration for i in items] +
                   [self.START_FRAME])

    @property
    def fps(self):
        """Return the timeline frame rate."""
        return parse_fps(self.settings["timelineFrameRate"]) or 25.0

    def all_items(self):
        """Test helper: every clip item on every track."""
        return [i for track in self.tracks["video"] + self.tracks["audio"]
                for i in track]

    @api_call
    def GetName(self):
        """Return the timeline name."""
        return self.name

    @api_call
    def GetUniqueId(self):
        """Return the timeline's unique id."""
        return self.uid

    @api_call
    def GetSettings(self):
        """Return the settings; the frame rate comes back as a number."""
        found = dict(self.settings)
        found["timelineFrameRate"] = self.fps
        return found

    @api_call
    def SetSettings(self, settings):
        """Change settings; others than useCustomSettings need it on.

        Seen in 21.2.0.6: a whole frame rate (25, 50, 60) is accepted; a
        fractional one (59.94, 29.97, 23.976) is refused (False) and the
        rate stays, even when the timeline already has that rate; the size
        in the same dict still reads back as sent. Assumption: the frame
        rate cannot change once clips are on it.
        """
        custom = settings.get("useCustomSettings",
                              self.settings["useCustomSettings"])
        others = [k for k in settings if k != "useCustomSettings"]
        if others and custom != "1":
            return False
        changes = dict(settings)
        if "timelineFrameRate" in changes:
            rate = parse_fps(changes.pop("timelineFrameRate"))
            if rate is None or abs(rate - round(rate)) > 1e-6:
                self.settings.update(changes)
                return False
            if self.all_items():
                return False
            changes["timelineFrameRate"] = float(round(rate))
        self.settings.update(changes)
        return True

    @api_call
    def GetStartFrame(self):
        """Return the first frame of the timeline."""
        return self.START_FRAME

    @api_call
    def GetEndFrame(self):
        """Return the frame after the last item."""
        ends = [i.record + i.duration for track in self.tracks["video"] +
                self.tracks["audio"] for i in track]
        return max(ends + [self.START_FRAME])

    @api_call
    def GetStartTimecode(self):
        """Return the start timecode."""
        return "01:00:00:00"

    @api_call
    def GetCurrentTimecode(self):
        """Return the playhead timecode."""
        return frames_to_timecode(self.current, 25)

    @api_call
    def GetTrackCount(self, trackType):
        """Return how many tracks of ``trackType`` there are."""
        return len(self.tracks.get(trackType, []))

    @api_call
    def GetItemListInTrack(self, trackType, index):
        """Return the items on one track, or None for no such track.

        Like a scripting bridge, each read hands back new wrapper objects
        for the same items (``fresh_wrappers``), so code must compare items
        by GetUniqueId, never by Python identity.
        """
        tracks = self.tracks.get(trackType, [])
        if not 1 <= index <= len(tracks):
            return None
        if self._world.fresh_wrappers:
            return [copy.copy(item) for item in tracks[index - 1]]
        return list(tracks[index - 1])

    @api_call
    def AddTrack(self, trackType, subTrackType=None):
        """Add an empty track."""
        if trackType not in self.tracks:
            return False
        self.tracks[trackType].append([])
        return True

    @api_call
    def DeleteClips(self, timelineItems, rippleDelete=False):
        """Remove items (clips or transitions); False if one was not here."""
        found = True
        for item in timelineItems:
            stored = self.find(item)
            if stored is None:
                found = False
            elif stored in self.transitions:
                self.transitions.remove(stored)
            else:
                for track in self.tracks["video"] + self.tracks["audio"]:
                    if stored in track:
                        track.remove(stored)
        return found

    @api_call
    def DuplicateTimeline(self, timelineName):
        """Copy this timeline (items and their grades) under a new name.

        Refused on the Deliver page like any new timeline (assumed from
        CreateEmptyTimeline, seen refused there in 21.2.0.6).
        """
        taken = {t.name for t in self.project.timelines}
        if not timelineName or timelineName in taken or \
                self._world.page == "deliver":
            return None
        twin = FakeTimeline(self._world, self.project, timelineName)
        twin.settings = dict(self.settings)
        twin.mark_in_out = copy.deepcopy(self.mark_in_out)
        twin.current = self.current
        for kind in ("video", "audio"):
            twin.tracks[kind] = []
            for track in self.tracks[kind]:
                copied = []
                for item in track:
                    new = FakeTimelineItem(
                        self._world, twin, item.kind, item.clip,
                        item.source_start, item.source_end, item.record,
                        item.track, item.properties)
                    new.graph._luts = dict(item.graph._luts)
                    copied.append(new)
                twin.tracks[kind].append(copied)
        self.project.timelines.append(twin)
        return twin

    @api_call
    def InsertFusionTitleIntoTimeline(self, titleName):
        """Insert a title on video track 1 at the playhead.

        Seen live: it lands on V1 and pushes every picture and sound item
        at or after the playhead later by its length (125 frames at 25 fps,
        300 at 59.94); with V1 locked it is refused. Assumption: the length
        is 5 seconds at the timeline's rate.
        """
        if titleName != "Text+" or self.locked.get(("video", 1)):
            return None
        frames = max(1, int(round(TITLE_SECONDS * self.fps)))
        for placed in self.all_items():
            if placed.record >= self.current:
                placed.record += frames
        clip = FakeMediaPoolItem(self._world, {"Clip Name": titleName,
                                               "Type": "Video",
                                               "Frames": str(frames),
                                               "FPS": self.fps})
        item = FakeTimelineItem(self._world, self, "video", clip, 0,
                                frames - 1, self.current, 1)
        item.comps.append(FakeFusionComp(self._world))
        self.tracks["video"][0].append(item)
        self.tracks["video"][0].sort(key=lambda i: i.record)
        return item

    @api_call
    def GetMarkInOut(self):
        """Return the timeline's In and Out marks."""
        return copy.deepcopy(self.mark_in_out)

    @api_call
    def GrabStill(self):
        """Grab a still into the Gallery."""
        return FakeGalleryStill(self._world)

    @api_call
    def ExportFrame(self, frameOffset, exportFrameOptions=None):
        """Export a frame of the timeline as a picture."""
        return self.as_clip.export_picture(0, exportFrameOptions)

    @api_call
    def GetMediaPoolItem(self):
        """Return the timeline as a Media Pool item (its length and rate)."""
        ends = [i.record + i.duration for i in self.all_items()]
        self.as_clip.properties["Frames"] = str(
            max(ends + [self.START_FRAME]) - self.START_FRAME)
        self.as_clip.properties["FPS"] = self.fps
        return self.as_clip


class FakePhotoAlbumItem(_Fake):
    """One photo in a photo album."""

    _API = "PhotoAlbumItem"

    def __init__(self, world, project, clip):
        """Show ``clip`` in the album."""
        self._world = world
        self._project = project
        self.clip = clip
        self.name = clip.properties.get("Clip Name", "photo")

    @api_call
    def GetName(self):
        """Return the photo's name."""
        return self.name

    @api_call
    def GetNodeGraph(self, layerIdx=None):
        """Return the photo's color graph, shared by every album.

        Per the manual (and seen in the trial) a photo's grade follows it
        into every album of the project.
        """
        graph = self.clip.__dict__.get("photo_graph")
        if graph is None:
            graph = FakeGraph(self._world, self._project)
            self.clip.photo_graph = graph
        return graph

    @api_call
    def GetMediaPoolItem(self):
        """Return the Media Pool photo this album item shows."""
        return self.clip

    @api_call
    def ExportFrame(self, exportFrameOptions=None):
        """Export the photo as a picture (file or encoded text)."""
        return self.clip.export_picture(0, exportFrameOptions)


class FakePhotoAlbum(_Fake):
    """A photo album made from Media Pool photos."""

    _API = "PhotoAlbum"

    def __init__(self, world, project, name, clips):
        """Hold one item per photo clip."""
        self._world = world
        self.name = name
        self.uid = "album-%d" % next(_ids)
        self.items = [FakePhotoAlbumItem(world, project, c) for c in clips]

    @api_call
    def GetName(self):
        """Return the album name."""
        return self.name

    @api_call
    def GetUniqueId(self):
        """Return the album's unique id."""
        return self.uid

    @api_call
    def GetPhotoList(self):
        """Return the photos in the album."""
        return list(self.items)


class FakeMediaPool(_Fake):
    """The Media Pool of one project."""

    _API = "MediaPool"

    def __init__(self, world, project):
        """Start with an empty master bin."""
        self._world = world
        self.project = project
        self.root = FakeFolder(world, "Master")
        self.current_folder = self.root

    @api_call
    def GetCurrentFolder(self):
        """Return the current bin."""
        return self.current_folder

    @api_call
    def GetRootFolder(self):
        """Return the master bin."""
        return self.root

    @api_call
    def CreateEmptyTimeline(self, name, timecode=None):
        """Make a timeline with a new name and make it current.

        Seen in 21.2.0.6: refused (None) on the Deliver page.
        """
        taken = {t.name for t in self.project.timelines}
        if not name or name in taken or self._world.page == "deliver":
            return None
        timeline = FakeTimeline(self._world, self.project, name)
        self.project.timelines.append(timeline)
        if self._world.create_sets_current:
            self.project.current_timeline = timeline
            self.project.preset_size = None
        return timeline

    @api_call
    def AppendToTimeline(self, clipInfos):
        """Add clip ranges to the current timeline (end frame excluded)."""
        timeline = self.project.current_timeline
        if timeline is None:
            return []
        made = []
        for info in clipInfos:
            group = self._append_one(timeline, info)
            if group is None:
                return []
            # Seen in 21.2.0.6: only the video item comes back; its sound
            # is reached with GetLinkedItems (``append_returns_audio`` gives
            # the older answer with both).
            video = [i for i in group if i.kind == "video"]
            made.extend(group if self._world.append_returns_audio or
                        not video else video)
        return made

    def _append_one(self, timeline, info):
        clip = info.get("mediaPoolItem")
        if not isinstance(clip, FakeMediaPoolItem):
            return None
        # Seen in 21.2.0.6: endFrame is excluded (start 37, end 94 places
        # 57 frames) and is not clamped to the clip length.
        start = int(info.get("startFrame", 0))
        end = int(info.get("endFrame", clip.frames)) - 1
        if not 0 <= start <= end:
            return None
        track = int(info.get("trackIndex", 1))
        if not 1 <= track <= len(timeline.tracks["video"]):
            return None
        kinds = {1: ["video"], 2: ["audio"]}.get(
            info.get("mediaType"),
            ["video", "audio"] if clip.has_audio else ["video"])
        group = []
        for kind in kinds:
            while len(timeline.tracks[kind]) < track:
                timeline.tracks[kind].append([])
            record = int(info.get("recordFrame",
                                  timeline.track_end(kind, track)))
            item = FakeTimelineItem(self._world, timeline, kind, clip,
                                    start, end, record, track)
            timeline.tracks[kind][track - 1].append(item)
            group.append(item)
        for item in group:
            item.linked = [other for other in group if other is not item]
        return group

    @api_call
    def ImportMedia(self, clipInfos):
        """Import files listed in the ``importable`` test hook.

        Seen in 21.2.0.6: a plain list of paths imports and returns the
        items; the dict form ``[{"FilePath": p}]`` returns nothing.
        """
        if not isinstance(clipInfos, list) or \
                any(not isinstance(p, str) for p in clipInfos):
            return []
        made = []
        for path in clipInfos:
            photo = ntpath.splitext(str(path))[1].lower() in _PHOTO_TYPES
            if path not in self._world.importable and not (
                    photo and self._world.import_any_photo):
                continue
            size = self._world.photo_sizes.get(
                ntpath.basename(path), "1920x1080")
            clip = FakeMediaPoolItem(self._world, {
                "Clip Name": ntpath.basename(path), "File Path": path,
                "Type": "Still" if photo else "Video",
                "Frames": "1" if photo else "250", "FPS": 25.0,
                "Resolution": size})
            self.current_folder.add_clip(clip)
            made.append(clip)
        return made

    @api_call
    def CreatePhotoAlbumFromPhotos(self, name, photos):
        """Make a photo album of ``photos``; None for an empty list.

        Seen in 21.2.0.6: the album also shows as an item of the current
        bin (Type "Photo Album"), and it is not made the current album.
        """
        if not name or not photos:
            return None
        album = FakePhotoAlbum(self._world, self.project, name, list(photos))
        self.project.photo_albums.append(album)
        item = FakeMediaPoolItem(self._world, {"Clip Name": name,
                                               "Type": "Photo Album"})
        item.photo_album = album
        self.current_folder.add_clip(item)
        return album


class FakeProject(_Fake):
    """An open Resolve project."""

    _API = "Project"

    def __init__(self, world, name, frame_rate=24.0):
        """Start with an empty Media Pool and no timelines.

        A project Resolve 21.2.0.6 makes reads 24.0 fps.
        """
        self._world = world
        self.name = name
        self.frame_rate = float(frame_rate)
        self.job_info = {}  # job id -> RenderJobInfo keys
        self.preset_size = None  # set by loading a different preset
        self.media_pool = FakeMediaPool(world, self)
        self.timelines = []
        self.current_timeline = None
        self.loaded_preset = None
        self.render_settings = {}
        self.jobs = {}
        self.luts_refreshed = False
        self.stills = []
        self.photo_albums = []
        self.current_album = None
        self.deliver_mode = "video"  # "photo": Deliver shows an album
        self.album_jobs = {}  # job id -> [(file name, (width, height))]
        self.job_timelines = {}  # job id -> the timeline it renders
        self.late_switch = None  # jobs whose timeline shows on a later read
        self.photo_render_settings = {}
        self.uid = "project-%d" % next(_ids)
        # What GetProjectAttributesInCurrentFolder gives as creationDate:
        # ISO 8601 to the second, as seen on 21.2.1.7 (each its own here).
        self.created = (_DATE_BASE + datetime.timedelta(
            seconds=next(_ids))).strftime("%Y-%m-%dT%H:%M:%S-05:00")
        # Its lastModifiedDate: moved by each save (SaveProject).
        self.modified = self.created

    @api_call
    def GetUniqueId(self):
        """Return the project's unique id."""
        return self.uid

    @api_call
    def GetCurrentPhotoAlbum(self):
        """Return the open photo album, or None."""
        return self.current_album

    @api_call
    def GetPhotoAlbumCount(self):
        """Return how many photo albums there are."""
        return len(self.photo_albums)

    @api_call
    def GetPhotoAlbumByIndex(self, idx):
        """Return a photo album by 1-based index, or None."""
        if 1 <= idx <= len(self.photo_albums):
            return self.photo_albums[idx - 1]
        return None

    @api_call
    def SetCurrentPhotoAlbum(self, photoAlbum):
        """Open a photo album this project holds."""
        if photoAlbum not in self.photo_albums:
            return False
        self.current_album = photoAlbum
        if self._world.page == "deliver":
            self.deliver_mode = "photo"
        return True

    def enter_deliver(self):
        """Test helper: Deliver decides its mode when it is entered."""
        self.deliver_mode = "photo" if self.current_album else "video"

    @api_call
    def SetPhotoRenderSettings(self, settings):
        """Keep photo render settings (the album must be open)."""
        if self.current_album is None:
            return False
        self.photo_render_settings.update(settings)
        return True

    @api_call
    def GetName(self):
        """Return the project name."""
        return self.name

    @api_call
    def GetMediaPool(self):
        """Return the Media Pool."""
        return self.media_pool

    @api_call
    def GetCurrentTimeline(self):
        """Return the current timeline, or None."""
        return self.current_timeline

    @api_call
    def SetCurrentTimeline(self, timeline):
        """Make one of this project's timelines current."""
        if timeline not in self.timelines:
            return False
        if timeline is not self.current_timeline:
            self.preset_size = None  # seen: size follows the new timeline
            out = self.render_settings.get("MarkOut")
            if self._world.page == "deliver":
                # Seen 2026-11-30: switching timelines on the Deliver page
                # changes the newly current timeline's marks. With a render
                # range set it got that range's Out mark (a probe); with
                # none ever sent, or all frames, a timeline with In and Out
                # marks lost its Out mark (another probe).
                ranged = out is not None and \
                    self.render_settings.get("SelectAllFrames") is False
                for kind in ("video", "audio"):
                    span = dict(timeline.mark_in_out.get(kind, {}))
                    if ranged:
                        span["out"] = out
                    elif "out" in span:
                        del span["out"]
                    else:
                        continue
                    timeline.mark_in_out[kind] = span
        self.current_timeline = timeline
        if not self._world.album_sticks:
            # Seen in the probe: this clears the album, even for the
            # timeline already current; on Deliver both signals flip.
            self.current_album = None
            if self._world.page == "deliver":
                self.deliver_mode = "video"
        return True

    @api_call
    def GetTimelineCount(self):
        """Return how many timelines there are."""
        return len(self.timelines)

    @api_call
    def GetTimelineByIndex(self, idx):
        """Return timeline ``idx`` (counting from 1), or None."""
        if not 1 <= idx <= len(self.timelines):
            return None
        return self.timelines[idx - 1]

    @api_call
    def GetRenderPresetList(self):
        """Return the render preset names (photo ones in album mode)."""
        if self.deliver_mode == "photo":
            return list(ALBUM_RENDER_PRESETS)
        return list(self._world.render_presets)

    @api_call
    def LoadRenderPreset(self, presetName):
        """Load a render preset that exists.

        Seen in 21.2.0.6: loading the preset that is already selected
        answers True but re-applies nothing, so the render size keeps
        following the current timeline (``preset_sizes`` holds a preset's
        own size). The photo presets in ``photo_page_refuses`` (PNG at the
        timeline's size) did not load on the Photo page, and are taken
        here only with a current timeline (seen loading on a new timeline
        sized to the photo). In album mode only the photo presets load.
        """
        if self.deliver_mode == "photo":
            return presetName in ALBUM_RENDER_PRESETS
        if presetName not in self._world.render_presets:
            return False
        if presetName in self._world.photo_page_refuses and (
                self._world.page == "photo" or self.current_timeline is None):
            return False
        if presetName != self.loaded_preset:
            self.preset_size = self._world.preset_sizes.get(presetName)
        self.loaded_preset = presetName
        return True

    def render_size(self):
        """Test helper: the size a job added now renders at."""
        if self.preset_size:
            return self.preset_size
        timeline = self.current_timeline
        if timeline is None:
            return None
        return (int(timeline.settings["timelineResolutionWidth"]),
                int(timeline.settings["timelineResolutionHeight"]))

    def preset_format(self):
        """Test helper: the file type the loaded preset writes."""
        name = self.loaded_preset or ""
        if name in self._world.preset_formats:
            return self._world.preset_formats[name]
        lowered = name.lower()
        return "tif" if "photo" in lowered or "still" in lowered else "mp4"

    def output_filename(self):
        """Test helper: the file name Resolve 21.2.0.6 would write.

        Seen live: a video preset writes CustomName + "_V1-0001.mp4" and
        ignores UseUniqueFilenames; the PNG photo preset wrote one frame
        as CustomName + "_00000000.png" (MarkIn at the timeline start).
        The form for other still presets is approximate.
        """
        custom = self.render_settings.get("CustomName") or "Timeline 1"
        kind = self.preset_format()
        if kind in _VIDEO_FORMATS:
            return "%s_V1-0001.%s" % (custom, kind)
        if kind == "png":
            return "%s_%08d.%s" % (custom, 0, kind)
        frame = self.render_settings.get("MarkIn") or 0
        return "V1-0001_%s_%08d.%s" % (custom, int(frame), kind)

    @api_call
    def SetRenderSettings(self, settings):
        """Store render settings.

        Seen in 21.2.0.6: ``ReplaceExistingFilesInPlace`` is refused (False,
        nothing stored) for mp4/mov presets; image presets accept it.
        Strict on purpose: a render range (MarkIn/MarkOut) is written onto
        the current timeline's own In/Out marks, as Resolve's Deliver page
        does, so tests catch any change to a timeline the app did not make.
        Marks with a photo album current crash Resolve (seen 2026-11-30).
        """
        if self.current_album is not None and \
                {"SelectAllFrames", "MarkIn", "MarkOut"} & set(settings):
            self._world.crashed = True
            raise FakeResolveCrashed(
                "Resolve crashed: SetRenderSettings with marks while the "
                "photo album %s was current." % self.current_album.name)
        if "ReplaceExistingFilesInPlace" in settings and \
                self.preset_format() in _VIDEO_FORMATS:
            return False
        self.render_settings.update(settings)
        timeline = self.current_timeline
        if timeline is not None and not settings.get("SelectAllFrames") and \
                ("MarkIn" in settings or "MarkOut" in settings):
            span = {"in": settings.get("MarkIn"),
                    "out": settings.get("MarkOut")}
            timeline.mark_in_out = {"video": dict(span), "audio": dict(span)}
        return True

    @api_call
    def AddRenderJob(self):
        """Add a render job for the current timeline; return its id.

        Seen in 21.2.0.6: adding a job moves Resolve to the Deliver page,
        and a job made after loading the photo preset reads PresetName
        "Custom" (its VideoFormat and VideoCodec show what was applied).
        """
        album = self.current_album if self.deliver_mode == "photo" else None
        if self.current_timeline is None and album is None:
            return ""
        job = "fake-job-%d" % next(_ids)
        self.jobs[job] = {"JobStatus": "Ready", "CompletionPercentage": 0}
        self._world.page = "deliver"
        if album is not None:
            self._album_job(job, album)
            return job
        self.job_timelines[job] = self.current_timeline
        self.job_info[job] = {
            "JobId": job,
            "TargetDir": self.render_settings.get("TargetDir", ""),
            "OutputFilename": self.output_filename(),
            "PresetName": "Custom",
            "VideoFormat": self.preset_format().upper(),
            "VideoCodec": "RGB 16 bits" if self.preset_format() == "png"
                          else "H.264"}
        size = self.render_size()
        if size:
            self.job_info[job]["FormatWidth"] = size[0]
            self.job_info[job]["FormatHeight"] = size[1]
        return job

    def _album_job(self, job, album):
        """Make an album job's info as Resolve 21.2.0.6 showed it.

        Seen on 21.2.1.7 (2026-12-07): photos of the same name but another
        file type (a.jpg, a.tif) in one album job get the same file name,
        so the last written replaces the others; so it is here.
        """
        settings = dict(self.photo_render_settings)
        png = settings.get("Format") == self._world.PHOTO_FORMAT_PNG
        kind, ext = ("PNG", "png") if png else ("JPEG", "jpg")
        custom = settings.get("CustomName") or "Photo"
        tag = "%{Source Name}"
        files = []
        for number, item in enumerate(album.items, start=1):
            stem = ntpath.splitext(item.name)[0]
            name = custom.replace(tag, stem) if tag in custom else \
                "%s - %08d" % (custom, number)
            text = str(item.clip.properties.get("Resolution") or "1x1")
            size = tuple(int(n) for n in text.split("x"))
            files.append(("%s.%s" % (name, ext), size))
        self.album_jobs[job] = files
        self.job_info[job] = {
            "JobId": job, "RenderJobName": "Job %d" % len(self.jobs),
            "TargetDir": settings.get("TargetDir") or
            self.render_settings.get("TargetDir", ""),
            "ExportAlpha": False, "OutputFilename": files[0][0]
            if files else "", "PresetName": "Custom",
            "PhotoAlbumName": album.name, "PhotoCount": len(files),
            "PhotoScaleMode": int(settings.get("ScaleMode") or 0),
            "PhotoResolution": 300, "PhotoResolutionUnit": 0,
            "PhotoFormat": kind}

    def _write_album_files(self, job):
        folder = self.job_info.get(job, {}).get("TargetDir")
        if not folder or not os.path.isdir(folder):
            return
        writer = self._world.photo_writer or write_photo_png
        for name, (width, height) in self.album_jobs[job]:
            writer(os.path.join(folder, name), width, height)

    @api_call
    def StopRendering(self):
        """Stop every running job (returns None, as seen in 21.2.0.6)."""
        for job, status in self.jobs.items():
            if status.get("JobStatus") in ("Ready for background render",
                                           "Rendering"):
                self.jobs[job] = {"JobStatus": "Background Render Cancelled",
                                  "CompletionPercentage": 0}

    @api_call
    def GetRenderJobList(self):
        """Return every render job with its id, folder and file name."""
        return [dict(self.job_info[j]) for j in self.jobs
                if j in self.job_info]

    @api_call
    def DeleteRenderJob(self, jobId):
        """Delete one render job that is not rendering."""
        status = self.jobs.get(jobId)
        if status is None or status.get("JobStatus") == "Rendering":
            return False
        del self.jobs[jobId]
        self.job_info.pop(jobId, None)
        self._world.deleted_jobs.append(jobId)
        return True

    @api_call
    def StartRendering(self, jobIds, isInteractiveMode=False):
        """Start the listed jobs; each status read moves them on.

        Seen in 21.2.0.6: "Ready for background render", "Rendering",
        then "Complete".
        """
        if not isinstance(jobIds, list) or not jobIds or \
                any(j not in self.jobs for j in jobIds):
            return False
        self._world.started_jobs.append(list(jobIds))
        for job in jobIds:
            self.jobs[job] = {"JobStatus": "Ready for background render",
                              "CompletionPercentage": 0}
        if self._world.render_start_switches:
            if self._world.render_switch_late:
                self.late_switch = list(jobIds)
            else:
                self._show_job_timeline(jobIds)
        return True

    def _show_job_timeline(self, jobIds):
        """As seen: a started render makes its job's timeline current.

        The switch is Resolve's own (the Deliver page shows the job's
        timeline), so no marks are moved by it.
        """
        for job in jobIds:
            timeline = self.job_timelines.get(job)
            if timeline is not None and timeline in self.timelines:
                self.current_timeline = timeline
                self._world.page = "deliver"

    def _finish_job(self, job):
        """Write the job's file, replacing one of the same name (as seen)."""
        info = self.job_info.get(job) or {}
        folder = info.get("TargetDir")
        name = info.get("OutputFilename")
        if folder and name and os.path.isdir(folder):
            with open(os.path.join(folder, name), "wb") as handle:
                handle.write(("rendered by %s" % job).encode("ascii"))

    @api_call
    def IsRenderingInProgress(self):
        """Return the ``rendering_elsewhere`` test hook."""
        return self._world.rendering_elsewhere

    @api_call
    def GetRenderJobStatus(self, jobId):
        """Return a job's status; a rendering job completes on the next ask."""
        if self.late_switch:  # the late switch of ``render_switch_late``
            late, self.late_switch = self.late_switch, None
            self._show_job_timeline(late)
        found = dict(self.jobs.get(jobId, {}))
        if jobId in self.album_jobs:
            # Seen: percent stays 0; the files appear before Complete.
            if found.get("JobStatus") == "Ready for background render":
                self.jobs[jobId] = {"JobStatus": "Rendering",
                                    "CompletionPercentage": 0,
                                    "EstimatedTimeRemainingInMs": 0}
            elif found.get("JobStatus") == "Rendering":
                self._write_album_files(jobId)
                self.jobs[jobId] = {"JobStatus": "Complete",
                                    "CompletionPercentage": 100}
            return found
        if found.get("JobStatus") == "Ready for background render":
            self.jobs[jobId] = {"JobStatus": "Rendering",
                                "CompletionPercentage": 40}
        elif found.get("JobStatus") == "Rendering":
            self.jobs[jobId] = {"JobStatus": "Complete",
                                "CompletionPercentage": 100}
            self._finish_job(jobId)
        return found

    @api_call
    def GetSetting(self, settingName=None):
        """Return one project setting (only the frame rate is modelled)."""
        if settingName is None:
            return self.GetSettings()
        if settingName == "timelineFrameRate":
            return self.frame_rate
        return ""

    @api_call
    def SetSetting(self, settingName, settingValue):
        """Set the project frame rate as Resolve 21.2.0.6 did.

        With no timelines any rate is taken (even after clips were
        imported). With timelines only a whole rate is taken, and existing
        timelines keep theirs. Other settings are not modelled (False).
        """
        if settingName != "timelineFrameRate":
            return False
        rate = parse_fps(settingValue)
        if rate is None:
            return False
        whole = abs(rate - round(rate)) < 1e-6
        if self.timelines and not whole:
            return False
        self.frame_rate = float(round(rate)) if whole else round(rate, 3)
        return True

    @api_call
    def RefreshLUTList(self):
        """Let Resolve know the LUT files."""
        self.luts_refreshed = True
        return True

    @api_call
    def GetSettings(self):
        """Return the project settings the app reads."""
        return {"timelineFrameRate": self.frame_rate,
                "timelineResolutionWidth": "1920",
                "timelineResolutionHeight": "1080"}

    @api_call
    def ExportCurrentFrameAsStill(self, filePath):
        """Write a still file; refuses to replace an existing file."""
        if self.current_timeline is None or not filePath or \
                os.path.exists(filePath):
            return False
        with open(filePath, "xb") as handle:
            handle.write(_PNG)
        self.stills.append(filePath)
        return True


class FakeProjectManager(_Fake):
    """The project manager: open, create and save projects."""

    _API = "ProjectManager"

    def __init__(self, world):
        """Start with no projects, in the top folder of the project list.

        Test hooks: ``folder`` is what GetCurrentFolder reads ("" at the
        top, as seen on 21.2.1.7); ``close_then`` is what is open after
        CloseProject ("untitled": a new blank never-saved "Untitled
        Project" with a new id, as seen; None: nothing); ``delete_lags``
        makes that many DeleteProject calls after a close answer False;
        ``closed_projects`` and ``deleted_projects`` record those calls.
        """
        self._world = world
        self.projects = {}
        self.current = None
        self.folder = ""
        self.close_then = "untitled"
        self.delete_lags = 0
        self._lags_left = 0
        self.closed_projects = []
        self.deleted_projects = []
        # A project made by CreateProject is not in DRS's list (or on
        # disk) until it is saved, and it is gone if left unsaved (seen on
        # 21.2.1.7, 2026-12-05). Holds that one project until it is saved.
        self.unsaved = {}
        # What GetCurrentProjectLibrary gives (None: no answer).
        self.library = {"ProjectLibraryType": "Local",
                        "ProjectLibraryName": "Local Database"}

    @api_call
    def GetCurrentProjectLibrary(self):
        """Return the project library in use (a copy), or None."""
        return dict(self.library) if self.library is not None else None

    @api_call
    def GetCurrentProject(self):
        """Return the open project, or None."""
        return self.current

    @api_call
    def GetCurrentFolder(self):
        """Return the name of the current folder of the project list."""
        return self.folder

    @api_call
    def LoadProject(self, projectName):
        """Open an existing project by name; None when it is not listed."""
        project = self.projects.get(projectName)
        if project is not None:
            self.current = project
            self.unsaved.clear()
        return project

    @api_call
    def CloseProject(self, project):
        """Close the open project (seen: no box, changes kept).

        As seen on 21.2.1.7, DRS then opens a new blank never-saved
        "Untitled Project" (see ``close_then``).
        """
        if project is None or project is not self.current:
            return False
        self.closed_projects.append(project.name)
        self.unsaved.clear()
        self._lags_left = self.delete_lags
        self.current = FakeProject(self._world, "Untitled Project") \
            if self.close_then == "untitled" else None
        return True

    @api_call
    def DeleteProject(self, projectName):
        """Delete a listed project that is not open (seen: False if open).

        False also for a name that is not listed (seen on 21.2.1.7).
        """
        project = self.projects.get(projectName)
        if project is None or project is self.current:
            return False
        if self._lags_left > 0:
            self._lags_left -= 1
            return False
        del self.projects[projectName]
        self.deleted_projects.append(projectName)
        return True

    @api_call
    def CreateProject(self, projectName, mediaLocationPath=None):
        """Create and open a project with a new name.

        DRS 21.2.1.7 refused "Untitled Project", its name for a project
        never saved (a test PC, 2026-12-04); numbered ones are assumed alike.
        The new project is listed only once SaveProject saves it.
        """
        if not projectName or projectName in self.projects or \
                projectName in self.unsaved or \
                re.fullmatch(r"Untitled Project( \d+)?", projectName):
            return None
        project = FakeProject(self._world, projectName)
        self.unsaved = {projectName: project}
        self.current = project
        return project

    @api_call
    def SaveProject(self):
        """Save the open project; a never-saved one is refused.

        On a never-saved project Resolve 21.2.0.6 opens its "Save Current
        Project" box and the call waits for a person, so the fake refuses.
        A blank "Untitled Project" whose name is listed (leftover entries
        share it) answered False there.
        """
        current = self.current
        if current is not None and current.name in self.unsaved and \
                self.unsaved[current.name] is current:
            # A named new project saves at once (probe, 2026-12-05).
            self.projects[current.name] = self.unsaved.pop(current.name)
            return True
        if current is not None and current not in self.projects.values():
            message = ("SaveProject on the never-saved project %s opens a "
                       "box in Resolve and blocks." % current.name)
            self._world.refusals.append(message)
            raise FakeApiError(message)
        if current is not None and \
                current.name.startswith("Untitled Project") and \
                not current.timelines and not current.photo_albums and \
                not current.media_pool.root.clips and \
                not current.media_pool.root.subfolders:
            return False
        if current is not None:  # its lastModifiedDate moves
            current.modified = (_DATE_BASE + datetime.timedelta(
                seconds=next(_ids))).strftime("%Y-%m-%dT%H:%M:%S-05:00")
        return current is not None

    @api_call
    def GetProjectListInCurrentFolder(self):
        """Return the project names."""
        return list(self.projects)

    @api_call
    def GetProjectAttributesInCurrentFolder(self):
        """Return {name: attributes} of the listed projects (21.2.1.7).

        As seen: the same names as the list, a never-saved project not in
        it, and each creationDate kept through save, rename and reopen.
        """
        return {name: {"lastModifiedDate": project.modified,
                       "creationDate": project.created, "notes": "",
                       "liveCollaborationMode": "single_user"}
                for name, project in self.projects.items()}


class FakeResolve(_Fake):
    """The Resolve application object."""

    _API = "Resolve"

    def __init__(self, render_presets=(), luts=(), effects=(),
                 transitions=None,
                 product="DaVinci Resolve Studio", version="21.2.0.6"):
        """Build a fake Resolve; ``luts`` are relative to the LUT folder.

        ``transitions`` are the (name, category) pairs AddTransition takes;
        by default every built-in the app ships (proven live).
        """
        self._world = self
        for effect in effects:
            _check_keys("EffectInfo", effect, "fixture effect")
        self.render_presets = list(render_presets)
        self.luts = list(luts)
        self.effects = [dict(e) for e in effects]
        self.transitions = list(builtin_pairs() if transitions is None
                                else transitions)
        self.product = product
        self.version = version
        self.page = "edit"
        self.calls = []
        self.refusals = []
        self.failures = {}
        self.readback_override = {}
        self.importable = set()
        self.import_any_photo = False
        self.started_jobs = []
        self.photo_sizes = {}  # file name -> "WxH" given on import
        self.photo_page_refuses = {"Sample Still"}
        self.fresh_wrappers = True
        self.rendering_elsewhere = False
        self.create_sets_current = True
        self.append_returns_audio = False
        self.picture_maker = None
        self.source_start_reads_low = {61, 121, 122, 154}
        self.preset_formats = {"Sample Still": "png"}
        self.preset_sizes = {"Sample Video": (5120, 2880)}
        self.deleted_jobs = []
        self.crashed = False
        # Real DRS faults seen on a test PC (2026-12-04): ``hold`` (an Event)
        # makes every call wait until it is set, as a hung DRS does;
        # ``dead_calls_are_none`` makes calls after a crash or quit raise
        # TypeError as real DRS's None methods do; ``page_blocked`` makes
        # OpenPage refuse, as while DRS shows an error box or its project
        # list.
        self.hold = None
        self.dead_calls_are_none = False
        self.page_blocked = False
        # DRS waiting for a project, its project list up (proven
        # 2026-12-04): GetCurrentPage returns None and pages are refused.
        self.project_list_open = False
        # Quit: its answer, an exception to raise instead, an Event it
        # waits on, and a test hook whose answers go in quit_seen_resolve.
        self.quit_result = True
        self.quit_raises = None
        self.quit_gate = None
        self.on_quit = None
        self.quit_seen_resolve = []
        self.has_quit = False
        self.album_sticks = False
        self.photo_writer = None
        # A started render makes its job's timeline current (seen in a
        # trial, 0.2-0.4 s after the start), so by default that shows only
        # at the next status read; ``render_switch_late = False`` shows it
        # inside the start.
        self.render_start_switches = True
        self.render_switch_late = True
        for number, name in enumerate(api.CONSTANTS, start=1):
            setattr(self, name, float(number))
        self.project_manager = FakeProjectManager(self)

    def add_project(self, name, frame_rate=25.0, open=True):
        """Test hook: add an existing (not app-made) project, returning it.

        It is opened unless ``open`` is False. Its rate defaults to 25
        fps; a project made with CreateProject reads 24.0, as in Resolve
        21.2.0.6.
        """
        project = FakeProject(self, name, frame_rate)
        self.project_manager.projects[name] = project
        if open:
            self.project_manager.current = project
        return project

    def add_unsaved_project(self, name="Untitled Project"):
        """Test hook: open a never-saved project, returning it.

        As in Resolve just after it starts, it is not in the project list.
        """
        project = FakeProject(self, name)
        self.project_manager.current = project
        return project

    @api_call
    def GetProjectManager(self):
        """Return the project manager."""
        return self.project_manager

    @api_call
    def OpenPage(self, pageName):
        """Switch to a page Resolve documents."""
        if pageName not in api.PAGES or self.page_blocked or \
                self.project_list_open:
            return False
        self.page = pageName
        project = self.project_manager.current
        if pageName == "deliver" and project is not None:
            project.enter_deliver()
        return True

    @api_call
    def GetCurrentPage(self):
        """Return the current page (None while the project list is up)."""
        return None if self.project_list_open else self.page

    @api_call
    def Quit(self):
        """Close Resolve; after that every call raises FakeResolveCrashed."""
        if self.on_quit is not None:
            self.quit_seen_resolve.append(self.on_quit())
        if self.quit_gate is not None:
            self.quit_gate.wait()
        if self.quit_raises is not None:
            self.has_quit = True
            raise self.quit_raises
        if self.quit_result is False:
            return False
        self.has_quit = True
        return self.quit_result

    @api_call
    def GetEffectsList(self, mediaType=None):
        """Return the effects list."""
        return copy.deepcopy(self.effects)

    @api_call
    def GetVersionString(self):
        """Return the version, e.g. 21.2.0.6."""
        return self.version

    @api_call
    def GetProductName(self):
        """Return the product name."""
        return self.product

    @api_call
    def IsStudio(self):
        """Return True for the Studio version."""
        return "Studio" in self.product


class FakeScriptModule:
    """Stands in for Resolve's DaVinciResolveScript module."""

    def __init__(self, resolve):
        """Return ``resolve`` from scriptapp, or None to act as closed."""
        self._resolve = resolve

    def scriptapp(self, name):
        """Return the fake Resolve for "Resolve", else None."""
        return self._resolve if name == "Resolve" else None


FAKE_CLASSES = {
    "Resolve": FakeResolve,
    "ProjectManager": FakeProjectManager,
    "Project": FakeProject,
    "MediaPool": FakeMediaPool,
    "Folder": FakeFolder,
    "MediaPoolItem": FakeMediaPoolItem,
    "Timeline": FakeTimeline,
    "TimelineItem": FakeTimelineItem,
    "Graph": FakeGraph,
    "GalleryStill": FakeGalleryStill,
    "PhotoAlbum": FakePhotoAlbum,
    "PhotoAlbumItem": FakePhotoAlbumItem,
}

FAKE_FUSION_CLASSES = {
    "FusionComp": FakeFusionComp,
    "FusionTool": FakeFusionTool,
    "FusionInput": FakeFusionInput,
    "FusionOutput": FakeFusionOutput,
}
