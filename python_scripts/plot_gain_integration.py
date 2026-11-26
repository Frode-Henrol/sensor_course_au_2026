"""Plot the gain test (a-files) and the integration-time test (b-files).

a-files: a<n>_<gain setting>_50_*.csv   gain settings 0-3 = 1x, 3.7x, 16x, 64x, integration 50
b-files: b<n>_2_<integration>_*.csv     gain 16x, integration settings 10-200 (x 2.8 ms)

Each recording is reduced to its mean bulb-ON reading minus its mean bulb-OFF reading.

Outputs: figures/gain_test.png, figures/integration_test.png
Usage:   python plot_gain_integration.py
"""
import csv
from pathlib import Path
import re
import sys

import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
FIG_DIR = ROOT / "figures"
CHANNELS = ["R", "S", "T", "U", "V", "W"]
WAVELENGTHS = dict(zip(CHANNELS, [610, 680, 730, 760, 810, 860]))
NOMINAL_GAIN = {0: 1.0, 1: 3.7, 2: 16.0, 3: 64.0}
MS_PER_STEP = 2.8

INK, MUTED, GRID = "#1B2A33", "#8a8984", "#e4e3dd"
MEASURED = "#2a78d6"


def signal(path):
    """Mean bulb-ON reading minus mean bulb-OFF reading, per channel."""
    on, off = [], []
    with path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            values = [float(row[f"AS7263_{c}"]) for c in CHANNELS]
            (on if row["bulb"] == "ON" else off).append(values)
    dark = np.mean(off, axis=0) if off else 0.0
    return np.mean(on, axis=0) - dark


def load(prefix, pattern):
    """{setting: signal array} for files like a1_0_50_*.csv."""
    result = {}
    for path in sorted(DATA_DIR.glob(f"{prefix}*.csv")):
        match = re.match(pattern, path.name)
        if match:
            result[int(match.group(1))] = signal(path)
    return result


def style(ax):
    ax.grid(True, color=GRID, lw=0.8)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)


def label_line_ends(ax, x, ys, names, min_gap_decades=0.12):
    """Direct labels at the right end of each line, nudged apart on a log y-axis."""
    order = np.argsort(ys)
    placed = []
    for i in order:
        y = np.log10(ys[i])
        if placed and y - placed[-1] < min_gap_decades:
            y = placed[-1] + min_gap_decades
        placed.append(y)
        ax.annotate(names[i], (x, ys[i]), xytext=(x * 1.12, 10 ** y), fontsize=9, color=INK,
                    va="center", arrowprops={"arrowstyle": "-", "color": GRID, "lw": 0.8})


def plot_gain(gains):
    settings = sorted(gains)
    nominal = np.array([NOMINAL_GAIN[s] for s in settings])
    counts = np.array([gains[s] for s in settings])          # (n_gains, 6)
    names = [f"{c} {WAVELENGTHS[c]} nm" for c in CHANNELS]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.2), gridspec_kw={"width_ratios": [1.15, 1]})
    for j in range(len(CHANNELS)):
        ax1.plot(nominal, counts[:, j], color=INK, lw=1.5, marker="o", ms=5)
    label_line_ends(ax1, nominal[-1], counts[-1], names)
    ax1.set_xscale("log"); ax1.set_yscale("log")
    ax1.set_xticks(nominal, [f"{g:g}×" for g in nominal])
    ax1.set_xlim(0.8, 160)
    ax1.set_xlabel("Gain setting (nominal)")
    ax1.set_ylabel("Counts (bulb ON − OFF, log scale)")
    ax1.set_title("Signal rises with gain on all six channels", fontsize=12, loc="left")
    style(ax1)

    # Measured gain step between neighbouring settings vs. the nominal step.
    steps = [f"{nominal[i]:g}× → {nominal[i + 1]:g}×" for i in range(len(nominal) - 1)]
    for i in range(len(steps)):
        measured = counts[i + 1] / counts[i]
        dev = 100 * (measured / (nominal[i + 1] / nominal[i]) - 1)
        ax2.scatter(np.full(len(dev), i), dev, s=36, color=MUTED, zorder=3,
                    label="each channel" if i == 0 else None)
        mean = dev.mean()
        ax2.scatter([i], [mean], s=140, marker="_", color=MEASURED, linewidth=3, zorder=4,
                    label="mean of channels" if i == 0 else None)
        ax2.annotate(f"{mean:+.1f}%", (i, mean), xytext=(14, 0), textcoords="offset points",
                     fontsize=10, color=INK, va="center")
    ax2.axhline(0, color=INK, lw=1, ls="--")
    ax2.text(len(steps) - 0.55, 0.4, "nominal", fontsize=9, color=INK)
    ax2.set_xticks(range(len(steps)), steps)
    ax2.set_xlim(-0.5, len(steps) - 0.3)
    ax2.set_ylabel("Measured step vs. nominal step (%)")
    ax2.set_title("Real gain steps differ from the nominal ones", fontsize=12, loc="left")
    first_dev = 100 * (counts[1] / counts[0] / (nominal[1] / nominal[0]) - 1)
    ax2.annotate("wide spread: 1× readings are\ncoarse (T, U only 6–9 counts)",
                 (0, first_dev.min()), xytext=(-40, -16), textcoords="offset points",
                 fontsize=9, color=INK, va="top")
    style(ax2)
    ax2.legend(frameon=False, loc="lower left", bbox_to_anchor=(0.0, 0.18))

    fig.suptitle("Gain test: white reference, integration setting 50 (140 ms)", fontsize=13,
                 x=0.01, ha="left")
    fig.tight_layout()
    return fig


def plot_integration(integ):
    settings = np.array(sorted(integ))
    ms = settings * MS_PER_STEP
    counts = np.array([integ[s] for s in settings])          # (n_settings, 6)
    names = [f"{c} {WAVELENGTHS[c]} nm" for c in CHANNELS]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.2), gridspec_kw={"width_ratios": [1.15, 1]})
    residuals, r2 = [], []
    for j in range(len(CHANNELS)):
        k, b = np.polyfit(ms, counts[:, j], 1)
        fit = k * ms + b
        residuals.append(100 * (counts[:, j] - fit) / fit)
        r2.append(1 - np.sum((counts[:, j] - fit) ** 2) / np.sum((counts[:, j] - counts[:, j].mean()) ** 2))
        line_x = np.linspace(ms[0] * 0.9, ms[-1] * 1.05, 50)
        ax1.plot(line_x, k * line_x + b, color=MEASURED, lw=1, alpha=0.6,
                 label="straight-line fit" if j == 0 else None)
        ax1.plot(ms, counts[:, j], "o", color=INK, ms=5, label="measured" if j == 0 else None)
    label_line_ends(ax1, ms[-1], counts[-1], names)
    ax1.set_xscale("log"); ax1.set_yscale("log")
    ax1.set_xticks(ms, [f"{m:g}" for m in ms])
    ax1.set_xlim(22, 1200)
    ax1.set_xlabel("Integration time (ms, log scale)")
    ax1.set_ylabel("Counts (bulb ON − OFF, log scale)")
    ax1.set_title("Counts are proportional to integration time", fontsize=12, loc="left")
    ax1.legend(frameon=False, loc="upper left")
    style(ax1)

    residuals = np.array(residuals)                           # (6, n_settings)
    for j in range(len(CHANNELS)):
        ax2.plot(ms, residuals[j], "o", color=MUTED, ms=6, label="each channel" if j == 0 else None)
    worst = np.unravel_index(np.abs(residuals).argmax(), residuals.shape)
    ax2.annotate(f"{CHANNELS[worst[0]]}: {residuals[worst]:+.1f}%\n(weakest channel, few counts)",
                 (ms[worst[1]], residuals[worst]), xytext=(18, 0), textcoords="offset points",
                 fontsize=9, color=INK, va="center")
    ax2.axhline(0, color=INK, lw=1, ls="--")
    ax2.axhspan(-1, 1, color=MEASURED, alpha=0.08, lw=0)
    ax2.text(ms[-1], 1.08, "±1%", fontsize=9, color=INK, ha="right")
    ax2.set_xscale("log")
    ax2.set_xticks(ms, [f"{m:g}" for m in ms])
    ax2.set_ylim(-2, 2)
    ax2.set_xlabel("Integration time (ms, log scale)")
    ax2.set_ylabel("Deviation from straight line (%)")
    ax2.set_title(f"Linear within {np.abs(residuals).max():.1f}%  (R² ≥ {min(r2):.6f})",
                  fontsize=12, loc="left")
    ax2.legend(frameon=False, loc="lower right")
    style(ax2)

    fig.suptitle("Integration-time test: white reference, gain 16×", fontsize=13, x=0.01, ha="left")
    fig.tight_layout()
    return fig


def main():
    gains = load("a", r"a\d+_(\d)_50_\d{8}_\d{6}\.csv$")
    integ = load("b", r"b\d+_2_(\d+)_\d{8}_\d{6}\.csv$")
    if len(gains) < 2 or len(integ) < 2:
        print(f"Need at least two a- and b-files in {DATA_DIR}; found {len(gains)} and {len(integ)}.",
              file=sys.stderr)
        return 1
    FIG_DIR.mkdir(exist_ok=True)
    plot_gain(gains).savefig(FIG_DIR / "gain_test.png", dpi=150)
    plot_integration(integ).savefig(FIG_DIR / "integration_test.png", dpi=150)
    print(f"Saved gain_test.png ({len(gains)} gains) and integration_test.png "
          f"({len(integ)} settings) in {FIG_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
