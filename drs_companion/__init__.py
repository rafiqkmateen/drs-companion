"""DRS Companion: a control app for DaVinci Resolve Studio.

The package is split so decisions can be tested without Resolve:

* ``logic``    pure decisions (paths, settings, clips, cuts, transitions,
  motion). No Resolve, no window.
* ``adapter``  the only code that talks to Resolve's scripting API.
* ``testing``  a fake Resolve that refuses any call the app's API table does
  not define.
"""

__version__ = "0.4.11"
