"""
Scrollable 4-channel EEG viewer (matplotlib).

Controls (interactive window):
  Left / Right arrow : scroll back / forward by 1/4 of the window
  Up / Down arrow    : zoom in / out (window length)
  f                  : toggle filtered vs raw signal
  e                  : toggle detected-event markers (needs --events)
  Slider at bottom   : jump to any time

Usage:
  python viewer.py data/session.csv                  # interactive
  python viewer.py data/session.csv --events data/processed/session/events.csv
  python viewer.py data/session.csv --png 880,930 --out view.png   # static export
"""
from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.widgets import Slider

from eeg_loader import CHANNELS, Config, design_filters, filter_segment, good_segments, load_csv, phase_blocks, saturation_mask

PHASE_COLORS = plt.cm.tab20.colors


class Viewer:
    def __init__(self, df: pd.DataFrame, events: pd.DataFrame | None, cfg: Config, window_s: float = 20.0):
        self.df = df
        self.t = df["time_s"].to_numpy()
        self.raw = df[CHANNELS].to_numpy(dtype=float)
        self.bad = saturation_mask(df, cfg)
        self.filtered = np.full_like(self.raw, np.nan)
        filters = design_filters(cfg)
        for s, e in good_segments(self.bad, min_len=int(cfg.fs * 2)):
            self.filtered[s:e] = filter_segment(self.raw[s:e], filters, cfg)
        self.blocks = phase_blocks(df)
        self.events = events
        self.window_s = window_s
        self.show_filtered = False
        self.show_events = events is not None
        self.t_max = self.t[-1]

        self.fig, self.axes = plt.subplots(len(CHANNELS), 1, sharex=True, figsize=(12, 8))
        self.fig.subplots_adjust(bottom=0.15, hspace=0.25, top=0.95, left=0.07, right=0.98)
        self.lines = []
        for ax, ch in zip(self.axes, CHANNELS):
            (ln,) = ax.plot([], [], lw=0.6, color="black")
            ax.set_ylabel(ch)
            ax.grid(alpha=0.2)
            self.lines.append(ln)
        self.axes[-1].set_xlabel("time (s)")
        ax_slider = self.fig.add_axes([0.1, 0.04, 0.85, 0.03])
        self.slider = Slider(ax_slider, "start (s)", 0, max(self.t_max - window_s, 1), valinit=0)
        self.slider.on_changed(lambda v: self.draw())
        self.start = 0.0
        self.fig.canvas.mpl_connect("key_press_event", self.on_key)
        self.fig.canvas.mpl_connect("scroll_event", self.on_scroll)
        self.draw()

    def _set_start(self, s):
        s = float(np.clip(s, 0, max(self.t_max - self.window_s, 0)))
        self.slider.eventson = False
        self.slider.set_val(s)
        self.slider.eventson = True
        self.start = s
        self.draw()

    def on_key(self, event):
        if event.key == "right":
            self._set_start(self.start + self.window_s / 4)
        elif event.key == "left":
            self._set_start(self.start - self.window_s / 4)
        elif event.key == "up":
            self.window_s = max(self.window_s / 1.5, 1.0); self.draw()
        elif event.key == "down":
            self.window_s = min(self.window_s * 1.5, self.t_max); self.draw()
        elif event.key == "w":
            self.show_filtered = not self.show_filtered; self.draw()
        elif event.key == "e" and self.events is not None:
            self.show_events = not self.show_events; self.draw()

    def on_scroll(self, event):
        self._set_start(self.start + (-1 if event.button == "up" else 1) * self.window_s / 4)

    def draw(self, start: float | None = None):
        if start is not None:
            self.start = start
        end = min(self.start + self.window_s, self.t_max)
        m = (self.t >= self.start) & (self.t <= end)
        src = self.filtered if self.show_filtered else self.raw
        for ax, ln, i, ch in zip(self.axes, self.lines, range(len(CHANNELS)), CHANNELS):
            ax.cla()
            ax.grid(alpha=0.2)
            ax.set_ylabel(ch)
            y = src[m, i]
            ax.plot(self.t[m], y, lw=0.6, color="black")
            # phase background
            for k, b in self.blocks.iterrows():
                if b["end"] < self.start or b["start"] > end or b["label"] is None and b["phase"] == "Calibration":
                    continue
                ax.axvspan(max(b["start"], self.start), min(b["end"], end),
                           color=PHASE_COLORS[k % len(PHASE_COLORS)], alpha=0.12, lw=0)
            # bad / railed regions
            bm = self.bad[m]
            if bm.any():
                ax.fill_between(self.t[m], np.nanmin(y) if np.isfinite(y).any() else -1, np.nanmax(y) if np.isfinite(y).any() else 1,
                                where=bm, color="red", alpha=0.15, lw=0)
            if self.show_events and self.events is not None and len(self.events):
                ev = self.events[(self.events.time_s >= self.start) & (self.events.time_s <= end)]
                for et in ev.time_s:
                    ax.axvline(et, color="red", lw=0.8, ls="--")
            ax.set_xlim(self.start, end)
            if i == len(CHANNELS) - 1:
                ax.set_xlabel("time (s)")
        # phase labels on top axis
        top = self.axes[0]
        for k, b in self.blocks.iterrows():
            if b["end"] < self.start or b["start"] > end:
                continue
            mid = (max(b["start"], self.start) + min(b["end"], end)) / 2
            top.text(mid, top.get_ylim()[1], b["phase"], ha="center", va="bottom", fontsize=7)
        mode = "filtered" if self.show_filtered else "raw"
        self.fig.suptitle(f"{mode} | {self.start:.1f}–{end:.1f} s | keys: ←/→ scroll, ↑/↓ zoom, w filter, e events", fontsize=9)
        self.fig.canvas.draw_idle()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv", type=Path)
    ap.add_argument("--events", type=Path, default=None)
    ap.add_argument("--window", type=float, default=20.0)
    ap.add_argument("--png", type=str, default=None, help="start,end in seconds for a static PNG")
    ap.add_argument("--out", type=Path, default=Path("view.png"))
    ap.add_argument("--filtered", action="store_true")
    args = ap.parse_args()

    df = load_csv(args.csv)
    ev = pd.read_csv(args.events) if args.events else None
    cfg = Config()

    if args.png:
        s, e = map(float, args.png.split(","))
        v = Viewer(df, ev, cfg, window_s=e - s)
        v.show_filtered = args.filtered
        v.draw(start=s)
        v.fig.set_size_inches(12, 8)
        v.fig.savefig(args.out, dpi=110)
        print(f"saved {args.out}")
        return

    v = Viewer(df, ev, cfg, window_s=args.window)
    v.show_filtered = args.filtered
    v.draw()
    plt.show()


if __name__ == "__main__":
    main()
