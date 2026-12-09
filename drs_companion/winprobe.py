"""Ask Windows whether DRS's own window still answers (reads only).

The code lives in rescue.py, because the stuck-Companion helper (a separate
program, standard library only) is what can still answer while Companion
itself is frozen by a DRS call that does not come back.
"""

from drs_companion.rescue import drs_window_responsive

__all__ = ["drs_window_responsive"]
