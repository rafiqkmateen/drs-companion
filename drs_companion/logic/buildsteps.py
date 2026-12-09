"""Build steps and when a render may start.

Each step of a build is recorded as done or failed, from checked return
values. A render never starts after a failed or missing build step, and the
log names the new timeline and says it is incomplete.
"""

from __future__ import annotations

from dataclasses import dataclass

REQUIRED_STEPS = ("clips", "transitions", "lut")


@dataclass(frozen=True)
class Step:
    """One build step and how it went."""

    name: str
    ok: bool
    detail: str


class BuildReport:
    """What happened while building one new timeline."""

    def __init__(self, timeline_name, required=REQUIRED_STEPS):
        """Start a report for the new timeline ``timeline_name``."""
        self.timeline_name = timeline_name
        self.required = tuple(required)
        self.steps = []

    def add(self, name, ok, detail=""):
        """Record a step result."""
        self.steps.append(Step(name, bool(ok), detail))

    @property
    def failed(self):
        """Return the failed steps."""
        return [s for s in self.steps if not s.ok]

    def render_allowed(self):
        """Return True only when every required step was done without fail."""
        done = {s.name for s in self.steps if s.ok}
        return not self.failed and all(n in done for n in self.required)

    def incomplete_message(self):
        """Return the plain warning for an unfinished build, or None."""
        if self.render_allowed():
            return None
        if self.failed:
            reasons = "; ".join(s.detail or ("%s failed" % s.name)
                                for s in self.failed)
        else:
            missing = [n for n in self.required
                       if n not in {s.name for s in self.steps}]
            reasons = "not done: " + ", ".join(missing)
        return ("The new timeline %s is incomplete (%s). Nothing was rendered."
                % (self.timeline_name, reasons))
