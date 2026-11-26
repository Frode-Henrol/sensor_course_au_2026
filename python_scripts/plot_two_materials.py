"""Plot and compare spectral CSV recordings from serial_reader.py.

Usage:
    python plot_data.py                       # select CSV files in a file picker
    python plot_data.py data/a.csv data/b.csv  # individual plots + overlay
    python plot_data.py --layout overlay       # combined plot only
    python plot_data.py --layout individual    # individual plots only
    python plot_data.py --latest               # newest recording
    python plot_data.py --absolute-time a.csv b.csv

All readings are assumed to have been recorded with the LED on.
Comparisons use elapsed seconds from each recording's first timestamp unless
--absolute-time is specified. Colors identify wavelengths; line styles
identify CSV recordings.
"""
import argparse
import csv
from datetime import datetime
from pathlib import Path
import sys
from textwrap import fill

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.widgets import CheckButtons

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
TEMP_FIELD = "temperature_C"

WAVELENGTHS = {
    "AS7262_V": 450, "AS7262_B": 500, "AS7262_G": 550,
    "AS7262_Y": 570, "AS7262_O": 600, "AS7262_R": 650,
    "AS7263_R": 610, "AS7263_S": 680, "AS7263_T": 730,
    "AS7263_U": 760, "AS7263_V": 810, "AS7263_W": 860,
}
CHANNELS = sorted(WAVELENGTHS, key=WAVELENGTHS.get) + [TEMP_FIELD]
STYLES = ["-", "--", ":", "-.", (0, (5, 1, 1, 1)), (0, (3, 1, 1, 1, 1, 1))]
MARKERS = [None, "o", "s", "^", "D", "v"]


def choose_files():
    """Open a file picker that accepts multiple CSV files."""
    from tkinter import Tk, filedialog

    root = Tk()
    root.withdraw()
    try:
        selected = filedialog.askopenfilenames(
            parent=root,
            initialdir=str(DATA_DIR if DATA_DIR.is_dir() else Path.cwd()),
            title="Select CSV recordings to compare",
            filetypes=[("CSV files", "*.csv"), ("All files", "*")],
        )
        return [Path(name) for name in selected]
    finally:
        root.destroy()


def load_recording(path):
    """Read timestamps and available spectral/temperature channels."""
    with path.open(newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError("No readings found")

    times = [datetime.fromisoformat(r["timestamp"]) for r in rows]
    series = {}
    for field in CHANNELS:
        values = [float(r[field]) if r.get(field) and r[field].strip()
                  else float("nan") for r in rows]
        if any(v == v for v in values):
            series[field] = values
    if not series:
        raise ValueError("No spectral or temperature readings found")
    # Order by timestamp to avoid drawing lines backwards in time.
    order = sorted(range(len(times)), key=times.__getitem__)
    return ([times[i] for i in order],
            {name: [values[i] for i in order] for name, values in series.items()})


def channel_label(name):
    if name == TEMP_FIELD:
        return "Temp (\u00b0C)"
    return f"{name.split('_', 1)[1]} ({WAVELENGTHS[name]} nm)"


def build_figure(recordings, layout="both", absolute_time=False):
    """Create individual and/or overlaid plots with shared channel controls."""
    n = len(recordings)
    elapsed = n > 1 and not absolute_time
    individual = layout in ("both", "individual") or n == 1
    overlay = n > 1 and layout in ("both", "overlay")
    ncols = min(n, 3) if individual else 1
    individual_rows = (n + ncols - 1) // ncols if individual else 0
    nrows = individual_rows + int(overlay)

    fig = plt.figure(figsize=(max(11.5, 3.0 + 5.0 * ncols), max(6.0, 1.7 + 3.5 * nrows)))
    fig.canvas.manager.set_window_title("Spectral CSV comparison")
    grid = fig.add_gridspec(nrows, ncols, left=0.22, right=0.92,
                            top=0.88, bottom=0.13, wspace=0.48, hspace=0.60)
    axes = []
    temp_axes = []
    lines = []  # (channel name, recording index, Line2D)
    present = [name for name in CHANNELS
               if any(name in series for _, _, series in recordings)]
    palette = plt.get_cmap("tab20")
    indices = list(range(0, 20, 2)) + list(range(1, 20, 2))
    colors = {name: palette(i) for name, i in zip(CHANNELS, indices)}
    # Use a neutral color for temperature, which has its own scale.
    colors[TEMP_FIELD] = "#666666"
    channel_on = dict.fromkeys(present, True)

    def add_panel(spec, file_indices, title, show_legend=False):
        ax = fig.add_subplot(spec, sharex=axes[0] if axes else None,
                             sharey=axes[0] if axes else None)
        axes.append(ax)
        ax_temp = None
        if any(TEMP_FIELD in recordings[i][2] for i in file_indices):
            ax_temp = ax.twinx()
            if temp_axes:
                ax_temp.sharey(temp_axes[0])
            temp_axes.append(ax_temp)
            ax_temp.set_ylabel("Temperature (\u00b0C)", color=colors[TEMP_FIELD])
            ax_temp.tick_params(axis="y", colors=colors[TEMP_FIELD])

        for i in file_indices:
            _, times, series = recordings[i]
            x = [(t - times[0]).total_seconds() for t in times] if elapsed else times
            style = STYLES[i % len(STYLES)]
            marker = MARKERS[(i // len(STYLES)) % len(MARKERS)] or "."
            for name, values in series.items():
                target = ax_temp if name == TEMP_FIELD else ax
                line, = target.plot(x, values, color=colors[name], linestyle=style,
                                    linewidth=1.5, marker=marker, markersize=3,
                                    markevery=1 if len(x) < 100 else max(1, len(x) // 100))
                lines.append((name, i, line))

        ax.set_title(title, fontsize=10)
        ax.set_ylabel("Calibrated intensity")
        ax.set_xlabel("Elapsed time (s)" if elapsed else "Time")
        ax.grid(True, alpha=0.25)
        if not elapsed:
            plt.setp(ax.get_xticklabels(), rotation=20, ha="right")
        if show_legend:
            handles = [Line2D([0], [0], color="0.3", linewidth=1.8,
                              linestyle=STYLES[i % len(STYLES)],
                              marker=MARKERS[(i // len(STYLES)) % len(MARKERS)],
                              label=f"{i + 1}: {recordings[i][0].name}")
                       for i in file_indices]
            fig.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.56, 0.99),
                       ncol=min(len(handles), 3), fontsize=8,
                       title="Recordings (line styles)", title_fontsize=8,
                       frameon=False)
        return ax

    if individual:
        for i, (path, _, _) in enumerate(recordings):
            add_panel(grid[i // ncols, i % ncols], [i],
                      fill(f"{i + 1}: {path.name}", width=44))
    if overlay:
        add_panel(grid[individual_rows, :], list(range(n)),
                  "Combined comparison - all recordings", show_legend=True)

    def refresh():
        for name, _, line in lines:
            line.set_visible(channel_on[name])
        for ax in axes + temp_axes:
            ax.relim(visible_only=True)
        for ax in axes + temp_axes:
            ax.autoscale_view()
        fig.canvas.draw_idle()

    labels = [channel_label(name) for name in present]
    name_by_label = dict(zip(labels, present))
    check_ax = fig.add_axes([0.015, 0.28, 0.135, 0.60])
    check_ax.set_title("Wavelengths", loc="left", fontsize=10)
    check = CheckButtons(check_ax, labels, [True] * len(labels))
    for label, name in zip(check.labels, present):
        label.set_color(colors[name])
        label.set_fontsize(9)

    def toggle_channel(label):
        name = name_by_label[label]
        channel_on[name] = not channel_on[name]
        refresh()

    check.on_clicked(toggle_channel)
    # Keep a reference to the widget for the lifetime of the figure.
    fig._channel_check = check
    fig.text(0.02, 0.24, "Toggle channels\nin every plot.", fontsize=9, va="top")
    return fig


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("csv", type=Path, nargs="*", help="One or more CSV files")
    parser.add_argument("--latest", action="store_true", help="Plot the newest CSV")
    parser.add_argument("--absolute-time", action="store_true",
                        help="Use actual timestamps instead of elapsed time")
    parser.add_argument("--layout", choices=("both", "individual", "overlay"), default="both",
                        help="Choose the plot layout (default: both)")
    args = parser.parse_args()

    paths = args.csv
    if args.latest:
        if paths:
            parser.error("--latest cannot be combined with CSV filenames")
        files = sorted(DATA_DIR.glob("*.csv"), key=lambda p: p.stat().st_mtime)
        if not files:
            print(f"No CSV files found in {DATA_DIR}", file=sys.stderr)
            return 1
        paths = [files[-1]]
    elif not paths:
        try:
            paths = choose_files()
        except Exception as error:
            print(f"Could not open file picker: {error}. Pass CSV paths instead.", file=sys.stderr)
            return 1
        if not paths:
            return 0

    recordings = []
    for path in paths:
        try:
            times, series = load_recording(path)
            recordings.append((path, times, series))
        except (OSError, ValueError, KeyError, TypeError) as error:
            print(f"Could not read {path}: {error}", file=sys.stderr)
            return 1

    build_figure(recordings, layout=args.layout, absolute_time=args.absolute_time)
    plt.show()
    return 0


if __name__ == "__main__":
    sys.exit(main())
