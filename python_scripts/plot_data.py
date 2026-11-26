"""Plot a spectral CSV from serial_reader.py with checkboxes to toggle each graph.

Bulb ON/OFF recordings get two plots: raw ON vs OFF readings, then ON minus OFF.

Usage:
    python plot_data.py                 # newest CSV anywhere under data/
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


def dark_corrected(rows):
    """For bulb ON/OFF recordings: keep ON rows minus the same cycle's OFF (dark) row."""
    dark = {r["cycle"]: r for r in rows if r["bulb"] == "OFF"}
    corrected = []
    for row in rows:
        if row["bulb"] != "ON":
            continue
        row = dict(row)
        off = dark.get(row["cycle"])
        if off is not None:
            for field in WAVELENGTHS:
                if row.get(field) and off.get(field):
                    row[field] = str(float(row[field]) - float(off[field]))
        corrected.append(row)
    return corrected


SKIP = {"timestamp", "material", "sensor", "cycle", "bulb", "arduino_ms", "acq_ms", "temperature_F"}


def to_series(rows):
    """Return timestamps and {column: values} for columns that contain data."""
    times = [datetime.fromisoformat(r["timestamp"]) for r in rows]
    series = {}
    for field in rows[0]:
        if field in SKIP:
            continue
        values = [float(r[field]) if r[field] else None for r in rows]
        if any(v is not None for v in values):
            series[field] = [float("nan") if v is None else v for v in values]
    return times, series


def load_panels(path):
    """Return [(title, [(group, rows, linestyle), ...]), ...], one entry per subplot."""
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError(f"No readings in {path}")
    if not rows[0].get("bulb"):
        return [(path.name, [(None, rows, "-")])]

    on = [r for r in rows if r["bulb"] == "ON"]
    off = [r for r in rows if r["bulb"] == "OFF"]
    corrected = dark_corrected(rows)
    if not on:
        raise ValueError(f"No bulb-ON readings in {path}")
    raw_panel = [("ON", on, "-")] + ([("OFF", off, ":")] if off else [])
    return [
        (f"{path.name}: raw readings, bulb ON (solid) vs OFF (dotted)", raw_panel),
        ("Bulb ON minus dark (OFF) reading", [(None, corrected, "-")]),
    ]


def channel_label(name):
    if name == TEMP_FIELD:
        return "Temp (°C)"
    return f"{name.split('_', 1)[1]} ({WAVELENGTHS[name]} nm)"


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("csv", type=Path, nargs="?",
                        help="CSV file (default: newest CSV anywhere under data/)")
    args = parser.parse_args()

    path = args.csv
    if path is None:
        files = sorted(DATA_DIR.rglob("*.csv"), key=lambda p: p.stat().st_mtime)
        if not files:
            print(f"No CSV files found in {DATA_DIR}", file=sys.stderr)
            return 1
        path = files[-1]

    try:
        panels = load_panels(path)
    except (OSError, ValueError, KeyError) as error:
        print(f"Could not read {path}: {error}", file=sys.stderr)
        return 1

    fig, axes = plt.subplots(len(panels), 1, figsize=(12, 4 + 3 * len(panels)),
                             sharex=True, squeeze=False)
    axes = axes[:, 0]
    fig.subplots_adjust(left=0.22, right=0.9, hspace=0.3)

    all_axes = []
    lines = []           # (channel label, bulb group or None, Line2D)
    colors = {}          # channel label -> colour
    for ax, (title, datasets) in zip(axes, panels):
        ax_temp = ax.twinx()  # temperature has a very different scale than the channels
        all_axes += [ax, ax_temp]
        for k, (group, rows, style) in enumerate(datasets):
            times, series = to_series(rows)
            for name, values in series.items():
                if name == TEMP_FIELD and k > 0:
                    continue  # one temperature line per panel is enough
                label = channel_label(name)
                color = colors.setdefault(label, f"C{len(colors)}")
                is_temp = name == TEMP_FIELD
                (line,) = (ax_temp if is_temp else ax).plot(
                    times, values, "--" if is_temp else style, color=color,
                    marker=".", markersize=3)
                lines.append((label, None if is_temp else group, line))
        ax.set_title(title)
        ax.set_ylabel("Calibrated intensity")
        ax_temp.set_ylabel("Temperature (°C)")
        ax.grid(True, alpha=0.3)
    axes[-1].set_xlabel("Time")
    fig.autofmt_xdate()

    channel_on = {label: True for label in colors}
    group_on = {"ON": True, "OFF": True}

    def refresh(_=None):
        for label, group, line in lines:
            line.set_visible(channel_on[label] and (group is None or group_on[group]))
        for axis in all_axes:
            axis.relim(visible_only=True)
            axis.autoscale_view()
        fig.canvas.draw_idle()

    def toggle_channel(label):
        channel_on[label] = not channel_on[label]
        refresh()

    def toggle_group(label):
        key = label.split()[1]  # "Bulb ON (solid)" -> "ON"
        group_on[key] = not group_on[key]
        refresh()

    widgets = []  # keep references, otherwise the checkboxes stop responding
    check_ax = fig.add_axes([0.02, 0.45, 0.13, 0.04 * len(colors) + 0.02])
    check = CheckButtons(check_ax, list(colors), [True] * len(colors),
                         label_props={"color": list(colors.values())})
    check.on_clicked(toggle_channel)
    widgets.append(check)

    if any(group for _, group, _ in lines):
        group_ax = fig.add_axes([0.02, 0.3, 0.13, 0.1])
        group_check = CheckButtons(group_ax, ["Bulb ON (solid)", "Bulb OFF (dotted)"],
                                   [True, True])
        group_check.on_clicked(toggle_group)
        widgets.append(group_check)

    plt.show()
    return 0


if __name__ == "__main__":
    sys.exit(main())
