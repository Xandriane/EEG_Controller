import argparse
import asyncio
import json
import time

import numpy as np
import websockets

BACKEND_URL = "ws://127.0.0.1:8001/ws/app"
CHANNELS = ["O1", "O2", "T3", "T4"]
FS = 250
SEND_EVERY_SEC = 0.1
QUALITY_EVERY_SEC = 1.0
RESIST_EVERY_SEC = 1.0
MENTAL_EVERY_SEC = 0.5
RECONNECT_SEC = 3
BLINK_EVERY_SEC = 4.0
ARTIFACT_HOLD_SEC = 0.5
MODE_CONTACT = "contact"
MODE_SIGNAL = "signal"
COMMAND_TO_MODE = {"start_contact_check": MODE_CONTACT, "start_signal": MODE_SIGNAL}

rng = np.random.default_rng()
PHASES = rng.uniform(0, 2 * np.pi, len(CHANNELS))


class State:
    def __init__(self, flat, noisy, calibration_sec):
        self.flat = flat
        self.noisy = noisy
        self.calibration_sec = calibration_sec
        self.mode = MODE_CONTACT
        self.calibrating_since = None
        self.calibrated = False
        self.battery = 82


def log(text):
    print(time.strftime("%H:%M:%S"), text, flush=True)


def send(ws, message_type, payload):
    return ws.send(json.dumps({"type": message_type, "payload": payload}))


def make_samples(start_index, count, flat, noisy):
    n = np.arange(start_index, start_index + count)
    t = n / FS
    out = np.zeros((count, len(CHANNELS)))
    for c, name in enumerate(CHANNELS):
        if name in flat:
            out[:, c] = rng.normal(0, 0.1, count)
            continue
        alpha = 20 * np.sin(2 * np.pi * 10 * t + PHASES[c])
        beta = 6 * np.sin(2 * np.pi * 20 * t + 2 * PHASES[c])
        noise = rng.normal(0, 80 if name in noisy else 5, count)
        out[:, c] = alpha + beta + noise
        if name in ("O1", "O2"):
            since_blink = (t % BLINK_EVERY_SEC) - 1.0
            out[:, c] += 350 * np.exp(-(since_blink ** 2) / (2 * 0.08 ** 2))
    return out


def channel_quality(last_second):
    rms = np.sqrt((last_second ** 2).mean(axis=0))
    ptp = last_second.max(axis=0) - last_second.min(axis=0)
    labels = []
    for r, p in zip(rms, ptp):
        if r < 0.5:
            labels.append("flat")
        elif p > 150 or r > 50:
            labels.append("noisy")
        else:
            labels.append("good")
    return labels, [round(float(r), 2) for r in rms]


def resistance(state):
    values = {}
    for name in CHANNELS:
        if name in state.flat:
            values[name] = None
        elif name in state.noisy:
            values[name] = float(rng.uniform(900_000, 1_500_000))
        else:
            values[name] = float(rng.uniform(80_000, 300_000))
    return values


def mental_state(state, t):
    attention = 50 + 25 * np.sin(t / 7)
    relaxation = 45 + 25 * np.sin(t / 11 + 1)
    percent = 0
    if state.calibrating_since is not None:
        elapsed = time.monotonic() - state.calibrating_since
        percent = int(min(100, elapsed / state.calibration_sec * 100))
        if percent >= 100:
            state.calibrated = True
            state.calibrating_since = None
            log("Calibration finished.")
    if state.calibrated:
        percent = 100
    return {
        "attention": float(attention),
        "relaxation": float(relaxation),
        "attentionRel": float(np.clip(attention * 0.9, 0, 100)),
        "relaxationRel": float(np.clip(relaxation * 0.9, 0, 100)),
        "calibrated": state.calibrated,
        "calibrationPercent": percent,
        "artifact": False,
        "bands": {"delta": 12.0, "theta": 14.0, "alpha": 32.0, "beta": 30.0, "gamma": 12.0},
    }


async def send_data(ws, state):
    per_batch = int(FS * SEND_EVERY_SEC)
    history = np.zeros((FS, len(CHANNELS)))
    index = 0
    started = time.monotonic()
    last = {"quality": 0.0, "resist": 0.0, "mental": 0.0}
    artifact_until = 0.0
    artifact_active = False
    next_tick = time.monotonic()
    await send(ws, "battery", {"percent": state.battery})
    while True:
        next_tick += SEND_EVERY_SEC
        await asyncio.sleep(max(0, next_tick - time.monotonic()))
        now = time.monotonic()

        if state.mode == MODE_CONTACT:
            if now - last["resist"] >= RESIST_EVERY_SEC:
                last["resist"] = now
                await send(ws, "resistance", resistance(state))
            continue

        batch = make_samples(index, per_batch, state.flat, state.noisy)
        index += per_batch
        history = np.vstack([history, batch])[-FS:]
        await send(ws, "eeg_samples", batch.tolist())

        peak = np.abs(batch[:, :2]).max()
        if peak > 250:
            if not artifact_active:
                artifact_active = True
                await send(ws, "artifact_event", {"label": "artifact", "active": True})
            artifact_until = now + ARTIFACT_HOLD_SEC
        elif artifact_active and now > artifact_until:
            artifact_active = False
            await send(ws, "artifact_event", {"label": "artifact", "active": False})

        if now - last["quality"] >= QUALITY_EVERY_SEC:
            last["quality"] = now
            labels, rms = channel_quality(history)
            await send(ws, "signal_quality", {"quality": labels, "rms": rms})
        if now - last["mental"] >= MENTAL_EVERY_SEC:
            last["mental"] = now
            await send(ws, "mental_state", mental_state(state, now - started))


async def read_commands(ws, state):
    async for text in ws:
        try:
            message = json.loads(text)
        except ValueError:
            continue
        command = message.get("command")
        if command in COMMAND_TO_MODE:
            state.mode = COMMAND_TO_MODE[command]
            log(f"Switched to {state.mode} mode.")
            await send(ws, "headset_mode", {"mode": state.mode})
        elif command == "start_calibration":
            if state.mode != MODE_SIGNAL:
                await send(ws, "error", {"message": "Calibration needs the signal running."})
            else:
                state.calibrated = False
                state.calibrating_since = time.monotonic()
                log(f"Calibration started ({state.calibration_sec} s).")
        elif command == "cancel_calibration":
            state.calibrated = False
            state.calibrating_since = None
            log("Calibration cancelled.")
        elif command:
            log(f"Backend command: {command}")


async def run_session(state):
    async with websockets.connect(BACKEND_URL, max_size=None) as ws:
        log("Connected to the backend (fake headband).")
        await send(ws, "headset_status", {"status": "connected", "channels": CHANNELS, "sampleRate": FS})
        await send(ws, "headset_mode", {"mode": state.mode})
        sender = asyncio.create_task(send_data(ws, state))
        reader = asyncio.create_task(read_commands(ws, state))
        done, waiting = await asyncio.wait({sender, reader}, return_when=asyncio.FIRST_COMPLETED)
        for task in waiting:
            task.cancel()
        for task in done:
            task.result()


async def main(state):
    while True:
        try:
            await run_session(state)
        except websockets.exceptions.ConnectionClosed:
            log("Lost the backend connection. Reconnecting.")
        except (OSError, websockets.exceptions.WebSocketException) as error:
            log(f"Backend not reachable ({error}). Retrying in {RECONNECT_SEC} s.")
        await asyncio.sleep(RECONNECT_SEC)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Sends fake headband data to the backend, no headband needed.")
    parser.add_argument("--flat", nargs="*", default=[], choices=CHANNELS, help="channels that read as no contact")
    parser.add_argument("--noisy", nargs="*", default=[], choices=CHANNELS, help="channels that read as noisy")
    parser.add_argument("--calibration-sec", type=float, default=10, help="how long the fake calibration takes")
    args = parser.parse_args()
    try:
        asyncio.run(main(State(set(args.flat), set(args.noisy), args.calibration_sec)))
    except KeyboardInterrupt:
        log("Stopped.")
