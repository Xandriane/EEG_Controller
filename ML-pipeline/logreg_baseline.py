"""
Logistic regression baseline on loader output.

Features per window (per channel): log band power in standard EEG bands,
plus std and peak-to-peak amplitude. Scaling is fit on training folds only.

Evaluation:
  - Leave-one-block-out: each fold holds out whole blocks, so no window from
    a test block appears in training. Classes that occur in only one block
    cannot be learned this way, so they are reported as unevaluable.
  - Random window split: optimistic reference only (windows from the same
    block leak across the split).

Usage:
  python logreg_baseline.py processed/ep1_eeg_20261015_145628_X.npz
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
from scipy.signal import welch
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import balanced_accuracy_score, accuracy_score, confusion_matrix, classification_report
from sklearn.model_selection import GroupKFold, train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

BANDS = {"delta": (1, 4), "theta": (4, 8), "alpha": (8, 13), "beta": (13, 30), "gamma": (30, 40)}


def features(X: np.ndarray, fs: int) -> np.ndarray:
    """X: (n_windows, n_channels, n_samples) -> (n_windows, n_features)."""
    f, psd = welch(X, fs=fs, nperseg=min(X.shape[-1], 128), axis=-1)  # (n, ch, freq)
    feats = []
    for lo, hi in BANDS.values():
        m = (f >= lo) & (f < hi)
        feats.append(np.log(psd[..., m].mean(axis=-1) + 1e-12))
    feats.append(X.std(axis=-1))
    feats.append(np.ptp(X, axis=-1))
    return np.concatenate(feats, axis=1)  # (n, 7 * ch)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("npz", type=Path)
    ap.add_argument("--C", type=float, default=1.0)
    args = ap.parse_args()

    d = np.load(args.npz, allow_pickle=True)
    X, y, groups, fs = d["X"], d["y"].astype(str), d["groups"], int(d["fs"])
    F = features(X, fs)
    print(f"windows={len(y)} features={F.shape[1]} classes={sorted(set(y))}")
    counts = {c: int((y == c).sum()) for c in sorted(set(y))}
    blocks_per_class = {c: len(set(groups[y == c])) for c in counts}
    print("windows per class:", counts)
    print("blocks per class:", blocks_per_class)

    def model():
        return make_pipeline(StandardScaler(),
                             LogisticRegression(C=args.C, max_iter=5000, class_weight="balanced"))

    # --- leave-blocks-out ---
    classes_multi = [c for c, n in blocks_per_class.items() if n >= 2]
    n_splits = min(5, len(set(groups)))
    gkf = GroupKFold(n_splits=n_splits)
    yt_all, yp_all = [], []
    for tr, te in gkf.split(F, y, groups):
        clf = model().fit(F[tr], y[tr])
        yp_all.append(clf.predict(F[te])); yt_all.append(y[te])
    yt = np.concatenate(yt_all); yp = np.concatenate(yp_all)
    keep = np.isin(yt, classes_multi)
    print("\n=== Leave-blocks-out (classes with >=2 blocks only) ===")
    print(f"accuracy={accuracy_score(yt[keep], yp[keep]):.3f} "
          f"balanced_accuracy={balanced_accuracy_score(yt[keep], yp[keep]):.3f} "
          f"chance={1/len(set(yt[keep])):.3f}")
    print(classification_report(yt[keep], yp[keep], zero_division=0))
    labels = sorted(set(yt[keep]))
    print("confusion (rows=true, cols=pred):", labels)
    print(confusion_matrix(yt[keep], yp[keep], labels=labels))

    # --- random window split (optimistic reference) ---
    Xtr, Xte, ytr, yte = train_test_split(F, y, test_size=0.3, stratify=y, random_state=0)
    clf = model().fit(Xtr, ytr)
    p = clf.predict(Xte)
    print("\n=== Random window split (OPTIMISTIC: same-block leakage) ===")
    print(f"accuracy={accuracy_score(yte, p):.3f} balanced_accuracy={balanced_accuracy_score(yte, p):.3f}")


if __name__ == "__main__":
    main()
