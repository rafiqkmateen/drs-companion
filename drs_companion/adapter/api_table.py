"""The DaVinci Resolve scripting calls this app uses, and nothing else.

Written by hand from Resolve 21.2's ``DaVinciResolveScript.pyi`` (Blackmagic's
file is never copied into this project). Each call lists its parameters in
order as ``(name, required)``. ``tests/test_api_table.py`` compares this table
with the installed ``.pyi`` whenever Resolve is installed, and the fake Resolve
in ``drs_companion.testing`` refuses any call or argument not listed here.
"""

REQ = True   # required parameter
OPT = False  # optional parameter (has a default)

CALLS = {
    "Resolve": {
        "GetProjectManager": (),
        "OpenPage": (("pageName", REQ),),
        "GetCurrentPage": (),
        "GetEffectsList": (("mediaType", OPT),),
        "GetVersionString": (),
        "GetProductName": (),
        "IsStudio": (),
        # Close DRS: only in close_resolve, after the project is saved.
        "Quit": (),
    },
    "ProjectManager": {
        "GetCurrentProject": (),
        "CreateProject": (("projectName", REQ), ("mediaLocationPath", OPT)),
        "SaveProject": (),
        "GetProjectListInCurrentFolder": (),
        # The Projects list: the folder's name, open a listed project, and
        # delete one (closed first only when it is the open one ticked).
        "GetCurrentFolder": (),
        "LoadProject": (("projectName", REQ),),
        "CloseProject": (("project", REQ),),
        "DeleteProject": (("projectName", REQ),),
        # 0.4.12: each listed project's creationDate, so Delete and Open
        # act only on the project that was listed (read only; seen on
        # 21.2.1.7: to the second, kept through save, rename and reopen).
        "GetProjectAttributesInCurrentFolder": (),
        # 0.4.16: the project library, read at listing and again before
        # Delete and Open (read only).
        "GetCurrentProjectLibrary": (),
    },
    "Project": {
        "GetName": (),
        "GetMediaPool": (),
        "GetCurrentTimeline": (),
        "SetCurrentTimeline": (("timeline", REQ),),
        "GetTimelineCount": (),
        "GetTimelineByIndex": (("idx", REQ),),
        "GetRenderPresetList": (),
        "LoadRenderPreset": (("presetName", REQ),),
        "SetRenderSettings": (("settings", REQ),),
        "AddRenderJob": (),
        "StartRendering": (("jobIds", REQ), ("isInteractiveMode", OPT)),
        "StopRendering": (),
        "IsRenderingInProgress": (),
        "GetRenderJobStatus": (("jobId", REQ),),
        "GetRenderJobList": (),
        "DeleteRenderJob": (("jobId", REQ),),
        "RefreshLUTList": (),
        "GetSettings": (),
        "ExportCurrentFrameAsStill": (("filePath", REQ),),
        "GetPhotoAlbumCount": (),
        "GetPhotoAlbumByIndex": (("idx", REQ),),
        "SetCurrentPhotoAlbum": (("photoAlbum", REQ),),
        "SetPhotoRenderSettings": (("settings", REQ),),
        "GetUniqueId": (),
        "GetCurrentPhotoAlbum": (),
    },
    "MediaPool": {
        "GetCurrentFolder": (),
        "GetRootFolder": (),
        "CreateEmptyTimeline": (("name", REQ), ("timecode", OPT)),
        "AppendToTimeline": (("clipInfos", REQ),),
        "ImportMedia": (("clipInfos", REQ),),
        "CreatePhotoAlbumFromPhotos": (("name", REQ), ("photos", REQ)),
    },
    "Folder": {
        "GetName": (),
        "GetClipList": (),
        "GetSubFolderList": (),
    },
    "MediaPoolItem": {
        "GetName": (),
        "GetUniqueId": (),
        "GetClipProperty": (("propertyName", OPT), ("options", OPT)),
        "GetMarkers": (),
        "GetMarkInOut": (),
        "ExportFrame": (("frameOffset", REQ), ("exportFrameOptions", OPT)),
    },
    "Timeline": {
        "GetName": (),
        "GetUniqueId": (),
        "GetSettings": (),
        "SetSettings": (("settings", REQ),),
        "GetStartFrame": (),
        "GetEndFrame": (),
        "GetStartTimecode": (),
        "GetCurrentTimecode": (),
        "GetTrackCount": (("trackType", REQ),),
        "GetItemListInTrack": (("trackType", REQ), ("index", REQ)),
        "AddTrack": (("trackType", REQ), ("subTrackType", OPT)),
        "DeleteClips": (("timelineItems", REQ), ("rippleDelete", OPT)),
        "GrabStill": (),
        "ExportFrame": (("frameOffset", REQ), ("exportFrameOptions", OPT)),
        "GetMediaPoolItem": (),
        "DuplicateTimeline": (("timelineName", REQ),),
        "GetMarkInOut": (),
        "InsertFusionTitleIntoTimeline": (("titleName", REQ),),
    },
    "TimelineItem": {
        "GetName": (),
        "GetType": (),
        "GetUniqueId": (),
        "AddTransition": (("transitionOptions", REQ),),
        "GetProperties": (),
        "GetStart": (("subframePrecision", OPT),),
        "GetEnd": (("subframePrecision", OPT),),
        "GetDuration": (("subframePrecision", OPT),),
        "GetSourceStartFrame": (),
        "GetSourceEndFrame": (),
        "GetLeftOffset": (("subframePrecision", OPT),),
        "GetRightOffset": (("subframePrecision", OPT),),
        "GetMediaPoolItem": (),
        "GetNodeGraph": (("layerIdx", OPT),),
        "GetLinkedItems": (),
        "GetTrackTypeAndIndex": (),
        "ApplyAutoColor": (),
        "Stabilize": (),
        "GetFusionCompByIndex": (("compIndex", REQ),),
    },
    "Graph": {
        "GetNumNodes": (),
        "SetLUT": (("nodeIndex", REQ), ("lutPath", REQ)),
        "GetLUT": (("nodeIndex", REQ),),
    },
    "GalleryStill": {},
    "PhotoAlbum": {
        "GetName": (),
        "GetUniqueId": (),
        "GetPhotoList": (),
    },
    "PhotoAlbumItem": {
        "GetName": (),
        "GetMediaPoolItem": (),
        "ExportFrame": (("exportFrameOptions", OPT),),
        "GetNodeGraph": (("layerIdx", OPT),),
    },
}

# Fusion scripting calls, written by hand from Resolve 21.2's
# Developer\Fusion\FusionToolReference.md ("Conventions": FindTool, SetInput,
# GetInput, Input.GetConnectedOutput().GetTool()). The .pyi leaves FusionComp
# empty, so these are not compared with it. ``Input`` is an input reached as
# an attribute of a tool (the reference's ``tool.Input``), not a call.
FUSION_CALLS = {
    "FusionComp": {
        "FindTool": (("name", REQ),),
    },
    "FusionTool": {
        "SetInput": (("id", REQ), ("value", REQ), ("frame", OPT)),
        "GetInput": (("id", REQ), ("frame", OPT)),
    },
    "FusionInput": {
        "GetConnectedOutput": (),
    },
    "FusionOutput": {
        "GetTool": (),
    },
}
FUSION_MEDIA_OUT = "MediaOut1"   # the MediaOut that renders to the Timeline
FUSION_TEXT_INPUT = "StyledText"  # Text+ "Styled Text" control ID

# Calls used only by a check on real DRS (kept apart from this project) to
# set up its own throwaway project. The app itself never uses them.
LIVE_SCRIPT_CALLS = {
    "MediaPoolItem": {
        "AddMarker": (("frameId", REQ), ("color", REQ), ("name", REQ),
                      ("note", REQ), ("duration", REQ), ("customData", OPT)),
        "SetMarkInOut": (("markIn", REQ), ("markOut", REQ),
                         ("markType", OPT)),
    },
}

# Calls the README lists as deprecated and the .pyi leaves out, used only
# where Resolve 21.2.0.6 was seen to need them (so not compared with the
# .pyi): GetSetting/SetSetting for the one project setting
# "timelineFrameRate", only on a project this app made (the drone build).
# ``MediaPool.ImportMedia`` also takes the README's deprecated plain list
# of paths: the dict form returned nothing in 21.2.0.6, so it has no
# DICT_ARGS entry.
DEPRECATED_CALLS = {
    "Project": {
        "GetSetting": (("settingName", OPT),),
        "SetSetting": (("settingName", REQ), ("settingValue", REQ)),
    },
}

# Dict arguments: (class, method, parameter) -> (TypedDict name, is a list).
DICT_ARGS = {
    ("Project", "SetRenderSettings", "settings"): ("RenderSettings", False),
    ("MediaPool", "AppendToTimeline", "clipInfos"): ("AppendClipInfo", True),
    ("MediaPoolItem", "ExportFrame", "exportFrameOptions"):
        ("ExportFrameOptions", False),
    ("Timeline", "SetSettings", "settings"): ("TimelineSettings", False),
    ("Timeline", "ExportFrame", "exportFrameOptions"):
        ("ExportFrameOptions", False),
    ("TimelineItem", "AddTransition", "transitionOptions"):
        ("TransitionOptions", False),
    ("Project", "SetPhotoRenderSettings", "settings"):
        ("PhotoRenderSettings", False),
    ("PhotoAlbumItem", "ExportFrame", "exportFrameOptions"):
        ("ExportFrameOptions", False),
}

# Dict keys the app sends or reads, by TypedDict name in the .pyi.
KEYS = {
    # Sent to Resolve.
    "RenderSettings": ("SelectAllFrames", "MarkIn", "MarkOut", "TargetDir",
                       "CustomName", "UseUniqueFilenames",
                       "ReplaceExistingFilesInPlace"),
    "AppendClipInfo": ("mediaPoolItem", "startFrame", "endFrame", "mediaType",
                       "trackIndex", "recordFrame"),
    "ExportFrameOptions": ("outputType", "encodedImageFormat", "filePath",
                           "maxDimension", "quality"),
    "TimelineSettings": ("useCustomSettings", "timelineResolutionWidth",
                         "timelineResolutionHeight", "timelineFrameRate"),
    "PhotoRenderSettings": ("TargetDir", "CustomName", "UsePhotoAlbumName",
                            "Format", "BitDepth", "ScaleMode"),
    "TransitionOptions": ("type", "category", "position", "alignment",
                          "duration"),
    # Read from Resolve.
    "ClipProperties": ("Clip Name", "File Name", "File Path", "Resolution",
                       "FPS", "Video Codec", "Bit Depth", "Frames", "Duration",
                       "Type", "Input Gamma", "Input Color Space", "Start TC",
                       "Drop frame"),
    "MarkerInfo": ("color", "duration", "note", "name", "customData"),
    "MarkInOut": ("video", "audio"),
    "MarkInOutRange": ("in", "out"),
    "ExportFrameResult": ("success", "error", "data", "width", "height"),
    "RenderJobStatus": ("JobStatus", "CompletionPercentage",
                        "EstimatedTimeRemainingInMs", "Error"),
    "EffectInfo": ("category", "id", "name"),
    "TimelineItemProperties": ("TransitionType", "TransitionCategory",
                               "TransitionDuration", "TransitionAlignment"),
    "ProjectSettings": ("timelineFrameRate", "timelineResolutionWidth",
                        "timelineResolutionHeight"),
    "ProjectAttributes": ("creationDate", "lastModifiedDate"),
    "ProjectLibraryInfo": ("ProjectLibraryType", "ProjectLibraryName",
                           "IpAddress"),
    "RenderJobInfo": ("JobId", "TargetDir", "OutputFilename", "FormatWidth",
                      "FormatHeight", "PresetName", "VideoFormat",
                      "VideoCodec"),
}

# Keys a photo album render job showed in GetRenderJobList on Resolve
# 21.2.0.6 that the .pyi's RenderJobInfo does not list (so they are kept
# apart from KEYS, which is compared with the .pyi).
ALBUM_JOB_KEYS = ("PhotoAlbumName", "PhotoCount", "PhotoFormat",
                  "PhotoScaleMode", "RenderJobName", "ExportAlpha",
                  "PhotoResolution", "PhotoResolutionUnit")

# What each frame number means, from the .pyi, README and Examples. Entries
# marked "not stated" are assumptions that checks on real DRS must confirm.
UNITS = {
    "AppendClipInfo.startFrame": "source frame of the clip (stated)",
    "AppendClipInfo.endFrame": "source frame after the last one used, "
                               "excluded (seen in 21.2.0.6: start 37, end "
                               "94 places 57 frames; not clamped to the "
                               "clip length)",
    "AppendClipInfo.recordFrame": "timeline frame (stated: record frame)",
    "AppendClipInfo.mediaType": "1 = picture only, 2 = sound only (seen in "
                                "21.2.0.6: a timeline's own clip, from "
                                "Timeline.GetMediaPoolItem, laid with 1 on "
                                "a new top track gave one video item with "
                                "no linked items)",
    "MediaPool.AppendToTimeline result": "only the video items (seen in "
                                         "21.2.0.6); their sound is reached "
                                         "with TimelineItem.GetLinkedItems",
    "TransitionOptions.duration": "timeline frames (not stated)",
    "TimelineItem.GetLeftOffset": "timeline frames: floor(start x timeline "
                                  "fps / clip fps) (seen in 21.2.0.6)",
    "TimelineItem.GetDuration": "timeline frames: floor(length x timeline "
                                "fps / clip fps) (seen in 21.2.0.6)",
    "TimelineItem.GetSourceStartFrame": "source frame (stated), but read "
                                        "one low at 59.94 for some starts "
                                        "(seen in 21.2.0.6): not used for "
                                        "the cut check",
    "MediaPoolItem.GetMarkers": "frame from the clip start (not stated)",
    "MediaPoolItem.GetMarkInOut": "frame from the clip start; out included "
                                  "(seen in 21.2.0.6: in 30, out 149 placed "
                                  "120 frames from offset 30)",
    "MediaPoolItem.ExportFrame.frameOffset": "0-based from the clip start "
                                             "(stated)",
    "RenderSettings.MarkIn": "timeline frame number (not stated)",
}

# Constants read from the Resolve object.
CONSTANTS = (
    "PHOTO_FORMAT_PNG", "PHOTO_SCALE_ORIGINAL",
)

# Values Resolve documents for some arguments.
PAGES = ("media", "photo", "cut", "edit", "fusion", "color", "fairlight",
         "deliver")
# TransitionOptions "type" is case sensitive (seen in 21.2.0.6: "Dip to
# Color Dissolve" gave None, "Dip To Color Dissolve" worked).
TRANSITION_CATEGORIES = ("simple", "fusion", "ofx", "audio")
TRANSITION_POSITIONS = ("start", "end")
TRANSITION_ALIGNMENTS = ("left", "center", "right")
TRACK_TYPES = ("video", "audio", "subtitle")
