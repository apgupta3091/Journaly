"""The entry status state machine (no database needed)."""

import pytest

from app.models import Entry, EntryStatus
from app.services.entry_status import (
    ALLOWED_TRANSITIONS,
    InvalidTransitionError,
    can_transition,
    transition,
)

S = EntryStatus


def test_every_status_has_a_rule() -> None:
    # Adding a status without deciding its transitions should fail loudly, not KeyError later.
    assert set(ALLOWED_TRANSITIONS) == set(EntryStatus)


@pytest.mark.parametrize(
    ("current", "new"),
    [
        (S.PENDING_UPLOAD, S.UPLOADED),
        (S.UPLOADED, S.TRANSCRIBING),
        (S.TRANSCRIBING, S.TRANSCRIBED),
        (S.TRANSCRIBED, S.ANALYZED),
        (S.ANALYZED, S.TRANSCRIBED),  # transcript edited: analyze again
        (S.PENDING_UPLOAD, S.FAILED),
        (S.UPLOADED, S.FAILED),
        (S.TRANSCRIBING, S.FAILED),
        (S.TRANSCRIBED, S.FAILED),
    ],
)
def test_allowed_transitions(current: EntryStatus, new: EntryStatus) -> None:
    entry = Entry(status=current)

    transition(entry, new)

    assert entry.status == new


@pytest.mark.parametrize(
    ("current", "new"),
    [
        (S.PENDING_UPLOAD, S.TRANSCRIBED),  # skipping steps
        (S.PENDING_UPLOAD, S.ANALYZED),
        (S.UPLOADED, S.PENDING_UPLOAD),  # going backwards
        (S.TRANSCRIBED, S.TRANSCRIBING),
        (S.ANALYZED, S.FAILED),
        (S.FAILED, S.UPLOADED),  # failed is terminal
        (S.UPLOADED, S.UPLOADED),  # a duplicate event is not a silent no-op
    ],
)
def test_forbidden_transitions(current: EntryStatus, new: EntryStatus) -> None:
    entry = Entry(status=current)

    with pytest.raises(InvalidTransitionError):
        transition(entry, new)

    assert entry.status == current  # unchanged
    assert not can_transition(current, new)
