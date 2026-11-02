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
        self.recorded_samples: list[list[float]] = []   # one value per channel, kept until Save or Discard

    def start_session(self, participant_id: str | None = None):
        # a new recording begins, so the old end time and samples are cleared
        self.participant_id = participant_id
        self.started_at = datetime.now()
        self.ended_at = None
        self.recorded_samples = []
        self.state = SessionState.RUNNING

    def is_recording(self) -> bool:
        return self.state == SessionState.RUNNING

    def has_unsaved_samples(self) -> bool:
        return self.state == SessionState.STOPPED

    def add_samples(self, samples: list[list[float]]):
        self.recorded_samples.extend(samples)

    def stop_session(self):
        # Stop was pressed, the data is still in memory and the Save button shows up
        self.ended_at = datetime.now()
        self.state = SessionState.STOPPED

    def mark_as_saved(self):
        # only called after the data has actually been written to disk, so the memory can be freed
        self.recorded_samples = []
        self.state = SessionState.SAVED

    def discard_session(self):
        # the user chose not to keep this recording, nothing gets written
        self.recorded_samples = []
        self.state = SessionState.DISCARDED
