"""Activity log lines with time stamps."""

from __future__ import annotations

import datetime
from dataclasses import dataclass

LEVELS = ("info", "good", "warning", "error")


@dataclass(frozen=True)
class LogLine:
    """One line of the activity log."""

    when: datetime.datetime
    level: str
    message: str

    @classmethod
    def make(cls, message, level="info", when=None):
        """Return a line stamped now (or at ``when``)."""
        if level not in LEVELS:
            raise ValueError("Unknown log level %r." % (level,))
        return cls(when or datetime.datetime.now(), level, str(message))

    def text(self):
        """Return the line as shown, e.g. ``09:14:02 Picked CLIP_0041.MP4``."""
        return "%s %s" % (self.when.strftime("%H:%M:%S"), self.message)
