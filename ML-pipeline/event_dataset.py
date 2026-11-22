"""
Event-aligned windows for artifact classification.

Each candidate event from artifact_events.extract_events becomes one window
centred on the event time (window_s long), instead of sliding windows over the
whole block. The signal is the same preprocessed signal the loader produces, and
a window is dropped if it touches saturated or unstable samples.

Events inside trim_block_edge_s of a block edge are dropped, same as the loader.

Usage:
  python event_dataset.py data/<session>.csv
  -> writes data/processed/<session>/event_X.npz, event_windows.csv, events.csv
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from artifact_events import extract_events
from eeg_loader import CHANNELS, Config, load_csv, phase_blocks, preprocess, session_out_dir

EVENT_WINDOW_COLUMNS = ["block_id", "label", "event_time_s", "t_start", "t_end", "score_mad", "channels_firing", "session"]


def make_event_windows(df: pd.DataFrame, signal: np.ndarray, bad: np.ndarray,
                       events: pd.DataFrame, blocks: pd.DataFrame, cfg: Config):
    win = int(round(cfg.window_s * cfg.fs))
    half = win // 2
    trim = cfg.trim_block_edge_s
    times = df["time_s"].to_numpy()
    bounds = blocks.set_index("block_id")[["start", "end"]]
    X, rows = [], []
    for ev in events.itertuples(index=False):
        start, end = bounds.loc[ev.block_id]
        if not (start + trim <= ev.time_s <= end - trim):
            continue
        c = int(np.searchsorted(times, ev.time_s))
        s, e = c - half, c - half + win
        if s < 0 or e > len(df) or bad[s:e].any():
            continue
        seg = signal[s:e]
        if np.isnan(seg).any():
            continue
        X.append(seg.T)  # (channels, samples)
        rows.append({
            "block_id": int(ev.block_id),
            "label": ev.label,
            "event_time_s": float(ev.time_s),
            "t_start": float(times[s]),
            "t_end": float(times[e - 1]),
            "score_mad": float(ev.score_mad),
            "channels_firing": int(ev.channels_firing),
        })
    if not X:
        return np.empty((0, len(CHANNELS), win), dtype=np.float32), pd.DataFrame(columns=EVENT_WINDOW_COLUMNS)
    return np.stack(X).astype(np.float32), pd.DataFrame(rows)


def build_event_windows(path: Path, cfg: Config | None = None, out_dir: Path | None = None):
    """Return (X, meta, events) for one session CSV. Writes files if out_dir is given."""
    cfg = cfg or Config()
    df = load_csv(path)
    signal, bad_df = preprocess(df, cfg)
    bad = bad_df["bad"].to_numpy()
    blocks = phase_blocks(df)
    events = extract_events(path, cfg=cfg)
    X, meta = make_event_windows(df, signal, bad, events, blocks, cfg)
    meta["session"] = path.stem
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(out_dir / "event_X.npz", X=X, y=meta["label"].to_numpy(),
                            groups=meta["block_id"].to_numpy(), channels=np.array(CHANNELS), fs=cfg.fs)
        meta.to_csv(out_dir / "event_windows.csv", index=False)
        events.to_csv(out_dir / "events.csv", index=False)
    return X, meta, events


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv", type=Path)
    args = ap.parse_args()
    X, meta, events = build_event_windows(args.csv, out_dir=session_out_dir(args.csv))
    print(f"{len(events)} candidate events -> {len(meta)} event windows, shape {X.shape}")
    if len(meta):
        print(meta["label"].value_counts().to_string())


if __name__ == "__main__":
    main()
