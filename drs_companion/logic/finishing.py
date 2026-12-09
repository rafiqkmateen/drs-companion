"""Decisions for the finishing steps; no Resolve calls here."""

from __future__ import annotations

from dataclasses import dataclass, field

DONE = "done"
FAILED = "failed"
UNCHECKED = "unchecked"  # Resolve said yes; nothing could be read back
OUTCOME_WORDS = {DONE: "done", FAILED: "failed",
                 UNCHECKED: "Resolve said yes, not checked"}

OPTION_KEYS = ("steady", "auto_color", "title")
# Order the steps run in.
STEP_ORDER = ("auto_color", "steady", "title")

TITLE_NAME = "Text+"


@dataclass
class StepResult:
    """One finishing step and how it went."""

    name: str
    outcome: str
    detail: str = ""

    @property
    def words(self):
        """Return the outcome in plain words."""
        return OUTCOME_WORDS[self.outcome]


@dataclass
class FinishResult:
    """Every step's result."""

    steps: list = field(default_factory=list)

    def step(self, name):
        """Return the result for step ``name``, or None."""
        for result in self.steps:
            if result.name == name:
                return result
        return None


def clean_options(options):
    """Return the options with every key present; refuse unknown keys."""
    options = dict(options or {})
    unknown = set(options) - set(OPTION_KEYS)
    if unknown:
        raise ValueError("Unknown finishing option(s): %s"
                         % ", ".join(sorted(unknown)))
    cleaned = {}
    for key in OPTION_KEYS:
        value = options.get(key)
        if key == "title":
            cleaned[key] = str(value).strip() if value else ""
        else:
            cleaned[key] = bool(value)
    return cleaned


def planned_steps(options):
    """Return the step names to run, in order, for cleaned ``options``."""
    wanted = {
        "auto_color": options["auto_color"],
        "steady": options["steady"],
        "title": bool(options["title"]),
    }
    return [name for name in STEP_ORDER if wanted[name]]


def all_said_yes(answers, done_detail, what):
    """Turn per-item yes/no answers into one step outcome and detail."""
    if not answers:
        return FAILED, "No clips of the app's own on the timeline for %s." \
            % what
    failed = answers.count(False)
    if failed:
        return FAILED, "Resolve refused %s on %d of %d clip(s)." % (
            what, failed, len(answers))
    return UNCHECKED, done_detail % len(answers)
