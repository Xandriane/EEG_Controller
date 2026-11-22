# ===========================================================================
# Author: Alex Mari Quinto - xandriane
# Usage: py .\Continuous-Testing.py
#        py .\Continuous-Testing.py [name].csv  (to convert an old CSV to EDF)
#
# Description: 
#   Records EEG from a BrainBit 2 headband, visualizing samples/changes in graph
#   format and saving it all to a CSV file
#
# Order of Operations:
#   0. Checks if matplotlib can open a live graph window
#   1. Asks for participant's name & how long to record for in minutes
#   2. Scans for headband over Bluetooth and connects or stops script if unfound
#   3. Prints instructions for the user and waits for you to press Enter
#   4. Streams data until time limit or until manually stopped
#       - Saves every sample to CSV file as it arrives
#       - Draws live graph (raw EEG, brain rhythms, status, trend)
#       - Walks participant through the guided phases
#   5. Finally stops the headband, disconnects and closes the CSV
#   6. Converts the finished CSV into an EDF+ file (phases & markers become EDF annotations)
#
# To stop at anytime: Press q in the graph, close the graph window or 
# press Ctrl+C in the terminal. Data recorded is always saved locally.
# ===========================================================================

# === Standard Python modules (comes with Python, nothing to install) ===
import csv, re, sys, textwrap, threading, time, traceback
from collections import deque
from datetime import datetime

# === Installed libraries ===
import numpy as np
import matplotlib
import matplotlib.pyplot as plt
from matplotlib.gridspec import GridSpec
from neurosdk.scanner import Scanner
from neurosdk.cmn_types import SensorFamily, SensorCommand

# === Optional: Needed for EDF export (pip install pyedflib) ===
# If it's missing, script still records - just skips EDF
try: 
    import pyedflib
    from pyedflib import highlevel
except ImportError:
    pyedflib = highlevel = None

# ===========================================================================
# SETTINGS - edit these as needed
# ===========================================================================

# Guided part that runs once at the start: (seconds, label, instruction).
# Set GUIDED_INTRO = [] to skip it and go straight to free recording.
GUIDED_INTRO = [
    (180, "Calibration", 
     "Get yourself situated, relaxed, and see your brainwaves"),
    (60, "Eyes open (baseline)",
     "Sit still and look at one fixed point. Breathe normally, try not to blink much."),
    (60, "Eyes closed",
     "Close your eyes and let your mind drift. Don't think of anything in particular."),
    (360, "Focus task",
     "Open your eyes. Count backwards from 300 by 7s in your head: 300, 293, 286, ..."),
    (60, "Blinking",
     "Blink both of your eyes 20 times."), 
    (60, "Winking Left", 
     "Wink your left eye 20 times."), 
    (60, "Winking Right",
     "Wink your right eye 20 times."),
    (60, "Jaw Clench", 
     "Clench and then unclench your jaw 20 times."),
    (60, "Eye Move",
     "Move your eyes left to right 20 times."), 
    (120, "Rest", 
     "Take a break and reconvene with the proctor")
]
FREE_LABEL = "Free recording"

# Keys you can press in the graph window to label what the participant is doing
LABEL_KEYS = {
    "1": "Eyes open",
    "2": "Eyes closed",
    "3": "Focus task",
    "4": "Unfocus task",
    "5": "Blink", 
    "6": "Wink Left", 
    "7": "Wink Right",
    "8": "Jaw Clench",
    "9": "Eye Move",
    "0": "Rest",
}

TO_MICROVOLTS = 1e6     # SDK reports volts. Set to 1 if your values are already in µV.
WINDOW_SECONDS = 5      # seconds of signal shown in the live traces
ANALYSIS_SECONDS = 2    # seconds of signal used to compute brain rhythms
PLOT_REFRESH = 0.1      # seconds between graph updates
DISPLAY_BAND = (1.0, 40.0)  # display filter (removes drift and 60 Hz mains hum)
ARTIFACT_UV = 150       # peak-to-peak µV in 0.5 s that counts as blink/movement
SAVE_EDF = True

# (name, low Hz, high Hz, colour, plain-English meaning)
BANDS = [
    ("Delta", 1, 4, "#6c8ebf", "slow drift / movement"),
    ("Theta", 4, 8, "#a98be0", "drowsy, daydreaming"),
    ("Alpha", 8, 13, "#4fc3a1", "relaxed, eyes closed"),
    ("Beta", 13, 30, "#f2a541", "alert, focused thinking"),
    ("Gamma", 30, 40, "#e5625e", "often muscle tension"),
]
CHANNEL_COLORS = ["#58a6ff", "#3fb950", "#d2a8ff", "#ffa657", "#ff7b72", "#79c0ff"]

# ===========================================================================
# Shared state (the SDK calls on_signal from its own thread, so use a lock)
# ===========================================================================
lock = threading.Lock()
pending = []            # rows waiting to be written to the CSV
plot_buf = None
sample_count = 0
fs = 250
current = {"phase": "setup", "event": ""}
events = []             # (minutes, label, colour) for the trend chart
view = {"scale": 100.0}
run = {"guided": bool(GUIDED_INTRO)}
start_time = None

def on_signal(sensor, data):
    global sample_count
    with lock:
        for s in data:
            samples = list(s.Samples)
            t = round(sample_count / fs, 4)
            sample_count += 1
            pending.append([t, current["phase"], current["event"], s.PackNum, s.Marker] + samples)
            current["event"] = ""
            plot_buf.append(samples)

# ===========================================================================
# Helpers
# ===========================================================================
def ask_participant_name():
    while True:
        name = input("Enter participant name: ").strip()
        # swaps not a letter, digit, _ or - for _ so filename doesnt hate you
        safe = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_")
        if safe:
            return name, safe
        print("Please enter a name using letters or numbers.")

def ask_duration():
    raw = input("Recording length in minutes (press Enter for no limit): ").strip()
    if not raw:
        return None
    try:
        minutes = float(raw)
        if minutes > 0:
            return minutes * 60
    except ValueError:
        pass
    print("Not a valid number - recording with no time limit.")
    return None

def freq_to_hz(freq):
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

def fmt_time(sec):
    sec = int(sec)
    return f"{sec // 60:02d}:{sec % 60:02d}"

def set_phase(label, note=None, color="#8a93a6"):
    with lock:
        current["phase"] = label
    elapsed = time.time() - start_time
    events.append((elapsed / 60, label, color))
    print("\n" + "-" * 64)
    print(f"  [{fmt_time(elapsed)}]  {label}")
    if note:
        print(f"  >> {note}")
    print("-" * 64)

def bandpass(x, lo, hi):
    """FFT band-pass on (samples, channels), with reflect padding to avoid edge ripple."""
    pad = min(len(x) - 1, fs // 2)
    xp = np.pad(x - x.mean(axis=0), ((pad, pad), (0, 0)), mode="reflect")
    X = np.fft.rfft(xp, axis=0)
    f = np.fft.rfftfreq(len(xp), 1 / fs)
    X[(f < lo) | (f > hi)] = 0
    return np.fft.irfft(X, n=len(xp), axis=0)[pad:pad + len(x)]

def band_powers(x):
    """Share of total 1-40 Hz power in each band, averaged over channels."""
    w = np.hanning(len(x))[:, None]
    X = np.fft.rfft((x - x.mean(axis=0)) * w, axis=0)
    psd = (np.abs(X) ** 2).mean(axis=1)
    f = np.fft.rfftfreq(len(x), 1 / fs)
    p = np.array([psd[(f >= lo) & (f < hi)].sum() for _, lo, hi, _, _ in BANDS])
    return p / p.sum() if p.sum() > 0 else np.zeros(len(BANDS))

def channel_quality(filt_1s):
    rms = np.sqrt((filt_1s ** 2).mean(axis=0))
    ptp = filt_1s.max(axis=0) - filt_1s.min(axis=0)
    status = []
    for r, p in zip(rms, ptp):
        if r < 0.5:
            status.append(("flat", "#e5625e"))
        elif p > ARTIFACT_UV or r > 50:
            status.append(("noisy", "#f2a541"))
        else:
            status.append(("good", "#3fb950"))
    return rms, status

def interpret(rel, artifact, all_bad):
    """Rough plain-English reading of the current rhythms. Not a diagnosis."""
    if all_bad:
        return ("Check headband contact",
                "Signals are flat or very noisy. Adjust the band, moisten the "
                "electrodes, and make sure they touch skin.", "#e5625e")
    if artifact:
        return ("Blink / movement / jaw",
                "A big spike just happened. That's muscle or movement, not "
                "brain activity, so this moment is ignored in the rhythms.", "#f2a541")
    d = dict(zip([b[0] for b in BANDS], rel))
    if d["Alpha"] >= 0.25 and d["Alpha"] >= d["Beta"]:
        return ("Relaxed (alpha high)",
                "Alpha waves are strong. Typical when the eyes are closed or "
                "the person is calm and not concentrating.", "#4fc3a1")
    if d["Beta"] + d["Gamma"] >= 0.35:
        return ("Alert / thinking (beta high)",
                "Faster waves dominate. Typical during focus or mental effort. "
                "Very high values can also come from tense face or jaw muscles.", "#f2a541")
    if d["Theta"] >= 0.30:
        return ("Drowsy / drifting (theta high)",
                "Theta is elevated. Common when sleepy, zoning out, or deeply relaxed.",
                "#a98be0")
    return ("Mixed / baseline",
            "No single rhythm stands out. Normal for an awake, resting person.",
            "#8a93a6")

# ===========================================================================
# Helper for EDF 
# ===========================================================================
def remove_drift(x, rate, sec=10):
    k = int(sec * rate) | 1
    h = k // 2
    xp = np.pad(x, ((h, h), (0, 0)), mode="reflect")
    c = np.cumsum(np.vstack([np.zeros((1, x.shape[1])), xp]), axis=0)
    return x - (c[k:] - c[:-k]) / k

# ===========================================================================
# EDF Export 
# ===========================================================================
def csv_to_edf(csv_path, edf_path, patient="", start_dt=None):
    if pyedflib is None:
        print("pyedflib isn't installed, so no EDF was made. (pip install pyedflib)")
        return False
    
    # Read CSV back in: First 5 columbs are info & rest are channels
    with open(csv_path, newline="") as f:
        reader = csv.reader(f)
        labels = next(reader)[5:]
        rows = [r for r in reader if len(r) == len(labels) + 5]
    if len(rows) < 2:
        print("Not enough data in the CSV to make an EDF.")
        return False

    # Sampling rate = 1 /usual gap between time_s values
    times = np.array([float(r[0]) for r in rows[:1000]])
    rate = int(round(1 / np.median(np.diff(times))))
    
    # Annotations: one at every phase change, one at every marker
    annotations = []
    last_phase = None
    for r in rows:
        t, phase, event = float(r[0]), r[1], r[2]
        if phase != last_phase:
            annotations.append((t, phase))
            last_phase = phase
        if event:
            annotations.append((t, "marker"))
    
    # Channel data in µV. Blank cells become NaN, Anything non-finite then becomes 0
    data = np.array([[float(v) if v else np.nan for v in r[5:]] for r in rows], dtype=np.float64)
    data[~np.isfinite(data)] = 0.0
    data *= TO_MICROVOLTS

    # Caps at +/- 5000 µV. Real EEG and even big blinks are far smaller, so anything beyond
    # is a glitch. W/o this, one huge glitch would stretch a channel's range and cost precision
    # for the whole file (EDF only has 65,536 steps per channel)
    data = remove_drift(data, rate)
    np.clip(data, -5000, 5000, out=data)

    f = pyedflib.EdfWriter(edf_path, len(labels), file_type=pyedflib.FILETYPE_EDFPLUS)
    try:
        for i, name in enumerate(labels):
            # EDF stores each sample as a 16-bit integer scaled between physical_min & _max
            # so use each channel's real range (rounded to whole µV)
            lo, hi = float(np.floor(data[:, i].min())), float(np.ceil(data[:, i].max()))
            if lo == hi:
                lo, hi = lo - 1.0, hi + 1.0
            f.setSignalHeader(i, {
                "label": name[:16],
                "dimension": "uV",
                "sample_frequency": rate,
                "physical_min": lo, "physical_max": hi,
                "digital_min": -32768, "digital_max": 32767,
                "transducer": "", "prefilter": "HP:0.1Hz",
            })
        f.setPatientName(patient.replace(" ", "_"))
        f.setEquipment("BrainBit2")
        if start_dt is not None:
            f.setStartdatetime(start_dt.replace(microsecond=0))
        f.writeSamples([np.ascontiguousarray(data[:, i]) for i in range(len(labels))])
        for onset, text in annotations:
            f.writeAnnotation(float(onset), -1, text.encode("ascii", "replace").decode())
    finally:
        f.close()
    return True

# This'll make existing CSVs into EDFs 
def convert_existing(paths):
    for path in paths:
        stamp = re.search(r"(\d{8}_\d{6})", path)
        start = datetime.strptime(stamp.group(1), "%Y%m%d_%H%M%S") if stamp else None
        patient = path.split("_eeg_")[0].replace("\\", "/").split("/")[-1]
        out = re.sub(r"\.csv$", "", path, flags=re.I) + ".edf"
        try: 
            if csv_to_edf(path, out, patient, start):
                print(f"Saved {out}")
        except Exception:
            print(f"Couldn't convert {path}:")
            traceback.print_exc()

# ===========================================================================
# Graph
# ===========================================================================
def on_key(event):
    k = event.key
    if k in LABEL_KEYS:
        run["guided"] = False
        set_phase(LABEL_KEYS[k], "Labelled from keyboard.", "#58a6ff")
    elif k == "m":
        with lock:
            current["event"] = "marker"
        events.append(((time.time() - start_time) / 60, "marker", "#ffffff"))
        print(f"\n  [{fmt_time(time.time() - start_time)}]  * marker")
    elif k == "up":
        view["scale"] = max(10, view["scale"] / 1.5)
    elif k == "down":
        view["scale"] = min(2000, view["scale"] * 1.5)

def build_figure(names, participant):
    plt.style.use("dark_background")
    plt.rcParams.update({
        "font.size": 9,
        "figure.facecolor": "#0d1117",
        "axes.facecolor": "#161b22",
        "axes.edgecolor": "#30363d",
        "axes.labelcolor": "#c9d1d9",
        "xtick.color": "#8b949e",
        "ytick.color": "#8b949e",
        "grid.color": "#21262d",
    })
    plt.ion()
    fig = plt.figure(figsize=(14, 8.5))
    try:
        fig.canvas.manager.set_window_title(f"EEG - {participant}")
    except Exception:
        pass
    fig.canvas.mpl_connect("key_press_event", on_key)

    gs = GridSpec(3, 3, figure=fig, height_ratios=[1.1, 1.1, 0.9],
                  width_ratios=[1, 1, 0.85], hspace=0.55, wspace=0.3,
                  left=0.06, right=0.97, top=0.91, bottom=0.1)
    ax_eeg = fig.add_subplot(gs[0:2, 0:2])
    ax_bands = fig.add_subplot(gs[0, 2])
    ax_status = fig.add_subplot(gs[1, 2])
    ax_trend = fig.add_subplot(gs[2, :])

    for ax in (ax_eeg, ax_bands, ax_trend):
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

    # Live traces, stacked like a clinical EEG display
    lines = []
    for i in range(len(names)):
        (ln,) = ax_eeg.plot([], [], color=CHANNEL_COLORS[i % len(CHANNEL_COLORS)], linewidth=0.9)
        lines.append(ln)
    ax_eeg.set_xlim(-WINDOW_SECONDS, 0)
    ax_eeg.set_xlabel("seconds (0 = now)")
    ax_eeg.set_title("Live EEG", loc="left", fontsize=12, color="#e6edf3")
    ax_eeg.grid(True, axis="x")
    scale_text = ax_eeg.text(1.0, 1.01, "", transform=ax_eeg.transAxes,
                             ha="right", va="bottom", fontsize=8, color="#8b949e")

    # Brain rhythm bars
    bars = ax_bands.bar(range(len(BANDS)), [0] * len(BANDS),
                        color=[b[3] for b in BANDS], width=0.65)
    ax_bands.set_xticks(range(len(BANDS)))
    ax_bands.set_xticklabels([f"{b[0]}\n{b[1]}-{b[2]} Hz" for b in BANDS], fontsize=8)
    ax_bands.set_ylim(0, 100)
    ax_bands.set_ylabel("% of signal power")
    ax_bands.set_title("Brain rhythms right now", loc="left", fontsize=12, color="#e6edf3")
    ax_bands.grid(True, axis="y")
    ax_bands.set_axisbelow(True)
    bar_texts = [ax_bands.text(i, 0, "", ha="center", va="bottom", fontsize=8, color="#e6edf3")
                 for i in range(len(BANDS))]

    # Plain-English status panel
    ax_status.axis("off")
    st_title = ax_status.text(0, 1.0, "Waiting for data...", fontsize=13, fontweight="bold",
                              va="top", transform=ax_status.transAxes)
    st_desc = ax_status.text(0, 0.83, "", fontsize=9, va="top", color="#c9d1d9",
                             transform=ax_status.transAxes, linespacing=1.4)
    ax_status.text(0, 0.47, "Signal quality", fontsize=9, fontweight="bold",
                   color="#8b949e", va="top", transform=ax_status.transAxes)
    q_texts = [ax_status.text(0, 0.36 - i * 0.1, "", fontsize=9, family="monospace",
                              va="top", transform=ax_status.transAxes)
               for i in range(len(names))]

    # Trend over the whole session
    trend_lines = {}
    for b in BANDS:
        if b[0] in ("Theta", "Alpha", "Beta", "Gamma"):
            (ln,) = ax_trend.plot([], [], color=b[3], linewidth=1.6, label=f"{b[0]} - {b[4]}")
            trend_lines[b[0]] = ln
    ax_trend.set_title("How the rhythms change over the session", loc="left",
                       fontsize=12, color="#e6edf3")
    ax_trend.set_xlabel("minutes")
    ax_trend.set_ylabel("% power")
    ax_trend.grid(True)
    ax_trend.legend(loc="lower right", bbox_to_anchor=(1.0, 1.0), fontsize=8,
                    frameon=False, ncol=4)
    
    # Key legend along bottom. Built from LABEL_KEYS so it always matches
    label_help = " | ".join(f"{k} {lbl.lower()}" for k, lbl in LABEL_KEYS.items())
    fig.text(0.5, 0.008,
             f"Keys: {label_help}\n"
             "m marker  |  up/down zoom  |  q or close window = stop & save      "
             "Readings are a rough guide, not a diagnosis.",
             ha="center", va="bottom", fontsize=8, color="#8b949e", linespacing=1.5)

    return {"fig": fig, "names": names, "ax_eeg": ax_eeg, "lines": lines,
            "scale_text": scale_text, "bars": bars, "bar_texts": bar_texts,
            "st_title": st_title, "st_desc": st_desc, "q_texts": q_texts,
            "ax_trend": ax_trend, "trend_lines": trend_lines, "n_events": 0}


def draw(ui, filt, rel, state, quality, header, trend_t, trend_v):
    n = filt.shape[1]
    scale = view["scale"]
    half = scale * 0.5
    # Time axis: newest sample at 0, older samples negative
    t = (np.arange(len(filt)) - len(filt)) / fs
    # Each channel gets its own horizontal lane, first channel on top
    offsets = [(n - 1 - i) * scale for i in range(n)]

    ax = ui["ax_eeg"]
    for i, ln in enumerate(ui["lines"]):
        # Clip so a big spike can't spill into neighboring lanes
        ln.set_data(t, np.clip(filt[:, i], -half, half) + offsets[i])
    ax.set_ylim(-scale * 0.7, (n - 1) * scale + scale * 0.7)
    ax.set_yticks(offsets)
    ax.set_yticklabels(ui["names"])
    for i, lbl in enumerate(ax.get_yticklabels()):
        lbl.set_color(CHANNEL_COLORS[i % len(CHANNEL_COLORS)])
    ui["scale_text"].set_text(f"{scale:.0f} µV between lanes (up/down to zoom)")

    # Rhythm bars + percentage labels (labels capped so inside plot)
    if rel is not None:
        for i, (bar, txt) in enumerate(zip(ui["bars"], ui["bar_texts"])):
            v = rel[i] * 100
            bar.set_height(v)
            txt.set_position((i, min(v, 92) + 2))
            txt.set_text(f"{v:.0f}%")

    # Status panel
    title, desc, color = state
    ui["st_title"].set_text(title)
    ui["st_title"].set_color(color)
    ui["st_desc"].set_text(textwrap.fill(desc, 46))

    # Signal quality, one line per channel
    rms, status = quality
    for i, txt in enumerate(ui["q_texts"]):
        label, c = status[i]
        txt.set_text(f"\u25cf {ui['names'][i]:<4} {label:<6} {rms[i]:6.1f} µV")
        txt.set_color(c)

    # Session trend
    axt = ui["ax_trend"]
    if trend_t:
        x = np.array(trend_t) / 60
        v = np.array(trend_v) * 100
        idx = {b[0]: i for i, b in enumerate(BANDS)}
        top = 40
        for name, ln in ui["trend_lines"].items():
            ln.set_data(x, v[:, idx[name]])
            top = max(top, v[:, idx[name]].max() * 1.15)
        axt.set_xlim(0, max(1.0, x[-1] * 1.05))
        axt.set_ylim(0, top)
    # Only draw events added since last call, otherwise lines pile up
    for when, label, c in events[ui["n_events"]:]:
        axt.axvline(when, color=c, linewidth=0.8, alpha=0.6, linestyle="--")
        axt.text(when, 0.97, f" {label}", transform=axt.get_xaxis_transform(),
                 rotation=90, va="top", fontsize=7, color=c)
    ui["n_events"] = len(events)

    ui["fig"].suptitle(header, fontsize=13, color="#e6edf3", x=0.06, ha="left")

# ===========================================================================
# Convert-only mode: if CSV files are given on the command line, just turn into EDFs & exit
# ===========================================================================
if len(sys.argv) > 1:
    convert_existing(sys.argv[1:])
    raise SystemExit

# ===========================================================================
# 0. Check that a live graph window is possible
# ===========================================================================
backend = matplotlib.get_backend()
print("Graph backend:", backend)
if "inline" in backend.lower() or backend.lower() in ("agg", "pdf", "svg", "ps", "template"):
    print("WARNING: this backend can't show a live graph window.")
    print("  - Spyder: Tools > Preferences > IPython console > Graphics > Backend = Automatic,")
    print("    then restart the console.")
    print("  - Jupyter / VS Code notebook: run  %matplotlib qt  first, or")
    print("  - simplest: run from a terminal with  py .\\Continuous-Testing.py\n")

if SAVE_EDF and highlevel is None:
    print("Note: pyedflib isn't installed, so only the CSV will be saved (pip install pyedflib).")

# ===========================================================================
# 1. Participant name + duration
# ===========================================================================
display_name, safe_name = ask_participant_name()
limit_sec = ask_duration()
stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
csv_path = f"{safe_name}_eeg_{stamp}.csv"
edf_path = f"{safe_name}_eeg_{stamp}.edf"
print(f"Data will be saved to: {csv_path}\n")

# ===========================================================================
# 2. Find and connect to the headband
# ===========================================================================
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

# Now that real rate is known, size the buffer to hold exactly WINDOW_SECONDS of samples
fs = freq_to_hz(sensor.sampling_frequency)
plot_buf = deque(maxlen=WINDOW_SECONDS * fs) 

# ===========================================================================
# 3. Instructions
# ===========================================================================
print("\n" + "=" * 64)
length = f"{limit_sec / 60:g} minutes" if limit_sec else "until stopped"
print(f"  Live recording for {display_name}  ({length})")
print("=" * 64)
print("Before we start:")
print("  - Sit comfortably and keep your head and jaw relaxed.")
print("  - Avoid talking, chewing, or clenching your teeth.")
if GUIDED_INTRO:
    print("\nGuided start (then recording continues freely):")
    for dur, label, _ in GUIDED_INTRO:
        print(f"  {dur:3d}s  {label}")
print("\nControls (click on the graph window first):")
for k, label in LABEL_KEYS.items():
    print(f"  {k}        label as '{label}'")
print("  m        drop a marker (e.g. when something happens)")
print("  up/down  zoom the EEG traces")
print("  q / close window / Ctrl+C in terminal  -> stop and save")
input("\nPress Enter when the participant is ready...")

# ===========================================================================
# 4. Stream until time limit or stopped
# ===========================================================================
sensor.signalDataReceived = on_signal
ui = None
csv_file = writer = None
rows_written = 0
ema = None
trend_t, trend_v = [], []
last_trend = last_status = -1.0
warned_no_data = False
state = ("Waiting for data...", "", "#8b949e")
rec_start = None        # this is for EDF 

schedule, t0 = [], 0
for dur, label, note in GUIDED_INTRO:
    schedule.append((t0, label, note))
    t0 += dur
guided_total, next_idx = t0, 0

def write_rows(batch):
    global csv_file, writer, rows_written
    if not batch:
        return
    if writer is None:
        names = channel_names(sensor, len(batch[0]) - 5)
        csv_file = open(csv_path, "w", newline="")
        writer = csv.writer(csv_file)
        writer.writerow(["time_s", "phase", "event", "pack", "marker"] + names)
    writer.writerows(batch)
    csv_file.flush()
    rows_written += len(batch)

try:
    sensor.exec_command(SensorCommand.StartSignal)
    start_time = time.time()
    rec_start = datetime.now() 
    if not GUIDED_INTRO:
        set_phase(FREE_LABEL, "Recording. Use the number keys to label what's happening.")

    while True:
        elapsed = time.time() - start_time
        if limit_sec and elapsed >= limit_sec:
            print("\n\nTime limit reached.")
            break

        # Guided intro schedule
        if run["guided"]:
            while next_idx < len(schedule) and elapsed >= schedule[next_idx][0]:
                _, label, note = schedule[next_idx]
                set_phase(label, note, "#4fc3a1")
                next_idx += 1
            if elapsed >= guided_total:
                run["guided"] = False
                set_phase(FREE_LABEL, "Guided part done. Recording continues - "
                                      "use the number keys to label what's happening.")

        # Grab new data
        with lock:
            batch = pending[:]
            pending.clear()
            snapshot = list(plot_buf)
            n_samples = sample_count
            phase = current["phase"]
        write_rows(batch)

        if n_samples == 0 and elapsed > 5 and not warned_no_data:
            warned_no_data = True
            print("\n\nWARNING: no data from the headband after 5 seconds, so there is")
            print("nothing to graph. Check it's switched on, charged, worn, and not")
            print("connected to the phone app. Then restart the script.\n")

        # Graph
        if snapshot and ui is None:
            ui = build_figure(channel_names(sensor, len(snapshot[0])), display_name)
        if ui is not None and not plt.fignum_exists(ui["fig"].number):
            print("\n\nGraph window closed - stopping.")
            break

        if ui is not None and len(snapshot) >= fs:
            uv = np.nan_to_num(np.array(snapshot, dtype=float) * TO_MICROVOLTS)
            filt = bandpass(uv, *DISPLAY_BAND)
            rms, status = channel_quality(filt[-fs:])
            recent = filt[-fs // 2:]
            usable = [i for i, s in enumerate(status) if s[0] != "flat"]
            artifact = bool(usable) and (
                (recent[:, usable].max(axis=0) - recent[:, usable].min(axis=0)).max() > ARTIFACT_UV)
            good = [i for i, s in enumerate(status) if s[0] == "good"] or usable

            seg = uv[-ANALYSIS_SECONDS * fs:]
            if good and not artifact and len(seg) >= ANALYSIS_SECONDS * fs:
                rel = band_powers(seg[:, good])
                ema = rel if ema is None else 0.85 * ema + 0.15 * rel

            state = interpret(ema if ema is not None else np.zeros(len(BANDS)),
                              artifact, not usable)

            if ema is not None and elapsed - last_trend >= 0.5:
                trend_t.append(elapsed)
                trend_v.append(ema.copy())
                last_trend = elapsed

            left = f"  |  {fmt_time(limit_sec - elapsed)} left" if limit_sec else ""
            header = f"{display_name}   |   {phase}   |   {fmt_time(elapsed)}{left}"
            draw(ui, filt, ema, state, (rms, status), header, trend_t, trend_v)

        if ui is not None:
            plt.pause(PLOT_REFRESH)
        else:
            time.sleep(PLOT_REFRESH)

        # Terminal status line, once per second
        if elapsed - last_status >= 1:
            left = f" | {fmt_time(limit_sec - elapsed)} left" if limit_sec else ""
            print(f"\r  {fmt_time(elapsed)}{left} | {n_samples:,} samples | {state[0]:<32}",
                  end="", flush=True)
            last_status = elapsed

except KeyboardInterrupt:
    print("\n\nStopped by user.")

# ===========================================================================
# 5. Stop, disconnect, save 
# ===========================================================================
finally:
    try:
        sensor.exec_command(SensorCommand.StopSignal)
    except Exception:
        pass
    try:
        sensor.disconnect()
    except Exception:
        pass

    with lock:
        batch = pending[:]
        pending.clear()
    write_rows(batch)
    if csv_file:
        csv_file.close()
        print(f"Saved {rows_written:,} samples to {csv_path}")

        # 6. EDF Copy, made from finished CSV. Wrapped in try/except so a 
        # problem here can never cost a recording. CSV already saved
        if SAVE_EDF:
            try:
                if csv_to_edf(csv_path, edf_path, safe_name, rec_start):
                    print(f"Saved EDF copy to {edf_path}")
            except Exception as e:
                print(f"Couldn't make the EDF file ({e}). The CSV is still saved.")
    else:
        print("No samples received, nothing saved.")

# Keep final graph on screen til user closes it
if ui is not None and plt.fignum_exists(ui["fig"].number):
    print("Close the graph window to exit.")
    plt.ioff()
    plt.show()