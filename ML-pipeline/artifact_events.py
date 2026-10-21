"""
Rough event extraction for artifact blocks (blink, wink, jaw clench, eye move).

Block labels say WHAT was done during a stretch of time, not WHEN. This module
finds candidate event times inside each artifact block from signal spikes.
It is a heuristic: results are candidates to review, not ground truth.

Usage:
  python artifact_events.py data/<session>.csv --expected blink=20
  -> writes data/processed/<session>/events.csv
  (expected counts are optional; without them, all peaks above threshold are kept)
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.signal import butter, find_peaks, sosfiltfilt

from eeg_loader import CHANNELS, FS, ARTIFACT_LABELS, Config, load_csv, phase_blocks, saturation_mask, session_out_dir

# Frequency band per artifact. Eye artifacts are slow; jaw clench is EMG (higher frequency).
BANDS = {
    "blink": (1.0, 10.0),
    "wink_left": (1.0, 10.0),
    "wink_right": (1.0, 10.0),
    "eye_move": (1.0, 10.0),
    "jaw_clench": (15.0, 40.0),
}


def robust_z(x: np.ndarray) -> np.ndarray:
    med = np.median(x, axis=0)
    mad = np.median(np.abs(x - med), axis=0) * 1.4826
    mad[mad == 0] = np.finfo(float).eps
    return (x - med) / mad


def detect_block_events(
    signal: np.ndarray,       # (n, 4) raw samples for one block, no NaN
    times: np.ndarray,        # (n,) seconds
    label: str,
    fs: int = FS,
    prominence_mad: float = 2.5,
    min_gap_s: float = 0.4,
    min_channels: int = 2,
    merge_s: float = 0.15,
    expected: int | None = None,
) -> pd.DataFrame:
    """Prominence-based deflection detection, per channel, both polarities.

    Per channel: find peaks and troughs whose prominence exceeds prominence_mad
    times the channel's robust noise level. Then merge detections that fall
    within merge_s of each other across channels, keeping events seen on at
    least min_channels channels. This suppresses single-channel drift and noise.
    """
    lo, hi = BANDS.get(label, (1.0, 10.0))
    sos = butter(2, [lo, hi], btype="band", fs=fs, output="sos")
    filt = sosfiltfilt(sos, signal, axis=0)
    mads = np.median(np.abs(filt), axis=0) * 1.4826
    mads[mads == 0] = np.finfo(float).eps
    min_dist = int(min_gap_s * fs)

    hits = []  # (time, channel_index, prominence_in_mad)
    for c in range(filt.shape[1]):
        z = filt[:, c]
        for sign in (1, -1):
            pk, props = find_peaks(sign * z, prominence=prominence_mad * mads[c], distance=min_dist)
            for p, pr in zip(pk, props["prominences"]):
                hits.append((times[p], c, pr / mads[c]))
    if not hits:
        return _empty()
    hits.sort(key=lambda h: h[0])

    # cluster hits within merge_s
    clusters, cur = [], [hits[0]]
    for h in hits[1:]:
        if h[0] - cur[-1][0] <= merge_s:
            cur.append(h)
        else:
            clusters.append(cur); cur = [h]
    clusters.append(cur)

    rows = []
    for cl in clusters:
        chans = {h[1] for h in cl}
        if len(chans) < min_channels:
            continue
        rows.append({
            "time_s": float(np.median([h[0] for h in cl])),
            "label": label,
            "score_mad": float(np.mean([h[2] for h in cl])),
            "channels_firing": len(chans),
            "note": "ok",
        })
    if not rows:
        return _empty()
    ev = pd.DataFrame(rows).sort_values("time_s").reset_index(drop=True)
    if expected is not None:
        natural = len(ev)
        if natural > expected:
            # keep the strongest `expected` events; flag that this was forced
            ev = ev.nlargest(expected, "score_mad").sort_values("time_s").reset_index(drop=True)
            ev["note"] = f"forced_to_expected: natural count {natural}, kept top {expected}"
        elif natural < expected:
            ev["note"] = f"low_confidence: found {natural} of {expected} expected"
        else:
            ev["note"] = "count_matches_expected"
    return ev


def _empty() -> pd.DataFrame:
    return pd.DataFrame(columns=["time_s", "label", "score_mad", "channels_firing", "note"])


def extract_events(csv_path: Path, expected: dict[str, int] | None = None, cfg: Config | None = None) -> pd.DataFrame:
    cfg = cfg or Config()
    df = load_csv(csv_path)
    bad = saturation_mask(df, cfg)
    blocks = phase_blocks(df)
    out = []
    for _, b in blocks.iterrows():
        if b["label"] not in ARTIFACT_LABELS:
            continue
        seg = df.iloc[b["start_idx"]:b["end_idx"]]
        mask = ~bad[b["start_idx"]:b["end_idx"]]
        if mask.sum() < 0.9 * len(seg):
            continue   # block mostly unusable; skip rather than guess
        ev = detect_block_events(
            seg[CHANNELS].to_numpy(dtype=float)[mask],
            seg["time_s"].to_numpy()[mask],
            label=b["label"], fs=cfg.fs,
            expected=(expected or {}).get(b["label"]),
        )
        ev.insert(0, "block_id", int(b["block_id"]))
        if len(ev):
            out.append(ev)
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame(
        columns=["block_id", "time_s", "label", "score_mad", "channels_firing", "note"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv", type=Path)
    ap.add_argument("--expected", nargs="*", default=[], help="label=count, e.g. blink=20")
    ap.add_argument("--out", type=Path, default=None, help="default: data/processed/<filename>/events.csv")
    args = ap.parse_args()
    out = args.out or (session_out_dir(args.csv) / "events.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    expected = {k: int(v) for k, v in (a.split("=") for a in args.expected)}
    ev = extract_events(args.csv, expected or None)
    ev.to_csv(out, index=False)
    if len(ev):
        print(ev.groupby(["block_id", "label"]).agg(n=("time_s", "size"), note=("note", "first")).to_string())
    print(f"wrote {len(ev)} events to {out}")


if __name__ == "__main__":
    main()
