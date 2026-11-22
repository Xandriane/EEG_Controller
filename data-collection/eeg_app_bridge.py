# ===========================================================================
# EEG app bridge: sends BrainBit 2 headband data to the backend, so the
# frontend dashboard shows the live headset.
#
# It gathers data the same way as Continuous-Testing.py: scan for the headband,
# connect, start the signal, and read each sample. Values are converted from
# volts to microvolts, and the same 1-40 Hz band-pass is applied to remove drift
# and mains hum. The filtered samples and electrode quality go to the backend
# at /ws/app. Instead of saving a CSV and drawing a graph, the data goes to the
# frontend.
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
CHANNELS = ["O1", "O2", "T3", "T4"]
TO_MICROVOLTS = 1e6     # SDK reports volts. Same as Continuous-Testing.py
DISPLAY_BAND = (1.0, 40.0)  # same display filter as Continuous-Testing.py (removes drift and 60 Hz hum)
ARTIFACT_UV = 150       # peak-to-peak µV in 1 s that counts as blink or movement
WINDOW_SEC = 4          # rolling window the band-pass runs over
SEND_EVERY_SEC = 0.1    # how often sample batches go to the backend
QUALITY_EVERY_SEC = 1.0 # how often electrode quality is sent
RECONNECT_SEC = 3       # wait before trying the backend again
SCAN_SECONDS = 10       # same scan length as Continuous-Testing.py

# === Shared state (the SDK calls on_signal from its own thread, so use a lock) ===
lock = threading.Lock()
pending = []            # new filtered-input samples (µV) not yet sent
history = deque()       # rolling window of raw µV samples, the band-pass runs over this
fs = 250                # replaced with the headband's real rate once connected


def log(text):
    print(time.strftime("%H:%M:%S"), text, flush=True)


def freq_to_hz(freq):
    # sampling_frequency comes back as an enum like FrequencyHz250
    match = re.search(r"(\d+)", str(freq))
    return int(match.group(1)) if match else 250


def on_signal(sensor, data):
    with lock:
        for s in data:
            samples = [float(v) * TO_MICROVOLTS for v in s.Samples]
            if len(samples) != len(CHANNELS):
                continue
            pending.append(samples)
            history.append(samples)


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


def connect_headband():
    """Scans until the headband is found, then connects and starts the signal. Returns the sensor."""
    global fs, history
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
    sensor.signalDataReceived = on_signal
    sensor.exec_command(SensorCommand.StartSignal)
    return sensor


async def send_samples_and_quality(ws):
    """Sends filtered sample batches often and electrode quality once a second."""
    last_quality = 0.0
    while True:
        await asyncio.sleep(SEND_EVERY_SEC)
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

        now = time.monotonic()
        if now - last_quality >= QUALITY_EVERY_SEC:
            last_quality = now
            labels, rms = channel_quality(filtered[-fs:])
            await ws.send(json.dumps({
                "type": "signal_quality",
                "payload": {"quality": labels, "rms": rms},
            }))


async def read_commands(ws):
    """The backend sends start or stop commands. Log them. Streaming continues either way."""
    async for text in ws:
        try:
            message = json.loads(text)
        except ValueError:
            continue
        if "command" in message:
            log(f"Backend command: {message['command']}")


async def run_session(sensor):
    async with websockets.connect(BACKEND_URL, max_size=None) as ws:
        log("Connected to the backend.")
        await ws.send(json.dumps({
            "type": "headset_status",
            "payload": {"status": "connected", "channels": CHANNELS, "sampleRate": fs},
        }))
        sender = asyncio.create_task(send_samples_and_quality(ws))
        reader = asyncio.create_task(read_commands(ws))
        done, pending_tasks = await asyncio.wait({sender, reader}, return_when=asyncio.FIRST_COMPLETED)
        for task in pending_tasks:
            task.cancel()
        for task in done:
            task.result()  # raises if the connection dropped


async def main():
    sensor = await asyncio.to_thread(connect_headband)
    while True:
        try:
            await run_session(sensor)
        except (OSError, websockets.exceptions.WebSocketException) as error:
            log(f"Backend not reachable ({error}). Retrying in {RECONNECT_SEC} s. Start the backend if it is not running.")
        except websockets.exceptions.ConnectionClosed:
            log("Lost the backend connection. Reconnecting.")
        await asyncio.sleep(RECONNECT_SEC)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log("Stopped.")
