# I used AI to help write this, but the planning was my own.

from datetime import datetime
from enum import Enum


class SessionState(str, Enum):
    IDLE = "idle"
    RUNNING = "running"
    STOPPED = "stopped"
    SAVED = "saved"
    DISCARDED = "discarded"


class Session:
    """One recording, from Start until it's saved or thrown away."""

    def __init__(self):
        self.participant_id: str | None = None   # anonymous ID, never a real name
        self.state: SessionState = SessionState.IDLE
        self.started_at: datetime | None = None
        self.ended_at: datetime | None = None

    def start_session(self, participant_id: str | None = None):
        # a new recording begins, so the old end time is cleared
        self.participant_id = participant_id
        self.started_at = datetime.now()
        self.ended_at = None
        self.state = SessionState.RUNNING

    def stop_session(self):
        # Stop was pressed, the data is still in memory and the Save button shows up
        self.ended_at = datetime.now()
        self.state = SessionState.STOPPED

    def mark_as_saved(self):
        # only called after the data has actually been written to disk
        self.state = SessionState.SAVED

    def discard_session(self):
        # the user chose not to keep this recording, nothing gets written
        self.state = SessionState.DISCARDED
