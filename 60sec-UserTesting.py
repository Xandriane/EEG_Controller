import csv, re, threading, time
from collections import deque
from datetime import datetime

import numpy as np
import matplotlib.pyplot as plt
from neurosdk.scanner import Scanner
from neurosdk.cmn_types import SensorFamily, SensorCommand

# ---------------------------------------------------------------------------
# Recording protocol: (seconds, short label, what the user should do)
# Edit this list to change what the participant is told to focus on.
# ---------------------------------------------------------------------------
PHASES = [
    (120, "Relax - eyes OPEN",
     "Sit still and look at one fixed point. Breathe normally and try not to blink much."),
    (120, "Relax - eyes CLOSED",
     "Close your eyes and let your mind drift. Don't try to think of anything in particular."),
    (120, "FOCUS - mental math",
     "Open your eyes. Count backwards from 300 by 7s in your head: 300, 293, 286, ..."),
]

WINDOW_SECONDS = 1      # how many seconds of signal the live graph shows
PLOT_REFRESH = 0.01     # seconds between graph redraws

# ---------------------------------------------------------------------------
# Shared state (the SDK calls on_signal from its own thread, so use a lock)
# ---------------------------------------------------------------------------
lock = threading.Lock()
rows = []
plot_buf = deque()
current_phase = {"label": "setup"}
start_time = None

def on_signal(sensor, data):
    now = time.time()
    elapsed = round(now - start_time, 3) if start_time else 0.0
    with lock:
        for s in data:
            samples = list(s.Samples)
            rows.append([elapsed, current_phase["label"], s.PackNum, s.Marker] + samples)
            plot_buf.append(samples)

def ask_participant_name():
    while True:
        name = input("Enter participant name: ").strip()
        safe = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_")
        if safe:
            return name, safe
        print("Please enter a name using letters or numbers.")

def freq_to_hz(freq):
    # sampling_frequency comes back as an enum like FrequencyHz250
    match = re.search(r"(\d+)", str(freq))
    return int(match.group(1)) if match else 250

def channel_names(sensor, n):
    try:
        names = [c.Name for c in sensor.supported_channels]
        if len(names) == n:
            return names
    except Exception:
        pass
    return [f"ch{i + 1}" for i in range(n)]

def make_plot(names, title):
    plt.ion()
    fig, axes = plt.subplots(len(names), 1, sharex=True, figsize=(10, 2 * len(names)))
    axes = np.atleast_1d(axes)
    lines = []
    for ax, name in zip(axes, names):
        (line,) = ax.plot([], [], linewidth=0.8)
        ax.set_ylabel(f"{name}\n(µV)")
        ax.set_xlim(-WINDOW_SECONDS, 0)
        ax.axhline(0, color="gray", linewidth=0.5)
        lines.append(line)
    axes[-1].set_xlabel("seconds (0 = now)")
    fig.suptitle(title)
    fig.tight_layout()
    return fig, axes, lines

def update_plot(fig, axes, lines, snapshot, fs, title):
    data = np.array(snapshot) * 1e6            # volts -> microvolts
    data = data - data.mean(axis=0)            # remove offset for DISPLAY only
    t = (np.arange(len(data)) - len(data)) / fs
    for i, (ax, line) in enumerate(zip(axes, lines)):
        line.set_data(t, data[:, i])
        ax.relim()
        ax.autoscale_view(scalex=False, scaley=True)
    fig.suptitle(title)
    fig.canvas.draw_idle()
    plt.pause(PLOT_REFRESH)

def save_csv(path, sensor):
    with lock:
        data = list(rows)
    if not data:
        print("No samples received, nothing saved.")
        return
    n_ch = len(data[0]) - 4
    header = ["time_s", "phase", "pack", "marker"] + channel_names(sensor, n_ch)
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(data)
    print(f"Saved {len(data)} samples to {path}")

# ---------------------------------------------------------------------------
# 1. Participant name -> file name
# ---------------------------------------------------------------------------
display_name, safe_name = ask_participant_name()
stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
csv_path = f"{safe_name}_eeg_{stamp}.csv"
print(f"Data will be saved to: {csv_path}\n")

# ---------------------------------------------------------------------------
# 2. Find and connect to the headband
# ---------------------------------------------------------------------------
scanner = Scanner([SensorFamily.LEBrainBit2])

found = []
for attempt in range(3):
    print(f"Scanning for headband (attempt {attempt + 1}/3)...")
    scanner.start()
    time.sleep(10)
    scanner.stop()
    found = scanner.sensors()
    if found:
        break
    print("Scan", attempt + 1, "found nothing, retrying...")

if not found:
    raise SystemExit("Headband not found after 3 scans")

sensor = scanner.create_sensor(found[0])
print("Connected:", sensor.name, sensor.state)
print("Sampling frequency:", sensor.sampling_frequency)
print("Supported commands:", sensor.commands)
print("Supported features:", sensor.features)

fs = freq_to_hz(sensor.sampling_frequency)
plot_buf = deque(maxlen=WINDOW_SECONDS * fs)

# ---------------------------------------------------------------------------
# 3. Instructions before recording
# ---------------------------------------------------------------------------
total = sum(p[0] for p in PHASES)
print("\n" + "=" * 60)
print(f"  Recording session for {display_name}  ({total} seconds)")
print("=" * 60)
print("Before we start:")
print("  - Sit comfortably and keep your head and jaw relaxed.")
print("  - Avoid talking, chewing, or clenching your teeth.")
print("  - Follow the instruction shown for each phase.\n")
print("Phases:")
for dur, label, _ in PHASES:
    print(f"  {dur:3d}s  {label}")
input("\nPress Enter when the participant is ready...")

# ---------------------------------------------------------------------------
# 4. Record with live terminal prompts + live graph
# ---------------------------------------------------------------------------
sensor.signalDataReceived = on_signal
fig = axes = lines = None
plot_closed = False

try:
    sensor.exec_command(SensorCommand.StartSignal)
    start_time = time.time()

    for idx, (dur, label, instruction) in enumerate(PHASES, start=1):
        with lock:
            current_phase["label"] = label
        print("\n" + "-" * 60)
        print(f"  PHASE {idx}/{len(PHASES)}: {label}")
        print(f"  >> {instruction}")
        print("-" * 60)

        phase_end = time.time() + dur
        last_shown = None
        while time.time() < phase_end:
            remaining = int(phase_end - time.time()) + 1
            if remaining != last_shown:
                print(f"\r  {remaining:2d}s remaining ", end="", flush=True)
                last_shown = remaining

            with lock:
                snapshot = list(plot_buf)

            title = f"{display_name}  |  Phase {idx}: {label}"
            if snapshot and not plot_closed:
                if fig is None:
                    names = channel_names(sensor, len(snapshot[0]))
                    fig, axes, lines = make_plot(names, title)
                if plt.fignum_exists(fig.number):
                    update_plot(fig, axes, lines, snapshot, fs, title)
                else:
                    plot_closed = True
                    print("\n  (Graph window closed - still recording.)")
            else:
                time.sleep(PLOT_REFRESH)
        print()

    print("\nRecording complete. You can relax now.")

except KeyboardInterrupt:
    print("\nStopped early by user - saving what was recorded.")

finally:
    try:
        sensor.exec_command(SensorCommand.StopSignal)
    except Exception:
        pass
    try:
        sensor.disconnect()
    except Exception:
        pass
    save_csv(csv_path, sensor)

if fig is not None and plt.fignum_exists(fig.number):
    print("Close the graph window to exit.")
    plt.ioff()
    plt.show()