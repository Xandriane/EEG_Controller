# I used AI to help write this, but the planning was my own.

from enum import Enum


class ConnectionStatus(str, Enum):
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    CONNECTED = "connected"


class ChannelQuality(str, Enum):
    # the same three labels Alex's script gives each channel
    GOOD = "good"
    NOISY = "noisy"
    FLAT = "flat"      # no contact, also what we show before any reading comes in


class Headset:
    """The latest state of the headset, as reported by the EEG app."""

    def __init__(self):
        self.connection_status: ConnectionStatus = ConnectionStatus.DISCONNECTED
        self.channel_names: list[str] = ["O1", "O2", "T3", "T4"]
        self.sample_rate_hz: int = 250
        self.channel_quality: list[str] = self.no_reading()
        self.channel_rms_uv: list[float] | None = None   # signal size in microvolts, only if the EEG app sends it

    def no_reading(self) -> list[str]:
        return [ChannelQuality.FLAT.value] * len(self.channel_names)

    def update_connection_status(self, connection_status: ConnectionStatus):
        self.connection_status = connection_status

    def update_channels(self, channel_names: list[str], sample_rate_hz: int):
        self.channel_names = channel_names
        self.sample_rate_hz = sample_rate_hz
        self.channel_quality = self.no_reading()
        self.channel_rms_uv = None

    def update_channel_quality(self, channel_quality: list[str], channel_rms_uv: list[float] | None):
        self.channel_quality = channel_quality
        self.channel_rms_uv = channel_rms_uv

    def reset_to_disconnected(self):
        # the EEG app went away, so we can't know anything about the headset anymore
        self.connection_status = ConnectionStatus.DISCONNECTED
        self.channel_quality = self.no_reading()
        self.channel_rms_uv = None

    def build_status_summary(self, is_recording: bool) -> dict:
        return {
            "status": self.connection_status.value,
            "channels": self.channel_names,
            "sampleRate": self.sample_rate_hz,
            "quality": self.channel_quality,
            "rms": self.channel_rms_uv,
            "recording": is_recording,
        }
