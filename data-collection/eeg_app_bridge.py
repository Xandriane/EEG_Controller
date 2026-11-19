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
import json
import re
import threading
import time
from collections import deque

import numpy as np
import websockets
from neurosdk.scanner import Scanner
from neurosdk.cmn_types import SensorFamily, SensorCommand

# === Settings (same values as Continuous-Testing.py where they overlap) ===
BACKEND_URL = "ws://127.0.0.1:8001/ws/app"
CHANNELS = ["O1", "O2", "T3", "T4"]   # the names the frontend shows, in the order it expects
# Which electrode the SDK puts at each position in its sample and resistance data, found by touching
# each electrode and watching which value changed. Position 0 is back right, 1 left side, 2 right side,
# 3 back left. The SDK's own channel names don't match this headband's physical layout.
SDK_CHANNEL_ORDER = ["O2", "T3", "T4", "O1"]
TO_MICROVOLTS = 1e6     # SDK reports volts. Same as Continuous-Testing.py
DISPLAY_BAND = (1.0, 40.0)  # same display filter as Continuous-Testing.py (removes drift and 60 Hz hum)
# Peak-to-peak µV over the last half second that counts as an artifact. Continuous-Testing.py uses 150,
# but on recorded sessions that fires during normal eyes-open rest several times a second. 800 µV is set
# from those recordings (about 0.5 per minute with eyes closed, 4-5 per minute with eyes open). Tune on a live session.
ARTIFACT_UV = 800
ARTIFACT_MIN_GAP_SEC = 1.5   # fewest seconds between the start of two artifacts (stops one burst counting many times)
ARTIFACT_HOLD_SEC = 0.5      # the artifact stays "on" until the signal has been clear this long
WINDOW_SEC = 4          # rolling window the band-pass runs over
SEND_EVERY_SEC = 0.1    # how often sample batches go to the backend
QUALITY_EVERY_SEC = 1.0 # how often electrode quality is sent
RESIST_EVERY_SEC = 1.0  # how often electrode resistance (ohms) is sent in contact mode
RECONNECT_SEC = 3       # wait before trying the backend again
SCAN_SECONDS = 10       # same scan length as Continuous-Testing.py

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


def on_signal(_sensor, data):
    with lock:
        for s in data:
            raw = [float(v) * TO_MICROVOLTS for v in s.Samples]
            if len(raw) != len(SDK_CHANNEL_ORDER):
                continue
            named = by_channel_name(raw)
            samples = [named[name] for name in CHANNELS]   # frontend order: O1, O2, T3, T4
            pending.append(samples)
            history.append(samples)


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


def switch_to_contact():
    """Stops the signal and starts the resistance measurement."""
    global mode
    with sensor_lock:
        if mode == MODE_CONTACT:
            return
        sensor.signalDataReceived = None
        run_command("StopSignal", SensorCommand.StopSignal)
        with lock:
            pending.clear()
            history.clear()
        sensor.resistDataReceived = on_resist
        run_command("StartResist", SensorCommand.StartResist)
        mode = MODE_CONTACT
        log("Contact check: measuring electrode resistance. The signal is not streaming.")


def switch_to_signal():
    """Stops the resistance measurement and starts the signal."""
    global mode
    with sensor_lock:
        if mode == MODE_SIGNAL:
            return
        if sensor.is_supported_command(SensorCommand.StopResist):
            sensor.exec_command(SensorCommand.StopResist)
        sensor.resistDataReceived = None
        with lock:
            pending.clear()
            history.clear()
        sensor.signalDataReceived = on_signal
        run_command("StartSignal", SensorCommand.StartSignal)
        mode = MODE_SIGNAL
        log("Signal: streaming filtered EEG to the backend.")


def connect_headband():
    """Scans until the headband is found, connects, and starts the contact check. Returns the sensor."""
    global fs, history, sensor, mode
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
    fs = freq_to_hz(sensor.sampling_frequency)
    history = deque(maxlen=WINDOW_SEC * fs)
    log(f"Connected to {sensor.name} at {fs} Hz.")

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
    artifact_active = False   # an artifact is currently on (sent to the backend as active: true)
    artifact_started = 0.0    # when the last artifact started
    artifact_last_seen = 0.0  # last time the signal looked like an artifact
    while True:
        await asyncio.sleep(SEND_EVERY_SEC)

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

        # artifact (blink, movement or jaw), the same rule as Continuous-Testing.py: peak-to-peak over the
        # last half second above ARTIFACT_UV on any channel. One message when an artifact starts
        recent = filtered[-fs // 2:]
        looks_like_artifact = bool((recent.max(axis=0) - recent.min(axis=0)).max() > ARTIFACT_UV)
        now = time.monotonic()
        if looks_like_artifact:
            artifact_last_seen = now
            if not artifact_active and now - artifact_started >= ARTIFACT_MIN_GAP_SEC:
                # an artifact starts: tell the backend it's on
                artifact_active = True
                artifact_started = now
                await ws.send(json.dumps({"type": "artifact_event", "payload": {"label": "artifact", "active": True}}))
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
    async for text in ws:
        try:
            message = json.loads(text)
        except ValueError:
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
    headband = await asyncio.to_thread(connect_headband)
    while True:
        try:
            await run_session(headband)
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
