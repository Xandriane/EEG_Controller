# I used AI to help write this, but the planning was my own.

"""Talks to the BrainBit 2 through the neurosdk (pyneurosdk2): scanning, connecting, the two modes, and the
raw samples and electrode readings that the SDK sends back.

The SDK calls the data callbacks (on_signal, on_resist, on_battery) from its own thread, so shared data is
guarded by `lock`. Mode switches and scanning are blocking, so the service runs them in a worker thread.
"""
import threading
import time
from collections import deque

import numpy as np

from brainbit.dsp import (CHANNELS, SDK_CHANNEL_ORDER, TO_MICROVOLTS, WINDOW_SEC, by_channel_name,
                          finite_or_none, freq_to_hz)
from brainbit.emotions_model import make_emotions
from brainbit.raw_recording import RawRecorder, RAW_FOLDER

try:
    from neurosdk.scanner import Scanner
    from neurosdk.cmn_types import SensorFamily, SensorCommand
    SDK_AVAILABLE = True
except ImportError:  # the backend still runs without the headset, and says so
    Scanner = SensorFamily = SensorCommand = None
    SDK_AVAILABLE = False

SCAN_SECONDS = 10       # same scan length as Continuous-Testing.py
MODE_CONTACT = "contact"   # measures electrode resistance, no signal
MODE_SIGNAL = "signal"     # streams the signal, no resistance


def log(text):
    print(time.strftime("%H:%M:%S"), text, flush=True)


class CalibrationRefused(Exception):
    """Raised when a calibration is asked for while the signal isn't running."""


def resist_values(data):
    """Turns the SDK's resistance data into {channel: ohms}.

    Two layouts are handled, because SDK versions differ:
      - named fields O1, O2, T3, T4 (as described in the contact table)
      - a list of packets with a Samples list (what the installed neurosdk gives for BrainBit 2):
        one packet per channel, in CHANNELS order (the newest sample is used), or one packet with the 4 values
    """
    if not isinstance(data, (list, tuple)):
        return {name: finite_or_none(getattr(data, name, None)) for name in CHANNELS}

    packets = list(data)
    if len(packets) == len(CHANNELS) and all(len(p.Samples) > 0 for p in packets):
        values = [finite_or_none(p.Samples[-1]) for p in packets]
        return by_channel_name(values)
    if len(packets) == 1 and len(packets[0].Samples) == len(SDK_CHANNEL_ORDER):
        values = [finite_or_none(v) for v in packets[0].Samples]
        return by_channel_name(values)
    return {name: None for name in CHANNELS}


class HeadbandDriver:
    """One BrainBit 2, its current mode, and the samples and readings that have arrived but not been sent on yet."""

    def __init__(self, record_raw: bool = False):
        self.lock = threading.Lock()
        self.sensor_lock = threading.Lock()     # only one mode switch talks to the headband at a time
        self.sensor = None
        self.fs: int = 250                      # replaced with the headband's real rate once connected
        self.mode: str = MODE_CONTACT           # what the headband is doing right now
        self.history = deque()                  # rolling window of µV samples the band-pass runs over
        self.pending: list = []                 # new µV samples not yet sent
        self.bipolar_pending: list = []         # new (left, right) bipolar pairs in volts, not yet given to the library
        self.latest_resist: dict = {}           # latest electrode resistance in ohms per channel
        self.battery_percent: int | None = None
        self.emotions = None                    # the Emotions library for this signal session (signal mode only)
        self.last_sample_at: float = 0.0        # when the last signal sample arrived (monotonic seconds)
        self.last_resist_at: float = 0.0        # when the last resistance reading arrived (monotonic seconds)
        self.record_raw: bool = record_raw      # EEG_RECORD_RAW=1: write every raw sample to a CSV file
        self.raw_recorder: RawRecorder | None = None

    # ---- SDK callbacks (SDK thread) ----

    def on_battery(self, _sensor, battery):
        try:
            self.battery_percent = max(0, min(100, int(battery)))
        except (TypeError, ValueError):
            pass

    def on_signal(self, _sensor, data):
        self.last_sample_at = time.monotonic()
        with self.lock:
            for s in data:
                raw = [float(v) * TO_MICROVOLTS for v in s.Samples]
                if len(raw) != len(SDK_CHANNEL_ORDER):
                    continue
                named = by_channel_name(raw)
                samples = [named[name] for name in CHANNELS]   # frontend order: O1, O2, T3, T4
                self.pending.append(samples)
                self.history.append(samples)
                # the Emotions library takes bipolar pairs in volts: left = T3 - O1, right = T4 - O2
                volts = by_channel_name([float(v) for v in s.Samples])
                self.bipolar_pending.append((volts["T3"] - volts["O1"], volts["T4"] - volts["O2"]))
                if self.raw_recorder is not None:
                    self.raw_recorder.write(volts)

    def on_resist(self, _sensor, data):
        self.last_resist_at = time.monotonic()
        values = resist_values(data)
        with self.lock:
            self.latest_resist.clear()
            self.latest_resist.update(values)

    # ---- Blocking operations (worker thread) ----

    def run_command(self, name, command):
        # the SDK has different commands on different headbands, so check before calling
        if not self.sensor.is_supported_command(command):
            raise RuntimeError(f"the headband doesn't support {name}")
        self.sensor.exec_command(command)

    def connect(self):
        """Scans until a headband is found, connects, and starts the contact check. Blocks while scanning."""
        scanner = Scanner([SensorFamily.LEBrainBit2])
        while True:
            log("Scanning for headband...")
            scanner.start()
            time.sleep(SCAN_SECONDS)
            scanner.stop()
            found = scanner.sensors()
            if found:
                break
            log("Headband not found. Make sure it is on and nearby. Trying again.")

        self.sensor = scanner.create_sensor(found[0])
        self.last_resist_at = time.monotonic()   # start the silence timer from the connection
        self.fs = freq_to_hz(self.sensor.sampling_frequency)
        self.history = deque(maxlen=WINDOW_SEC * self.fs)
        log(f"Connected to {self.sensor.name} at {self.fs} Hz.")

        # battery level: the SDK calls on_battery when it changes. Read the current level once as well
        self.sensor.batteryChanged = self.on_battery
        try:
            self.on_battery(self.sensor, self.sensor.batt_power)
        except Exception as error:
            log(f"Could not read the battery level: {error}")

        # the start mode is contact: resistance first, signal only after the user continues
        with self.sensor_lock:
            self.sensor.signalDataReceived = None
            self.sensor.resistDataReceived = self.on_resist
            try:
                self.run_command("StartResist", SensorCommand.StartResist)
                log("Contact check: measuring electrode resistance.")
            except Exception as error:
                log(f"Could not start the electrode resistance check ({error}). The contact page will show no values.")
            self.mode = MODE_CONTACT

        # the raw file is opened once and kept across reconnects, as before
        if self.record_raw and self.raw_recorder is None:
            RAW_FOLDER.mkdir(parents=True, exist_ok=True)
            path = RAW_FOLDER / f"raw_{time.strftime('%Y%m%d_%H%M%S')}.csv"
            self.raw_recorder = RawRecorder(path, CHANNELS, self.fs)
            log(f"Raw recording started: {path}")

    def detach(self):
        """Removes the callbacks from a headband that has gone, so it can't feed stale samples."""
        if self.sensor is None:
            return
        try:
            self.sensor.signalDataReceived = None
            self.sensor.resistDataReceived = None
        except Exception:
            pass

    def switch_to_contact(self):
        """Stops the signal and starts the resistance measurement."""
        with self.sensor_lock:
            if self.mode == MODE_CONTACT:
                return
            self.sensor.signalDataReceived = None
            self.run_command("StopSignal", SensorCommand.StopSignal)
            with self.lock:
                self.pending.clear()
                self.history.clear()
                self.bipolar_pending.clear()
            self.emotions = None
            self.last_resist_at = time.monotonic()   # start the silence timer from now
            self.sensor.resistDataReceived = self.on_resist
            self.run_command("StartResist", SensorCommand.StartResist)
            self.mode = MODE_CONTACT
            log("Contact check: measuring electrode resistance. The signal is not streaming.")

    def switch_to_signal(self):
        """Stops the resistance measurement and starts the signal."""
        with self.sensor_lock:
            if self.mode == MODE_SIGNAL:
                return
            if self.sensor.is_supported_command(SensorCommand.StopResist):
                self.sensor.exec_command(SensorCommand.StopResist)
            self.sensor.resistDataReceived = None
            with self.lock:
                self.pending.clear()
                self.history.clear()
                self.bipolar_pending.clear()
            self.emotions = make_emotions(self.fs)
            self.last_sample_at = time.monotonic()   # start the silence timer from now, not from the last session
            self.sensor.signalDataReceived = self.on_signal
            self.run_command("StartSignal", SensorCommand.StartSignal)
            self.mode = MODE_SIGNAL
            log("Signal: streaming filtered EEG to the backend.")

    # ---- Calibration (called from the event loop; the SDK callbacks never touch the library) ----

    def start_calibration(self):
        if self.mode != MODE_SIGNAL or self.emotions is None:
            raise CalibrationRefused("Calibration needs the signal running. Continue to the dashboard first.")
        # a fresh library each time, so the progress starts again from 0%
        self.emotions = make_emotions(self.fs)
        self.emotions.start_calibration()
        log("Calibration started: sit still, eyes open, and think of nothing.")

    def cancel_calibration(self):
        # a fresh library that is not calibrating: the progress and any baseline are dropped
        if self.emotions is not None:
            self.emotions = make_emotions(self.fs)
            log("Calibration cancelled.")

    # ---- Reads for the service's sender loop ----

    def take_samples(self):
        """The new µV samples since the last call, and the rolling window to filter (None until a full second is in)."""
        with self.lock:
            new = self.pending[:]
            self.pending.clear()
            window = np.array(self.history) if len(self.history) >= self.fs else None
        return new, window

    def take_pairs(self):
        with self.lock:
            pairs = self.bipolar_pending[:]
            self.bipolar_pending.clear()
        return pairs

    def resistance_snapshot(self):
        """(resistance per channel, whether any reading has arrived yet)."""
        with self.lock:
            return {name: self.latest_resist.get(name) for name in CHANNELS}, bool(self.latest_resist)
