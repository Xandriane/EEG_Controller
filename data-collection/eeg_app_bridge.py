# ===========================================================================
# EEG app bridge: connects the BrainBit 2 headband to the backend, so the
# frontend can check electrode contact and then show the live signal.
#
# Two modes, switched by the backend when the user asks:
#   contact  (the start mode) measures electrode resistance in ohms and sends
#            it to the backend. No signal is streamed.
#   signal   stops the resistance measurement and streams the filtered signal
#            (1-40 Hz band-pass, µV) plus electrode quality.
#
# The backend asks for a mode with {"command": "start_contact_check"} or
# {"command": "start_signal"}. The bridge replies with {"type": "headset_mode"}
# once the switch has happened.
#
# Usage (PowerShell, from this folder, with the backend already running):
#   py -3.13 eeg_app_bridge.py
#
# Needs: pyneurosdk2, numpy, websockets (pip install pyneurosdk2 numpy websockets)
#
# Stop with Ctrl+C.
# ===========================================================================

import asyncio
import csv
import json
import os
import re
import sys
import threading
import time
from collections import deque

import numpy as np
import websockets
from neurosdk.scanner import Scanner
from neurosdk.cmn_types import SensorFamily, SensorCommand

try:
    # the Emotions library (pip package pyem-st-artifacts): attention and relaxation estimates
    from em_st_artifacts.emotional_math import EmotionalMath
    from em_st_artifacts.utils.lib_settings import MathLibSetting, ArtifactDetectSetting, MentalAndSpectralSetting
    from em_st_artifacts.utils.support_classes import RawChannels
except ImportError:  # the signal still streams without it, and there are no attention or relaxation values
    EmotionalMath = None

# === Settings (same values as Continuous-Testing.py where they overlap) ===
BACKEND_URL = "ws://127.0.0.1:8001/ws/app"
CHANNELS = ["O1", "O2", "T3", "T4"]   # the names the frontend shows, in the order it expects
# Which electrode the SDK puts at each position in its sample and resistance data, found by touching
# each electrode and watching which value changed. Position 0 is back right, 1 left side, 2 right side,
# 3 back left. The SDK's own channel names don't match this headband's physical layout.
SDK_CHANNEL_ORDER = ["O2", "T3", "T4", "O1"]
TO_MICROVOLTS = 1e6     # SDK reports volts. Same as Continuous-Testing.py
# Scale applied only to the input of the Emotions library (not the EEG chart or the games).
# Chosen by testing on the live recording and the recordings in ML-pipeline/data; the library's artifact check
# flags signal depending on its size, and this gain makes it accept the signal at this headset. See notes.
LIBRARY_INPUT_GAIN = 3.0
DISPLAY_BAND = (1.0, 40.0)  # same display filter as Continuous-Testing.py (removes drift and 60 Hz hum)
# One artifact detector, shared by the dashboard and the games. Peak-to-peak µV over the last
# ARTIFACT_WINDOW_SEC on any channel, counted as an artifact above ARTIFACT_UV.
ARTIFACT_UV = 300
ARTIFACT_WINDOW_SEC = 0.25     # peak-to-peak is checked over the last this many seconds
ARTIFACT_REFRACTORY_SEC = 0.3  # after an artifact starts, another can't start for this long (one blink is one artifact)
ARTIFACT_HOLD_SEC = 0.5        # the dashboard keeps showing "artifact" until the signal has been clear this long
WINDOW_SEC = 4          # rolling window the band-pass runs over
SEND_EVERY_SEC = 0.1    # how often sample batches go to the backend
QUALITY_EVERY_SEC = 1.0 # how often electrode quality is sent
RESIST_EVERY_SEC = 1.0  # how often electrode resistance (ohms) is sent in contact mode
MENTAL_EVERY_SEC = 0.5  # how often attention and relaxation are sent (signal mode)
CALIBRATION_SEC = 30    # length of the calibration: sit still, eyes open, think of nothing
RECONNECT_SEC = 3       # wait before trying the backend again
HEADBAND_SILENT_SEC = 3 # in signal mode, this long without samples means the headband has gone (battery out, out of range)
CONTACT_SILENT_SEC = 1.5 # in contact mode, this long without a resistance reading means the headband has gone
SCAN_SECONDS = 10       # same scan length as Continuous-Testing.py

class HeadbandLost(Exception):
    """Raised when the headband stops sending samples. The bridge then drops the backend connection and scans again."""


MODE_CONTACT = "contact"
MODE_SIGNAL = "signal"
COMMAND_TO_MODE = {"start_contact_check": MODE_CONTACT, "start_signal": MODE_SIGNAL}

# === Shared state ===
# The SDK calls the data callbacks from its own thread, so data is guarded by `lock`.
# `sensor_lock` makes sure only one mode switch talks to the headband at a time.
lock = threading.Lock()
sensor_lock = threading.Lock()
pending = []            # new filtered-input samples (µV) not yet sent
latest_resist = {}      # latest electrode resistance in ohms per channel
history = deque()       # rolling window of raw µV samples, the band-pass runs over this
fs = 250                # replaced with the headband's real rate once connected
mode = MODE_CONTACT     # what the headband is doing right now
sensor = None           # the connected headband, set once in connect_headband()
bipolar_pending = []    # new (left, right) bipolar pairs in volts for the Emotions library, not yet pushed
battery_percent = None  # headband battery level from the SDK callback, None until it reports
battery_sent = None     # the last battery level sent to the backend
emotions = None         # the Emotions library for this signal session (only in signal mode)
last_sample_at = 0.0   # when the last signal sample arrived (monotonic seconds), to notice a lost headband
last_resist_at = 0.0   # when the last resistance reading arrived (monotonic seconds), to notice a lost headband


def log(text):
    print(time.strftime("%H:%M:%S"), text, flush=True)


def freq_to_hz(freq):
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


def by_channel_name(sdk_values):
    """Turns values in SDK position order into {channel name: value}, using SDK_CHANNEL_ORDER."""
    return dict(zip(SDK_CHANNEL_ORDER, sdk_values))


def on_battery(_sensor, battery):
    # the SDK calls this when the headband's battery level changes. Sent to the backend from the sender loop
    global battery_percent
    try:
        battery_percent = max(0, min(100, int(battery)))
    except (TypeError, ValueError):
        pass


# Optional raw recording, for testing the Emotions library offline: run with --record-raw.
# Writes every raw sample (volts, before any filter) to data-collection/raw_recordings/, in the same
# layout as the recordings in ML-pipeline/data, so a file can be replayed exactly.
RECORD_RAW = "--record-raw" in sys.argv
raw_file = None
raw_writer = None
raw_count = 0


def open_raw_recording():
    global raw_file, raw_writer, raw_count
    folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "raw_recordings")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"raw_{time.strftime('%Y%m%d_%H%M%S')}.csv")
    raw_file = open(path, "w", newline="")
    raw_writer = csv.writer(raw_file)
    raw_writer.writerow(["time_s", "phase", "event", "pack", "marker"] + CHANNELS)
    raw_count = 0
    log(f"Raw recording started: {path}")


def write_raw(volts_by_name):
    global raw_count
    raw_writer.writerow([f"{raw_count / fs:.3f}", "Live", "", raw_count, 0]
                        + [repr(volts_by_name[name]) for name in CHANNELS])
    raw_count += 1
    raw_file.flush()


def on_signal(_sensor, data):
    global raw_count, last_sample_at
    last_sample_at = time.monotonic()
    with lock:
        for s in data:
            raw = [float(v) * TO_MICROVOLTS for v in s.Samples]
            if len(raw) != len(SDK_CHANNEL_ORDER):
                continue
            named = by_channel_name(raw)
            samples = [named[name] for name in CHANNELS]   # frontend order: O1, O2, T3, T4
            pending.append(samples)
            history.append(samples)
            # the Emotions library takes bipolar pairs in volts: left = T3 - O1, right = T4 - O2
            volts = by_channel_name([float(v) for v in s.Samples])
            bipolar_pending.append((volts["T3"] - volts["O1"], volts["T4"] - volts["O2"]))
            if RECORD_RAW and raw_writer is not None:
                write_raw(volts)


def resist_values(data):
    """Turns the SDK's resistance data into {channel: ohms}, and says which layout it found.

    Two layouts are handled, because SDK versions differ:
      - named fields O1, O2, T3, T4 (as described in the contact table)
      - a list of packets with a Samples list (what the installed neurosdk gives for BrainBit 2):
        one packet per channel, in CHANNELS order (the newest sample is used), or one packet with the 4 values
    """
    if not isinstance(data, (list, tuple)):
        return {name: finite_or_none(getattr(data, name, None)) for name in CHANNELS}, "named fields"

    packets = list(data)
    if len(packets) == len(CHANNELS) and all(len(p.Samples) > 0 for p in packets):
        values = [finite_or_none(p.Samples[-1]) for p in packets]
        return by_channel_name(values), f"{len(packets)} packets, one per channel"
    if len(packets) == 1 and len(packets[0].Samples) == len(SDK_CHANNEL_ORDER):
        values = [finite_or_none(v) for v in packets[0].Samples]
        return by_channel_name(values), "one packet with 4 values"
    return {name: None for name in CHANNELS}, f"unrecognised layout: {len(packets)} packet(s)"


def on_resist(_sensor, data):
    global last_resist_at
    last_resist_at = time.monotonic()
    values, _layout = resist_values(data)
    with lock:
        latest_resist.clear()
        latest_resist.update(values)


def bandpass(x):
    """FFT band-pass on (samples, channels), with reflect padding. Same as Continuous-Testing.py."""
    lo, hi = DISPLAY_BAND
    pad = min(len(x) - 1, fs // 2)
    xp = np.pad(x - x.mean(axis=0), ((pad, pad), (0, 0)), mode="reflect")
    X = np.fft.rfft(xp, axis=0)
    f = np.fft.rfftfreq(len(xp), 1 / fs)
    X[(f < lo) | (f > hi)] = 0
    return np.fft.irfft(X, n=len(xp), axis=0)[pad:pad + len(x)]


def channel_quality(filtered_one_second):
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


def run_command(name, command):
    # the SDK has different commands on different headbands, so check before calling
    if not sensor.is_supported_command(command):
        raise RuntimeError(f"the headband doesn't support {name}")
    sensor.exec_command(command)


def make_emotions():
    """A fresh Emotions library for one signal session, set up as in the library's own sample."""
    if EmotionalMath is None:
        return None
    library = EmotionalMath(
        MathLibSetting(sampling_rate=fs, process_win_freq=25, fft_window=1000, n_first_sec_skipped=4,
                       bipolar_mode=True, channels_number=4, channel_for_analysis=0),
        # spect_art_by_totalp: judge spectral artifacts by total power. Set together with LIBRARY_INPUT_GAIN
        ArtifactDetectSetting(hanning_win_spectrum=True, num_wins_for_quality_avg=125, spect_art_by_totalp=True),
        MentalAndSpectralSetting())
    library.set_calibration_length(CALIBRATION_SEC)
    library.set_mental_estimation_mode(False)
    library.set_skip_wins_after_artifact(10)
    library.set_zero_spect_waves(True, 0, 1, 1, 1, 0)
    library.set_spect_normalization_by_bands_width(True)
    return library


def feed_emotions(pairs):
    """Pushes (left, right) bipolar pairs in volts into the Emotions library and processes them."""
    emotions.push_bipolars([RawChannels(left * LIBRARY_INPUT_GAIN, right * LIBRARY_INPUT_GAIN) for left, right in pairs])
    emotions.process_data_arr()


def read_mental_state():
    """The newest attention and relaxation estimates, with the calibration progress. None until the library has output."""
    estimates = emotions.read_mental_data_arr()
    if not estimates:
        return None
    latest = estimates[-1]
    bands = None
    shares = emotions.read_spectral_data_percents_arr()
    if shares:
        # each band's share of the total power. The library gives fractions that add up to 1, so scale to percent
        last = shares[-1]
        bands = {"delta": last.delta * 100, "theta": last.theta * 100, "alpha": last.alpha * 100,
                 "beta": last.beta * 100, "gamma": last.gamma * 100}
    return {
        "attention": latest.inst_attention,          # instant, percent
        "relaxation": latest.inst_relaxation,        # instant, percent
        "attentionRel": latest.rel_attention,        # relative to the calibration, percent
        "relaxationRel": latest.rel_relaxation,      # relative to the calibration, percent
        "calibrated": emotions.calibration_finished(),
        "calibrationPercent": emotions.get_calibration_percents(),
        "artifact": emotions.is_both_sides_artifacted(),
        "bands": bands,
    }


def switch_to_contact():
    """Stops the signal and starts the resistance measurement."""
    global mode, emotions, last_resist_at
    last_resist_at = time.monotonic()   # start the silence timer from now
    with sensor_lock:
        if mode == MODE_CONTACT:
            return
        sensor.signalDataReceived = None
        run_command("StopSignal", SensorCommand.StopSignal)
        with lock:
            pending.clear()
            history.clear()
            bipolar_pending.clear()
        emotions = None
        sensor.resistDataReceived = on_resist
        run_command("StartResist", SensorCommand.StartResist)
        mode = MODE_CONTACT
        log("Contact check: measuring electrode resistance. The signal is not streaming.")


def switch_to_signal():
    """Stops the resistance measurement and starts the signal."""
    global mode, emotions, last_sample_at
    with sensor_lock:
        if mode == MODE_SIGNAL:
            return
        if sensor.is_supported_command(SensorCommand.StopResist):
            sensor.exec_command(SensorCommand.StopResist)
        sensor.resistDataReceived = None
        with lock:
            pending.clear()
            history.clear()
            bipolar_pending.clear()
        emotions = make_emotions()
        last_sample_at = time.monotonic()   # start the silence timer from now, not from the last session
        sensor.signalDataReceived = on_signal
        run_command("StartSignal", SensorCommand.StartSignal)
        mode = MODE_SIGNAL
        log("Signal: streaming filtered EEG to the backend.")


def connect_headband():
    """Scans until the headband is found, connects, and starts the contact check. Returns the sensor."""
    global fs, history, sensor, mode, battery_percent, battery_sent, last_resist_at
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

    sensor = scanner.create_sensor(found[0])
    last_resist_at = time.monotonic()   # start the silence timer from the connection
    fs = freq_to_hz(sensor.sampling_frequency)
    history = deque(maxlen=WINDOW_SEC * fs)
    log(f"Connected to {sensor.name} at {fs} Hz.")

    # battery level: the SDK calls on_battery when it changes. Read the current level once as well
    battery_sent = None
    sensor.batteryChanged = on_battery
    try:
        on_battery(sensor, sensor.batt_power)
    except Exception as error:
        log(f"Could not read the battery level: {error}")

    # the start mode is contact: resistance first, signal only after the user continues
    with sensor_lock:
        sensor.signalDataReceived = None
        sensor.resistDataReceived = on_resist
        try:
            run_command("StartResist", SensorCommand.StartResist)
            log("Contact check: measuring electrode resistance.")
        except Exception as error:
            log(f"Could not start the electrode resistance check ({error}). The contact page will show no values.")
        mode = MODE_CONTACT
    return sensor


async def send_samples_and_quality(ws):
    """In contact mode, sends resistance once a second. In signal mode, sends filtered samples and quality."""
    last_quality = 0.0
    last_resist = 0.0
    last_mental = 0.0
    artifact_active = False   # an artifact is on (active true sent, active false not yet)
    artifact_looking = False  # the signal looked like an artifact on the last check
    artifact_started = -99.0  # when the last artifact started
    artifact_last_seen = 0.0  # last time the signal looked like an artifact
    global battery_sent
    while True:
        await asyncio.sleep(SEND_EVERY_SEC)

        # in signal mode the samples arrive continuously, so a long silence means the headband has gone
        if mode == MODE_SIGNAL and time.monotonic() - last_sample_at > HEADBAND_SILENT_SEC:
            raise HeadbandLost(f"no samples for {HEADBAND_SILENT_SEC} s")
        if mode == MODE_CONTACT and time.monotonic() - last_resist_at > CONTACT_SILENT_SEC:
            raise HeadbandLost(f"no resistance readings for {CONTACT_SILENT_SEC} s")

        # the battery is sent in both modes, but only when the level changes
        if battery_percent is not None and battery_percent != battery_sent:
            battery_sent = battery_percent
            await ws.send(json.dumps({"type": "battery", "payload": {"percent": battery_percent}}))

        if mode == MODE_CONTACT:
            now = time.monotonic()
            if now - last_resist >= RESIST_EVERY_SEC:
                last_resist = now
                with lock:
                    resist = {name: latest_resist.get(name) for name in CHANNELS}
                if latest_resist:
                    await ws.send(json.dumps({"type": "resistance", "payload": resist}))
            continue

        with lock:
            new = pending[:]
            pending.clear()
            # the band-pass needs a full second of history before it gives usable output
            window = np.array(history) if len(history) >= fs else None

        if window is None:
            continue  # still warming up, so the new samples are dropped rather than sent unfiltered

        filtered = bandpass(window)
        if new:
            count = min(len(new), len(filtered))
            await ws.send(json.dumps({"type": "eeg_samples", "payload": filtered[-count:].tolist()}))

        # attention and relaxation (Emotions library), fed the bipolar pairs collected since the last pass
        with lock:
            pairs = bipolar_pending[:]
            bipolar_pending.clear()
        if emotions is not None:
            try:
                if pairs:
                    feed_emotions(pairs)
                now_mental = time.monotonic()
                if now_mental - last_mental >= MENTAL_EVERY_SEC:
                    last_mental = now_mental
                    estimate = read_mental_state()
                    if estimate is not None:
                        await ws.send(json.dumps({"type": "mental_state", "payload": estimate}))
            except Exception as error:
                log(f"Emotions library error: {error}")

        # One artifact detector for the dashboard and the games (blink, movement or jaw): peak-to-peak over the
        # last ARTIFACT_WINDOW_SEC above ARTIFACT_UV on any channel. Each artifact start is sent once as
        # active true, which is also the games' press. active false is sent once the signal has been clear
        # for ARTIFACT_HOLD_SEC, which is when the dashboard's "artifact" state ends.
        recent = filtered[-int(ARTIFACT_WINDOW_SEC * fs):]
        looks_like_artifact = bool((recent.max(axis=0) - recent.min(axis=0)).max() > ARTIFACT_UV)
        now = time.monotonic()
        if looks_like_artifact and not artifact_looking and now - artifact_started >= ARTIFACT_REFRACTORY_SEC:
            artifact_started = now
            artifact_active = True
            await ws.send(json.dumps({"type": "artifact_event", "payload": {"label": "artifact", "active": True}}))
        artifact_looking = looks_like_artifact

        if looks_like_artifact:
            artifact_last_seen = now
        elif artifact_active and now - artifact_last_seen >= ARTIFACT_HOLD_SEC:
            # the signal has been clear long enough: the artifact is over
            artifact_active = False
            await ws.send(json.dumps({"type": "artifact_event", "payload": {"label": "artifact", "active": False}}))

        now = time.monotonic()
        if now - last_quality >= QUALITY_EVERY_SEC:
            last_quality = now
            labels, rms = channel_quality(filtered[-fs:])
            await ws.send(json.dumps({
                "type": "signal_quality",
                "payload": {"quality": labels, "rms": rms},
            }))


async def read_commands(ws):
    """The backend asks for a mode. Switch the headband, then tell the backend which mode it's in."""
    global emotions
    async for text in ws:
        try:
            message = json.loads(text)
        except ValueError:
            continue
        if message.get("command") == "start_calibration":
            # calibration needs the signal, because it is measured from the signal
            if mode != MODE_SIGNAL or emotions is None:
                await ws.send(json.dumps({
                    "type": "error",
                    "payload": {"message": "Calibration needs the signal running. Continue to the dashboard first."},
                }))
            else:
                # a fresh library each time, so the progress starts again from 0%
                emotions = make_emotions()
                emotions.start_calibration()
                log(f"Calibration started ({CALIBRATION_SEC} s of clean signal): sit still, eyes open, and think of nothing.")
            continue

        if message.get("command") == "cancel_calibration":
            # a fresh library that is not calibrating: the progress and any baseline are dropped
            if emotions is not None:
                emotions = make_emotions()
                log("Calibration cancelled.")
            continue

        target = COMMAND_TO_MODE.get(message.get("command"))
        if target is None:
            continue

        log(f"Backend asked for {target} mode.")
        try:
            if target == MODE_SIGNAL:
                await asyncio.to_thread(switch_to_signal)
            else:
                await asyncio.to_thread(switch_to_contact)
        except Exception as error:
            log(f"Could not switch to {target} mode: {error}")
            await ws.send(json.dumps({
                "type": "error",
                "payload": {"message": f"Could not switch the headset to {target} mode: {error}"},
            }))
            continue
        await ws.send(json.dumps({"type": "headset_mode", "payload": {"mode": mode}}))


async def run_session(_sensor):
    async with websockets.connect(BACKEND_URL, max_size=None) as ws:
        log("Connected to the backend.")
        await ws.send(json.dumps({
            "type": "headset_status",
            "payload": {"status": "connected", "channels": CHANNELS, "sampleRate": fs},
        }))
        await ws.send(json.dumps({"type": "headset_mode", "payload": {"mode": mode}}))
        sender = asyncio.create_task(send_samples_and_quality(ws))
        reader = asyncio.create_task(read_commands(ws))
        done, pending_tasks = await asyncio.wait({sender, reader}, return_when=asyncio.FIRST_COMPLETED)
        for task in pending_tasks:
            task.cancel()
        for task in done:
            task.result()  # raises if the connection dropped


async def main():
    if RECORD_RAW:
        open_raw_recording()
    headband = await asyncio.to_thread(connect_headband)
    while True:
        try:
            await run_session(headband)
        except HeadbandLost as error:
            log(f"Headband lost ({error}). Turn it on and keep it nearby. Scanning again.")
            # the backend connection has closed, so the dashboard shows the headset as disconnected.
            # Detach the old headband's callbacks so it can't feed stale samples, then scan for it again.
            try:
                headband.signalDataReceived = None
                headband.resistDataReceived = None
            except Exception:
                pass
            headband = await asyncio.to_thread(connect_headband)
            continue
        except websockets.exceptions.ConnectionClosed:
            log("Lost the backend connection. Reconnecting.")
        except (OSError, websockets.exceptions.WebSocketException) as error:
            log(f"Backend not reachable ({error}). Retrying in {RECONNECT_SEC} s. Start the backend if it is not running.")
        await asyncio.sleep(RECONNECT_SEC)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log("Stopped.")
