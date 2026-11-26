"""Shared helpers for the experiment notebooks.

Every recording made by serial_reader.py is a CSV with one row per reading. For the
bulb ON/OFF sketch, ON and OFF readings alternate; the background-corrected signal of
a recording is mean(ON) - mean(OFF), per channel.

Import from a notebook with:
    import sys; sys.path.insert(0, "..")      # the python_scripts folder
    from common import *
"""
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
FIG_DIR = ROOT / "figures"

CHANNELS = ["R", "S", "T", "U", "V", "W"]
WAVELENGTHS = dict(zip(CHANNELS, [610, 680, 730, 760, 810, 860]))
COLUMNS = [f"AS7263_{c}" for c in CHANNELS]
CHANNEL_LABELS = [f"{c} {WAVELENGTHS[c]} nm" for c in CHANNELS]

NOMINAL_GAIN = {0: 1.0, 1: 3.7, 2: 16.0, 3: 64.0}
MS_PER_INTEGRATION_STEP = 2.8
# Smallest step between two different readings (calibrated counts), measured in experiment 1.
STEP = dict(zip(CHANNELS, [1.128, 1.049, 0.773, 0.842, 0.842, 1.168]))

# Plot colours (validated for colour-blind readers): one ink colour plus one highlight.
INK, MUTED, GRID, HIGHLIGHT, CONTRAST = "#1B2A33", "#8a8984", "#e4e3dd", "#2a78d6", "#eb6834"


def read_recording(path):
    """Load one CSV from serial_reader.py as a DataFrame (bulb column filled for old files)."""
    df = pd.read_csv(path)
    if "bulb" not in df or df["bulb"].isna().all():
        df["bulb"] = "ON"
    return df


def on_off(df):
    """(ON readings, OFF readings) as DataFrames with columns R..W."""
    rename = dict(zip(COLUMNS, CHANNELS))
    on = df.loc[df["bulb"] == "ON", COLUMNS].rename(columns=rename)
    off = df.loc[df["bulb"] == "OFF", COLUMNS].rename(columns=rename)
    return on, off


def corrected_pairs(df):
    """One row per ON/OFF pair: the ON reading minus the OFF reading of the same cycle.

    Columns R..W plus time_s (seconds since the first reading, Arduino clock) and the
    PC timestamp. Recordings without OFF readings are returned uncorrected.
    """
    on = df[df["bulb"] == "ON"].drop_duplicates("cycle").set_index("cycle")
    off = df[df["bulb"] == "OFF"].drop_duplicates("cycle").set_index("cycle")
    if len(off):
        cycles = on.index.intersection(off.index)
        values = on.loc[cycles, COLUMNS] - off.loc[cycles, COLUMNS]
    else:
        cycles = on.index
        values = on[COLUMNS]
    out = values.rename(columns=dict(zip(COLUMNS, CHANNELS)))
    out["time_s"] = (on.loc[cycles, "arduino_ms"] - df["arduino_ms"].min()) / 1000
    out["timestamp"] = on.loc[cycles, "timestamp"]
    return out.reset_index()


def characteristics(df):
    """Per-channel static characteristics of one recording (one row per channel).

    signal  = mean(ON) - mean(OFF)                    background-corrected output
    noise   = SD of the ON readings
    cv_pct  = noise / mean(ON) * 100                  repeatability
    offset  = mean(OFF)                               background offset
    snr     = signal / noise; when noise is below one resolution step (often 0, all
              readings identical) the quantisation noise step/sqrt(12) is used instead
              and resolution_limited is True.
    """
    on, off = on_off(df)
    rows = []
    for c in CHANNELS:
        mean_on = on[c].mean()
        offset = off[c].mean() if len(off) else 0.0
        noise = on[c].std(ddof=1)
        noise = 0.0 if noise < 1e-9 else noise
        floor = STEP[c] / np.sqrt(12)
        signal = mean_on - offset
        rows.append({
            "channel": c, "signal": signal, "noise": noise,
            "cv_pct": 100 * noise / mean_on if mean_on else np.nan,
            "offset": offset, "snr": signal / max(noise, floor),
            "resolution_limited": noise < floor, "max_reading": on[c].max(),
        })
    return pd.DataFrame(rows).set_index("channel")


def timing(df):
    """Acquisition time and measurement frequency of one recording."""
    t = df["arduino_ms"].dropna().sort_values().to_numpy() if "arduino_ms" in df else np.array([])
    interval = float(np.median(np.diff(t))) if len(t) > 1 else np.nan
    acq = df["acq_ms"].dropna() if "acq_ms" in df else pd.Series(dtype=float)
    return {
        "interval_ms": interval,
        "frequency_hz": 1000 / interval if interval == interval else np.nan,
        "acq_ms": float(acq.mean()) if len(acq) else np.nan,   # only with the acq_ms sketch
    }


def style(ax):
    """Quiet grid and frame for every plot."""
    ax.grid(True, color=GRID, lw=0.8)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
