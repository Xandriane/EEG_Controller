# I used AI to help write this, but the planning was my own.

"""Signal processing for the BrainBit 2 stream: the band-pass filter, electrode quality and the artifact check.

Moved unchanged from the old EEG app bridge (data-collection/eeg_app_bridge.py), so the numbers stay the same.
"""
import re

import numpy as np

CHANNELS = ["O1", "O2", "T3", "T4"]   # the names the frontend shows, in the order it expects
# Which electrode the SDK puts at each position in its sample and resistance data, found by touching
# each electrode and watching which value changed. Position 0 is back right, 1 left side, 2 right side,
# 3 back left. The SDK's own channel names don't match this headband's physical layout.
SDK_CHANNEL_ORDER = ["O2", "T3", "T4", "O1"]
TO_MICROVOLTS = 1e6     # SDK reports volts. Same as Continuous-Testing.py
DISPLAY_BAND = (1.0, 40.0)  # same display filter as Continuous-Testing.py (removes drift and 60 Hz hum)
WINDOW_SEC = 4          # rolling window the band-pass runs over
# One artifact detector, shared by the dashboard and the games. Peak-to-peak µV over the last
# ARTIFACT_WINDOW_SEC on any channel, counted as an artifact above ARTIFACT_UV.
ARTIFACT_UV = 300
ARTIFACT_WINDOW_SEC = 0.25     # peak-to-peak is checked over the last this many seconds
ARTIFACT_REFRACTORY_SEC = 0.3  # after an artifact starts, another can't start for this long (one blink is one artifact)
ARTIFACT_HOLD_SEC = 0.5        # the dashboard keeps showing "artifact" until the signal has been clear this long


def freq_to_hz(freq) -> int:
    # sampling_frequency comes back as an enum like FrequencyHz250
    match = re.search(r"(\d+)", str(freq))
    return int(match.group(1)) if match else 250


def finite_or_none(value):
    # only a positive, finite resistance is a reading. Infinity (open circuit), 0 (no resistance
    # signal) and negative values are all sent as "no reading" (null)
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if np.isfinite(number) and number > 0 else None


def by_channel_name(sdk_values) -> dict:
    """Turns values in SDK position order into {channel name: value}, using SDK_CHANNEL_ORDER."""
    return dict(zip(SDK_CHANNEL_ORDER, sdk_values))


def bandpass(x: np.ndarray, fs: int) -> np.ndarray:
    """FFT band-pass on (samples, channels), with reflect padding. Same as Continuous-Testing.py."""
    lo, hi = DISPLAY_BAND
    pad = min(len(x) - 1, fs // 2)
    xp = np.pad(x - x.mean(axis=0), ((pad, pad), (0, 0)), mode="reflect")
    X = np.fft.rfft(xp, axis=0)
    f = np.fft.rfftfreq(len(xp), 1 / fs)
    X[(f < lo) | (f > hi)] = 0
    return np.fft.irfft(X, n=len(xp), axis=0)[pad:pad + len(x)]


def channel_quality(filtered_one_second: np.ndarray):
    """Labels each channel good, noisy or flat. Same thresholds as Continuous-Testing.py."""
    rms = np.sqrt((filtered_one_second ** 2).mean(axis=0))
    ptp = filtered_one_second.max(axis=0) - filtered_one_second.min(axis=0)
    labels = []
    for r, p in zip(rms, ptp):
        if r < 0.5:
            labels.append("flat")
        elif p > ARTIFACT_UV or r > 50:
            labels.append("noisy")
        else:
            labels.append("good")
    return labels, [round(float(r), 2) for r in rms]
