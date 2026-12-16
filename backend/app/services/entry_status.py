"""The entry status state machine, in one place.

An audio entry moves through:

    pending_upload -> uploaded -> transcribing -> transcribed -> analyzed
                                                      ^              |
                                                      +--------------+  (transcript edited)

and any in-progress step can move to failed. Text entries are created directly at
transcribed (an initial state, not a transition), then follow the same path.

Why centralize this? Status changes will happen in several places: the API (upload
complete, transcript edits), and later the transcription and analysis workers. If each one
wrote ``entry.status = ...`` directly, a bug (or a duplicate SQS message) could quietly move
an entry backwards or skip a step. Routing every change through ``transition()`` means the
allowed moves are written down once, tested once, and enforced everywhere.
"""

from collections.abc import Mapping

from app.models import Entry, EntryStatus

S = EntryStatus

ALLOWED_TRANSITIONS: Mapping[EntryStatus, frozenset[EntryStatus]] = {
    S.PENDING_UPLOAD: frozenset({S.UPLOADED, S.FAILED}),
    S.UPLOADED: frozenset({S.TRANSCRIBING, S.FAILED}),
    S.TRANSCRIBING: frozenset({S.TRANSCRIBED, S.FAILED}),
    S.TRANSCRIBED: frozenset({S.ANALYZED, S.FAILED}),
    # Editing the transcript makes the old analysis stale, so the entry steps back to be
    # analyzed again. Analysis is the last step, so there's nothing left to fail.
    S.ANALYZED: frozenset({S.TRANSCRIBED}),
    # Terminal for now. A "retry" feature would add an edge out of here.
    S.FAILED: frozenset(),
}


class InvalidTransitionError(Exception):
    """The entry can't move from its current status to the requested one."""

    def __init__(self, current: EntryStatus, new: EntryStatus) -> None:
        super().__init__(f"Can't move entry from {current} to {new}")
        self.current = current
        self.new = new


def can_transition(current: EntryStatus, new: EntryStatus) -> bool:
    return new in ALLOWED_TRANSITIONS[current]


def transition(entry: Entry, new: EntryStatus) -> None:
    """Move ``entry`` to ``new`` or raise. The caller commits the session.

    It only changes the Python object; nothing is written until the caller commits. That
    lets a service make the status change and its related field changes in one transaction.
    """
    if not can_transition(entry.status, new):
        raise InvalidTransitionError(entry.status, new)
    entry.status = new
