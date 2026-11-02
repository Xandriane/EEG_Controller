# I used AI to help write this, but the planning was my own.

from enum import Enum


class ConnectionStatus(str, Enum):
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    CONNECTED = "connected"


class Headset:
    """The latest state of the headset, as reported by the EEG app."""

    def __init__(self):
        self.connection_status: ConnectionStatus = ConnectionStatus.DISCONNECTED
        self.channel_names: list[str] = ["O1", "O2", "T3", "T4"]
        self.sample_rate_hz: int = 250
        self.channel_quality: list[int] = [0, 0, 0, 0]   # 0 to 100 for each channel

    def build_status_summary(self, is_recording: bool) -> dict:
        # the keys match what the frontend already reads
        return {
            "status": self.connection_status.value,
            "channels": self.channel_names,
            "sampleRate": self.sample_rate_hz,
            "quality": self.channel_quality,
            "recording": is_recording,
        }
