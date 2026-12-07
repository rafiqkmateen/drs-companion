"""Fixed plain-English texts shown to the user.

The app never reads or changes Resolve's settings; it only shows the steps.
"""

SCRIPTING_STEPS = (
    "In Resolve, open Preferences > System > General",
    "Set External scripting using to Local",
    "Press Save, then press Try again here",
)

def count(number, word, plural=None):
    """Return "1 photo" or "2 photos" (``plural`` for odd plurals)."""
    return "%d %s" % (number, word if number == 1 else
                      plural or word + "s")


NOT_CONNECTED_TITLE = "Cannot reach DaVinci Resolve"
NOT_CONNECTED_TEXT = ("Check that scripting is on. You switch it on yourself; "
                      "this app does not change Resolve's settings.")
