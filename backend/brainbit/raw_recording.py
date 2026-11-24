# I used AI to help write this, but the planning was my own.

"""Writes raw EEG samples (volts, before any filter) to a CSV file.

The bridge uses this for both the --record-raw option and the session recording (the Start, Stop and Keep
buttons), so the two kinds of file have the same layout and can be replayed the same way.
Both are written to data-collection/raw_recordings/, which is git-ignored.
"""
import csv
from pathlib import Path

# backend/brainbit/raw_recording.py -> the repo root is two folders up, and the recordings sit beside data-collection/
RAW_FOLDER: Path = Path(__file__).resolve().parents[2] / "data-collection" / "raw_recordings"
FIXED_COLUMNS: list[str] = ["time_s", "phase", "event", "pack", "marker"]   # same layout as ML-pipeline/data


class RawRecorder:
    """One open raw file. Call write() for every sample, then close() or discard()."""

    def __init__(self, path: Path, channels: list[str], sample_rate_hz: int):
        self.path: Path = path
        self.channels: list[str] = channels
        self.sample_rate_hz: int = sample_rate_hz
        self.count: int = 0   # samples written so far, which also gives each row its time
        RAW_FOLDER.mkdir(parents=True, exist_ok=True)
        self.file = path.open("w", newline="")
        self.writer = csv.writer(self.file)
        self.writer.writerow(FIXED_COLUMNS + channels)

    def write(self, volts_by_name: dict[str, float]):
        self.writer.writerow([f"{self.count / self.sample_rate_hz:.3f}", "Live", "", self.count, 0]
                             + [repr(volts_by_name[name]) for name in self.channels])
        self.count += 1
        self.file.flush()

    def close(self):
        self.file.close()

    def discard(self):
        # the user chose not to keep this recording, so its file goes too
        self.close()
        self.path.unlink(missing_ok=True)
