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
        self.resistance_ohm: dict[str, float | None] | None = None   # electrode resistance per channel, None = no reading
        self.mode: str = "contact"   # "contact" (checking electrodes, no signal) or "signal" (streaming), set by the EEG app
        self.battery_percent: int | None = None   # headband battery level, None until the EEG app reports it

    def update_mode(self, mode: str):
        self.mode = mode

    def no_reading(self) -> list[str]:
        return [ChannelQuality.FLAT.value] * len(self.channel_names)

    def update_connection_status(self, connection_status: ConnectionStatus):
        self.connection_status = connection_status

    def update_channels(self, channel_names: list[str], sample_rate_hz: int):
        self.channel_names = channel_names
        self.sample_rate_hz = sample_rate_hz
        self.channel_quality = self.no_reading()
        self.channel_rms_uv = None
        self.resistance_ohm = None

    def update_channel_quality(self, channel_quality: list[str], channel_rms_uv: list[float] | None):
        self.channel_quality = channel_quality
        self.channel_rms_uv = channel_rms_uv

    def update_battery(self, percent: int):
        self.battery_percent = percent

    def update_resistance(self, resistance_ohm: dict[str, float | None]):
        # latest electrode resistance in ohms, e.g. {"O1": 210000.0, "O2": None, ...}
        self.resistance_ohm = resistance_ohm

    def reset_to_disconnected(self):
        # the EEG app went away, so we can't know anything about the headset anymore
        self.connection_status = ConnectionStatus.DISCONNECTED
        self.channel_quality = self.no_reading()
        self.channel_rms_uv = None
        self.resistance_ohm = None
        self.battery_percent = None

    def build_status_summary(self, is_recording: bool) -> dict:
        return {
            "status": self.connection_status.value,
            "channels": self.channel_names,
            "sampleRate": self.sample_rate_hz,
            "quality": self.channel_quality,
            "rms": self.channel_rms_uv,
            "resistance": self.resistance_ohm,
            "mode": self.mode,
            "battery": self.battery_percent,
            "recording": is_recording,
        }
