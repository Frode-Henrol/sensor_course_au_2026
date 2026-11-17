"""Plot a spectral CSV from serial_reader.py with checkboxes to toggle each graph.

Usage:
    python plot_data.py                 # newest CSV in the data folder
    python plot_data.py path/to/file.csv
"""
import argparse
import csv
from datetime import datetime
from pathlib import Path
import sys

import matplotlib.pyplot as plt
from matplotlib.widgets import CheckButtons

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
TEMP_FIELD = "temperature_C"

# Channel centre wavelengths in nm (FWHM 20 nm) from the AS7262/AS7263 datasheets.
WAVELENGTHS = {
    "AS7262_V": 450, "AS7262_B": 500, "AS7262_G": 550,
    "AS7262_Y": 570, "AS7262_O": 600, "AS7262_R": 650,
    "AS7263_R": 610, "AS7263_S": 680, "AS7263_T": 730,
    "AS7263_U": 760, "AS7263_V": 810, "AS7263_W": 860,
}


def load(path):
    """Return timestamps and {column: values} for columns that contain data."""
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError(f"No readings in {path}")

    times = [datetime.fromisoformat(r["timestamp"]) for r in rows]
    skip = {"timestamp", "sensor", "temperature_F"}
    series = {}
    for field in rows[0]:
        if field in skip:
            continue
        values = [float(r[field]) if r[field] else None for r in rows]
        if any(v is not None for v in values):
            series[field] = [float("nan") if v is None else v for v in values]
    return times, series


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("csv", type=Path, nargs="?",
                        help="CSV file (default: newest CSV in the data folder)")
    args = parser.parse_args()

    path = args.csv
    if path is None:
        files = sorted(DATA_DIR.glob("*.csv"), key=lambda p: p.stat().st_mtime)
        if not files:
            print(f"No CSV files found in {DATA_DIR}", file=sys.stderr)
            return 1
        path = files[-1]

    try:
        times, series = load(path)
    except (OSError, ValueError, KeyError) as error:
        print(f"Could not read {path}: {error}", file=sys.stderr)
        return 1

    fig, ax = plt.subplots(figsize=(12, 6))
    fig.subplots_adjust(left=0.22, right=0.9)
    ax_temp = ax.twinx()  # temperature has a very different scale than the channels

    lines = {}
    for i, (name, values) in enumerate(series.items()):
        target = ax_temp if name == TEMP_FIELD else ax
        style = "--" if name == TEMP_FIELD else "-"
        if name == TEMP_FIELD:
            label = "Temp (°C)"
        else:
            label = f"{name.split('_', 1)[1]} ({WAVELENGTHS[name]} nm)"
        (lines[label],) = target.plot(times, values, style, color=f"C{i}",
                                      label=label, marker=".", markersize=3)

    ax.set_xlabel("Time")
    ax.set_ylabel("Calibrated intensity")
    ax_temp.set_ylabel("Temperature (°C)")
    ax.set_title(path.name)
    ax.grid(True, alpha=0.3)
    fig.autofmt_xdate()

    check_ax = fig.add_axes([0.02, 0.35, 0.13, 0.04 * len(lines) + 0.02])
    check = CheckButtons(check_ax, list(lines), [True] * len(lines),
                         label_props={"color": [l.get_color() for l in lines.values()]})

    def toggle(label):
        line = lines[label]
        line.set_visible(not line.get_visible())
        for axis in (ax, ax_temp):
            axis.relim(visible_only=True)
            axis.autoscale_view()
        fig.canvas.draw_idle()

    check.on_clicked(toggle)
    plt.show()
    return 0


if __name__ == "__main__":
    sys.exit(main())
