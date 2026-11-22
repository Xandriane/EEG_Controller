"""
BrainBit EEG session loader and preprocessing.

Input CSV columns: time_s, phase, event, pack, marker, O1, O2, T3, T4
  - 250 Hz stream, phase = block-level task label (not per-artifact timing).
  - event / marker columns are unused in the current collection (empty / 0).

Pipeline:
  1. Validate sampling (dt, pack continuity).
  2. Mark saturated samples (ADC rail, |x| >= rail) and drop runs >= min_bad_s.
  3. Filter each contiguous good segment: 1 Hz high-pass (drift removal),
     40 Hz low-pass, 60 Hz notch (US mains).
  4. Slice into fixed windows, label each window from its block phase,
     and drop windows that touch bad samples.

Usage:
  python eeg_loader.py data/<session>.csv
  -> writes data/processed/<session>/{blocks.csv, windows.csv, X.npz}
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.signal import butter, iirnotch, sosfiltfilt, tf2sos, filtfilt

CHANNELS = ["O1", "O2", "T3", "T4"]
FS = 250

# Map raw phase strings to model classes. None = excluded from training.
PHASE_TO_LABEL = {
    "Calibration": None,              # device warm-up / setup, not a task
    "Eyes open (baseline)": None,     # 1-2 s stub, too short to use
    "Eyes open": "rest_eyes_open",
    "Eyes closed": "rest_eyes_closed",
    "Rest": "rest",
    "Focus task": "focus",
    "Unfocus task": "not_focus",
    "Blink": "blink",
    "Blinking": "blink",
    "Wink Left": "wink_left",
    "Wink Right": "wink_right",
    "Winking Left": "wink_left",
    "Winking Right": "wink_right",
    "Jaw Clench": "jaw_clench",
    "Eye Move": "eye_move",
}

ARTIFACT_LABELS = {"blink", "wink_left", "wink_right", "jaw_clench", "eye_move"}


ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
PROCESSED_DIR = DATA_DIR / "processed"


def session_out_dir(csv_path: Path) -> Path:
    """data/processed/<full filename without .csv>/"""
    return PROCESSED_DIR / csv_path.stem


@dataclass
class Config:
    fs: int = FS
    window_s: float = 0.5      # short windows for real-time game control
    step_s: float = 0.5
    highpass_hz: float = 1.0
    lowpass_hz: float = 40.0
    notch_hz: float = 60.0
    rail: float = 0.4          # ADC ceiling observed in this device's output
    rail_tol: float = 1e-6
    max_local_std: float = 0.05  # 0.5 s rolling std above this = unstable contact (typical rest std ~1e-4)
    min_bad_s: float = 0.5     # bad runs shorter than this are kept (filter handles them poorly, so we still drop windows touching them)
    trim_block_edge_s: float = 0.5  # drop windows within this many seconds of a block edge (cue latency)


def load_csv(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    missing = {"time_s", "phase", *CHANNELS} - set(df.columns)
    if missing:
        raise ValueError(f"Missing columns: {sorted(missing)}")
    return df.reset_index(drop=True)


def validate(df: pd.DataFrame, fs: int) -> dict:
    dt = np.diff(df["time_s"].to_numpy())
    expected = 1.0 / fs
    report = {
        "n_samples": len(df),
        "duration_s": float(df["time_s"].iloc[-1] - df["time_s"].iloc[0]),
        "max_dt_error_s": float(np.max(np.abs(dt - expected))),
        "pack_gaps": int(np.sum(np.diff(df["pack"].to_numpy()) != 1)) if "pack" in df else None,
    }
    return report


def saturation_mask(df: pd.DataFrame, cfg: Config) -> np.ndarray:
    """True where ANY channel is railed OR shows unstable contact.
    Railed = pinned at the ADC ceiling. Unstable = 0.5 s rolling std far above
    anything seen in clean EEG/artifact data (typically signal drifts and
    saturates when electrodes lose contact). Both are dropped with a
    small pad, because filter edge effects leak into neighbouring samples."""
    vals = df[CHANNELS]
    rail = (vals.abs() >= cfg.rail - cfg.rail_tol).any(axis=1).to_numpy()
    k = int(0.5 * cfg.fs)
    local_std = vals.rolling(k, center=True, min_periods=1).std().fillna(0).to_numpy()
    unstable = (local_std > cfg.max_local_std).any(axis=1)
    bad = rail | unstable
    pad = int(0.5 * cfg.fs)
    bad = np.convolve(bad.astype(int), np.ones(2 * pad + 1, dtype=int), mode="same") > 0
    return bad


def good_segments(bad: np.ndarray, min_len: int = 1) -> list[tuple[int, int]]:
    """Return [start, end) index pairs for contiguous good samples."""
    good = ~bad
    edges = np.diff(np.r_[0, good.astype(int), 0])
    starts = np.where(edges == 1)[0]
    ends = np.where(edges == -1)[0]
    return [(s, e) for s, e in zip(starts, ends) if e - s >= min_len]


def design_filters(cfg: Config):
    nyq = cfg.fs / 2
    hp = butter(2, cfg.highpass_hz / nyq, btype="highpass", output="sos")
    lp = butter(4, cfg.lowpass_hz / nyq, btype="lowpass", output="sos")
    b, a = iirnotch(cfg.notch_hz, Q=30, fs=cfg.fs)
    return hp, lp, (b, a)


def filter_segment(x: np.ndarray, filters, cfg: Config) -> np.ndarray:
    """x: (n_samples, n_channels). Filtering applied per channel, never across gaps."""
    hp, lp, (b, a) = filters
    y = sosfiltfilt(hp, x, axis=0)
    y = sosfiltfilt(lp, y, axis=0)
    y = filtfilt(b, a, y, axis=0)
    return y


def preprocess(df: pd.DataFrame, cfg: Config) -> tuple[np.ndarray, pd.DataFrame]:
    """Return filtered signal (n_samples, n_channels) with NaN at bad samples,
    plus a per-sample bad mask."""
    bad = saturation_mask(df, cfg)
    raw = df[CHANNELS].to_numpy(dtype=float)
    filtered = np.full_like(raw, np.nan)
    filters = design_filters(cfg)
    for s, e in good_segments(bad, min_len=int(cfg.fs * 2)):
        filtered[s:e] = filter_segment(raw[s:e], filters, cfg)
    return filtered, pd.DataFrame({"bad": bad})


def phase_blocks(df: pd.DataFrame) -> pd.DataFrame:
    """Contiguous runs of the same phase label."""
    grp = (df["phase"] != df["phase"].shift()).cumsum()
    blocks = df.groupby(grp).agg(
        phase=("phase", "first"),
        start=("time_s", "first"),
        end=("time_s", "last"),
        start_idx=("time_s", lambda s: s.index[0]),
        end_idx=("time_s", lambda s: s.index[-1] + 1),
    ).reset_index(drop=True)
    blocks["block_id"] = np.arange(len(blocks))
    blocks["label"] = blocks["phase"].map(PHASE_TO_LABEL)
    return blocks


def make_windows(df, signal, bad, blocks, cfg: Config):
    win = int(round(cfg.window_s * cfg.fs))
    step = int(round(cfg.step_s * cfg.fs))
    trim = int(round(cfg.trim_block_edge_s * cfg.fs))
    X, rows = [], []
    for _, b in blocks.iterrows():
        if b["label"] is None:
            continue
        lo, hi = b["start_idx"] + trim, b["end_idx"] - trim
        for s in range(lo, hi - win + 1, step):
            e = s + win
            if bad[s:e].any():
                continue
            seg = signal[s:e]
            if np.isnan(seg).any():
                continue
            X.append(seg.T)  # (channels, samples)
            rows.append({
                "block_id": int(b["block_id"]),
                "phase": b["phase"],
                "label": b["label"],
                "t_start": float(df["time_s"].iloc[s]),
                "t_end": float(df["time_s"].iloc[e - 1]),
                "label_source": "block",   # artifact timing not recorded; see notes
                "ptp_max": float(np.max(np.ptp(seg, axis=0))),
            })
    columns = ["block_id", "phase", "label", "t_start", "t_end", "label_source", "ptp_max"]
    if not X:  # session with no labelled task blocks (e.g. calibration only)
        return np.empty((0, len(CHANNELS), win), dtype=np.float32), pd.DataFrame(columns=columns)
    return np.stack(X).astype(np.float32), pd.DataFrame(rows)


def load_session(path: Path, cfg: Config | None = None, out_dir: Path | None = None):
    cfg = cfg or Config()
    df = load_csv(path)
    report = validate(df, cfg.fs)
    signal, bad_df = preprocess(df, cfg)
    bad = bad_df["bad"].to_numpy()
    report["bad_samples"] = int(bad.sum())
    report["first_bad_s"] = float(df["time_s"].iloc[np.argmax(bad)]) if bad.any() else None
    blocks = phase_blocks(df)
    X, meta = make_windows(df, signal, bad, blocks, cfg)
    meta["session"] = path.stem
    report["n_windows"] = len(meta)
    report["windows_per_label"] = meta["label"].value_counts().to_dict()

    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(out_dir / "X.npz", X=X, y=meta["label"].to_numpy(),
                            groups=meta["block_id"].to_numpy(), channels=np.array(CHANNELS), fs=cfg.fs)
        meta.to_csv(out_dir / "windows.csv", index=False)
        blocks.to_csv(out_dir / "blocks.csv", index=False)
    return X, meta, blocks, report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv", type=Path)
    ap.add_argument("--out", type=Path, default=None, help="default: data/processed/<filename>/")
    args = ap.parse_args()
    out = args.out or session_out_dir(args.csv)
    X, meta, blocks, report = load_session(args.csv, out_dir=out)
    print("Validation / QC")
    for k, v in report.items():
        print(f"  {k}: {v}")
    print(f"X shape: {X.shape}  (windows, channels, samples)")


if __name__ == "__main__":
    main()
