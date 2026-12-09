"""Finishing steps on the app's own new timeline.

Entry point::

    finish(adapter, timeline, options) -> FinishResult

``adapter`` is the app's ``ResolveAdapter``; ``finish`` is a Resolve job,
so it must run on the adapter's worker thread like every other job.
``timeline`` is the app's own new timeline (one the adapter made), as the
Resolve timeline object or its name (``BuildResult.timeline_name``); any
other timeline is refused with ``AdapterError`` and nothing is changed.
``options`` is a dict with the keys ``steady``, ``auto_color`` and ``title``
(missing keys mean off / none; unknown keys are refused with
``AdapterError``).

Returns a ``FinishResult`` (``drs_companion.logic.finishing``) whose
``steps`` is a list of ``StepResult`` (``name``, ``outcome``, ``detail``).
``outcome`` is ``"done"`` (read back and matched), ``"failed"``, or
``"unchecked"`` (Resolve said yes, not checked). A failed step does not stop
later steps.

Only clips this app added to its own timeline are changed.

The opening title is made on a new timeline of its own (the "card",
named "<timeline> title", same size and frame rate as the edit), because
``InsertFusionTitleIntoTimeline`` on a timeline with clips pushes the
picture and sound later (seen in 21.2.0.6). Its words are typed through
the documented Fusion calls (see ``_type_title``) and must read back before
the edit is touched; the card is then laid, picture only, on a new top
video track from the start, and every existing item is compared before and
after. The card stays in the project (nothing is deleted). Each call of
that route was seen working in a probe on 21.2.0.6; the app's own route is
not yet checked on real DRS.

Not tried on a real Resolve: whether ``ApplyAutoColor`` keeps the chosen
LUT. The title is never added twice to one timeline.
"""

from __future__ import annotations

from drs_companion.adapter import api_table as api
from drs_companion.adapter.resolve_adapter import (RATE_TOLERANCE,
                                                   AdapterError, _detail,
                                                   resolve_job)
from drs_companion.logic import finishing as plan
from drs_companion.logic import naming, timecode
from drs_companion.logic.clips import fps_text
from drs_companion.logic.finishing import (DONE, FAILED, UNCHECKED,
                                           FinishResult, StepResult)


def _items(timeline, kind):
    found = []
    for index in range(1, (timeline.GetTrackCount(kind) or 0) + 1):
        found.extend(timeline.GetItemListInTrack(kind, index) or [])
    return found


def _memory(adapter):
    """What earlier finishing runs added: title ids, and steps."""
    memory = getattr(adapter, "_finishing_memory", None)
    if memory is None:
        memory = {"extra": set(), "done": {}}
        adapter._finishing_memory = memory
    return memory


def _own_items(adapter, timeline, kind):
    """The app's own cut clips (never titles finishing added).

    Resolve 21.2.0.6 lists a transition as an item of its track; it has no
    media pool clip and refuses Stabilize and ApplyAutoColor, so only items
    with a clip count.
    """
    own = adapter.added_ids - _memory(adapter)["extra"]
    return [i for i in _items(timeline, kind) if i.GetUniqueId() in own
            and i.GetMediaPoolItem()]


def _add_extra(adapter, items):
    adapter._track_added(items)
    _memory(adapter)["extra"].update(i.GetUniqueId() for i in items)


# Seconds between the rounds of asking again; shared by every clip of the
# edit, so the whole step waits 15 s at most however many clips refuse.
AUTO_COLOR_WAITS = (1.0, 2.0, 3.0, 4.0, 5.0)


def _auto_color(adapter, timeline, opts):
    # Seen in 21.2.0.6: right after the build ApplyAutoColor answered False
    # on one of two fresh clips, and True when asked again a moment later;
    # once (seen on real DRS, 2026-11-30) it refused twice 1 s apart and said
    # yes a minute later. Every clip is asked once; the refused ones are
    # asked again together after 1, 2, 3, 4 and 5 s (15 s in all for the
    # whole edit). A clip still refusing after the last round is reported
    # as refused. ApplyAutoColor replaces an earlier automatic grade (.pyi),
    # so asking again adds nothing twice.
    items = _own_items(adapter, timeline, "video")
    answers = [bool(item.ApplyAutoColor()) for item in items]
    for wait in AUTO_COLOR_WAITS:
        refused = [n for n, said in enumerate(answers) if not said]
        if not refused:
            break
        adapter._sleep(wait)
        for n in refused:
            answers[n] = bool(items[n].ApplyAutoColor())
    return plan.all_said_yes(answers, "Automatic color on %d clip(s).",
                             "automatic color")


def _steady(adapter, timeline, opts):
    answers = [bool(i.Stabilize())
               for i in _own_items(adapter, timeline, "video")]
    return plan.all_said_yes(answers, "Stabilized %d clip(s).",
                             "stabilizing")


def _full_shape(timeline):
    """Every picture and sound item as (id, start, length, source start)."""
    found = _items(timeline, "video") + _items(timeline, "audio")
    return sorted((i.GetUniqueId(), i.GetStart(), i.GetDuration(),
                   i.GetSourceStartFrame()) for i in found)


def _back_to(adapter, project, timeline):
    """Make ``timeline`` current again (one retry); True when it is."""
    return adapter._make_current(project, timeline) or \
        adapter._make_current(project, timeline)


def _card_format(card, width, height, fps):
    """Give the empty card the target's size and rate; return a problem.

    The size is sent on its own. The rate is sent only when the card reads
    another one: a new timeline takes the project's rate, and Resolve
    21.2.0.6 takes a whole rate on a timeline but refuses a fractional one
    (even the one it already has). Judged by reading back.
    """
    card.SetSettings({"useCustomSettings": "1",
                      "timelineResolutionWidth": str(width),
                      "timelineResolutionHeight": str(height)})
    now = timecode.parse_fps((card.GetSettings() or {})
                             .get("timelineFrameRate"))
    if now is None or abs(now - fps) > RATE_TOLERANCE:
        card.SetSettings({"useCustomSettings": "1",
                          "timelineFrameRate": fps_text(fps)})
    back = card.GetSettings() or {}
    if str(back.get("timelineResolutionWidth")) != str(width) or \
            str(back.get("timelineResolutionHeight")) != str(height):
        return "its picture size reads back as %sx%s, not %sx%s" % (
            back.get("timelineResolutionWidth"),
            back.get("timelineResolutionHeight"), width, height)
    rate = timecode.parse_fps(back.get("timelineFrameRate"))
    if rate is None or abs(rate - fps) > RATE_TOLERANCE:
        return "its frame rate reads back as %s fps, not %s fps; Resolve " \
            "does not let a new timeline in this project take that rate" % (
                back.get("timelineFrameRate"), fps_text(fps))
    return ""


def _playhead_problem(card, fps):
    """Return a problem when the card's playhead reads as not at its start.

    The title is inserted at the playhead, and a new timeline starts there
    (seen in 21.2.0.6), so the playhead is not moved. Only a playhead that
    reads plainly elsewhere stops the title; an unreadable one does not.
    """
    try:
        now = timecode.timecode_to_frames(card.GetCurrentTimecode(), fps)
        start = timecode.timecode_to_frames(card.GetStartTimecode(), fps)
    except (ValueError, TypeError):
        return ""
    if now == start:
        return ""
    return "the playhead of the title's own timeline is not at its start " \
        "(%s, not %s), so the title would not start with the edit" % (
            card.GetCurrentTimecode(), card.GetStartTimecode())


def _make_card(adapter, project, card, words, width, height, fps):
    """Make the title on the card; return ((length, clip), problem)."""
    if not adapter._make_current(project, card):
        return None, "the title's own timeline could not be opened"
    problem = _card_format(card, width, height, fps)
    if problem:
        return None, "the title's own timeline could not be made the same " \
            "as the edit: %s" % problem
    problem = _playhead_problem(card, fps)
    if problem:
        return None, problem
    item = card.InsertFusionTitleIntoTimeline(plan.TITLE_NAME)
    if not item:
        return None, "Resolve refused to make the title"
    problem = _type_title(item, words)
    if problem:
        return None, "the words \"%s\" could not be set: %s" % (words,
                                                               problem)
    length = item.GetDuration()
    if isinstance(length, bool) or not isinstance(length, (int, float)) or \
            length <= 0 or int(length) != length:
        return None, "the title's length could not be read (%r)" % (length,)
    length = int(length)
    clip = card.GetMediaPoolItem()
    if not clip:
        return None, "Resolve gave no clip for the title's own timeline"
    return (length, clip), ""


def _title(adapter, timeline, opts):
    """Make the title on a new timeline (the card), then lay it over.

    Seen in 21.2.0.6: InsertFusionTitleIntoTimeline on a timeline with
    clips pushes the picture and sound later, so it is only used on the
    card. The card is laid on a new top video track (picture only) from
    the start; the words read back before the edit is touched, and every
    existing item is compared before and after.
    """
    words = opts["title"]
    name = timeline.GetName()
    project = adapter._project()
    settings = timeline.GetSettings() or {}
    width = settings.get("timelineResolutionWidth")
    height = settings.get("timelineResolutionHeight")
    fps = timecode.parse_fps(settings.get("timelineFrameRate"))
    if not width or not height or not fps:
        return FAILED, "The picture size or frame rate of %s could not be " \
            "read, so no title was added." % name
    start = timeline.GetStartFrame() or 0
    length = (timeline.GetEndFrame() or 0) - start
    if length <= 0:
        return FAILED, "The timeline is empty, so no title was added."
    shape = _full_shape(timeline)
    card_name = naming.unique_name("%s title" % name,
                                   adapter._timeline_names(project))
    card = project.GetMediaPool().CreateEmptyTimeline(card_name)
    if not card:
        _back_to(adapter, project, timeline)
        return FAILED, "Resolve did not make a timeline for the title, so " \
            "no title was added."
    adapter._own_timelines.add(card.GetUniqueId())
    left = "An extra timeline called \"%s\" was left in the project." \
        % card_name
    try:
        made, problem = _make_card(adapter, project, card, words, width,
                                   height, fps)
    finally:
        back = _back_to(adapter, project, timeline)
    if not back:
        return FAILED, "Resolve is still showing the title's timeline " \
            "\"%s\", not %s, so the title was not added. Open %s from the " \
            "Media Pool before going on. %s" % (card_name, name, name, left)
    if problem:
        return FAILED, "Opening title not added: %s. Nothing on %s was " \
            "changed. %s" % (problem, name, left)
    return _lay_card(adapter, project, timeline, made, shape, start, length,
                     words, card_name, left)


def _title_track(adapter, timeline):
    """Return the new top video track for the title (0 when not added).

    A title that failed while being laid leaves the empty track it added;
    a retry uses that track again instead of adding another.
    """
    tracks = _memory(adapter).setdefault("tracks", {})
    uid = timeline.GetUniqueId()
    count = timeline.GetTrackCount("video")
    if tracks.get(uid) == count and \
            not timeline.GetItemListInTrack("video", count):
        return count
    if not timeline.AddTrack("video"):
        return 0
    tracks[uid] = timeline.GetTrackCount("video")
    return tracks[uid]


def _lay_card(adapter, project, timeline, made, shape, start, length, words,
              card_name, left):
    """Lay the card over the start of ``timeline`` and read it back."""
    name = timeline.GetName()
    card_length, clip = made
    lay = min(card_length, length)
    before = {entry[0] for entry in shape}
    top = _title_track(adapter, timeline)
    if not top:
        return FAILED, "Resolve did not add a track for the title, so it " \
            "was not added. %s" % left
    if not adapter._make_current(project, timeline):
        return FAILED, "%s was not the timeline Resolve was showing, so " \
            "the title was not added. %s" % (name, left)
    placed = project.GetMediaPool().AppendToTimeline([{
        "mediaPoolItem": clip, "trackIndex": top, "recordFrame": start,
        "startFrame": 0, "endFrame": lay, "mediaType": 1}]) or []
    new = [i for i in _items(timeline, "video") + _items(timeline, "audio")
           if i.GetUniqueId() not in before]
    if new:
        _add_extra(adapter, new)
    if [s for s in _full_shape(timeline) if s[0] in before] != shape:
        # Never tried again on this timeline: it is no longer as built.
        _memory(adapter)["done"].setdefault(timeline.GetUniqueId(),
                                            set()).add("title")
        return FAILED, "Laying the title over %s changed its clips; check " \
            "%s in Resolve before using it. %s" % (name, name, left)
    if not placed or len(new) != 1:
        return FAILED, "Resolve did not lay the title over %s (%d new " \
            "item(s) appeared). %s" % (name, len(new), left)
    item = new[0]
    where = list(item.GetTrackTypeAndIndex() or [])
    if where != ["video", top] or item.GetStart() != start or \
            item.GetDuration() != lay:
        return FAILED, "The title laid over %s does not read back on the " \
            "new top track, from the start, %d frames long; check it in " \
            "Resolve. %s" % (name, lay, left)
    return DONE, "Opening title \"%s\" laid over the first %d frames of %s " \
        "(words and place read back). It is made on the extra timeline " \
        "\"%s\", which must stay in the project." % (words, lay, name,
                                                     card_name)


def _type_title(item, words):
    """Type ``words`` into the title's Text+ tool; return a problem or "".

    Only calls documented for 21.2 are used: TimelineItem.
    GetFusionCompByIndex (.pyi), then from Developer\\Fusion\\
    FusionToolReference.md: comp.FindTool("MediaOut1") (the MediaOut that
    renders to the Timeline), MediaOut.Input.GetConnectedOutput().GetTool()
    (the tool feeding it, a Text+ in the Text+ title) and SetInput /
    GetInput on "StyledText". A wrong ID fails silently there, so the words
    count only when they read back. Seen typed and read back on a title
    made on its own timeline in a probe on 21.2.0.6.
    """
    try:
        comp = item.GetFusionCompByIndex(1)
        if not comp:
            return "Resolve gave no Fusion comp for it"
        out = comp.FindTool(api.FUSION_MEDIA_OUT)
        if not out:
            return "its comp has no %s" % api.FUSION_MEDIA_OUT
        link = out.Input.GetConnectedOutput()
        tool = link.GetTool() if link else None
        if not tool:
            return "no tool feeds its %s" % api.FUSION_MEDIA_OUT
        tool.SetInput(api.FUSION_TEXT_INPUT, words)
        if tool.GetInput(api.FUSION_TEXT_INPUT) != words:
            return "the words did not read back from it"
    except (AttributeError, TypeError) as error:
        return "Resolve's Fusion scripting refused it (%s)" % error
    return ""


def _by_name(adapter, name):
    project = adapter._project()
    for index in range(1, (project.GetTimelineCount() or 0) + 1):
        found = project.GetTimelineByIndex(index)
        if found and found.GetName() == name:
            return found
    raise AdapterError("The timeline %s was not found; nothing was changed."
                       % name)


ONCE = ("title",)  # never added twice to a timeline

STEPS = {"auto_color": _auto_color, "steady": _steady, "title": _title}


@resolve_job
def finish(adapter, timeline, options):
    """Run the chosen finishing steps on the app's own new timeline."""
    try:
        opts = plan.clean_options(options)
    except ValueError as error:
        raise AdapterError("%s; nothing was changed." % error) from error
    if isinstance(timeline, str):
        timeline = _by_name(adapter, timeline)
    adapter._require_own(timeline)
    result = FinishResult()
    steps = plan.planned_steps(opts)
    if not steps:
        return result
    project = adapter._project()
    if "title" in steps:
        adapter._need_edit_page(project)  # the title makes a timeline
    if not adapter._make_current(project, timeline):
        raise AdapterError("Could not open the app's timeline in Resolve; "
                           "nothing was changed.")
    done = _memory(adapter)["done"].setdefault(timeline.GetUniqueId(), set())
    for name in steps:
        extra = len(_memory(adapter)["extra"])
        try:
            if name in ONCE and name in done:
                outcome, detail = FAILED, "Already added on an earlier " \
                    "run; not added again."
            else:
                outcome, detail = STEPS[name](adapter, timeline, opts)
        except AdapterError as error:
            outcome, detail = FAILED, str(error)
        except Exception as error:  # noqa: BLE001 - one step, not the rest
            if not adapter._still_answering():
                raise  # Resolve is gone: the job wrapper says so
            _detail("finishing, %s" % name, error)
            outcome, detail = FAILED, "The app hit an error (Resolve is " \
                "still connected); the details are in DRS_Companion.log."
        if name in ONCE and (outcome != FAILED or
                             len(_memory(adapter)["extra"]) > extra):
            done.add(name)
        result.steps.append(StepResult(name, outcome, detail))
        adapter._say("Finishing, %s: %s. %s" % (
            name.replace("_", " "), plan.OUTCOME_WORDS[outcome], detail),
            "warning" if outcome == FAILED else "info")
    return result
