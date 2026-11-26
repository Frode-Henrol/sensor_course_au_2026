"""Compare mean spectral intensities from two LED-on CSV recordings.

Usage (from python_scripts):
    python compare_spectra.py
    python compare_spectra.py ../data/reference.csv ../data/sample.csv
    python compare_spectra.py reference.csv sample.csv --output ratios.csv

With no filenames, two file dialogs open: reference first, sample second.
Ratio = mean sample intensity / mean reference intensity, per wavelength.
Missing, non-numeric, and non-finite values are ignored. An unavailable mean
or a zero reference mean produces an undefined ratio (NaN), not zero.
"""
import argparse
import csv
import math
from pathlib import Path
from statistics import mean
import sys

import matplotlib.pyplot as plt

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
WAVELENGTHS = {
    "AS7262_V": 450, "AS7262_B": 500, "AS7262_G": 550,
    "AS7262_Y": 570, "AS7262_O": 600, "AS7262_R": 650,
    "AS7263_R": 610, "AS7263_S": 680, "AS7263_T": 730,
    "AS7263_U": 760, "AS7263_V": 810, "AS7263_W": 860,
}
CHANNELS = sorted(WAVELENGTHS, key=WAVELENGTHS.get)


def choose_files():
    """Select denominator and numerator in separate file dialogs."""
    from tkinter import Tk, filedialog

    root = Tk()
    root.withdraw()
    try:
        initialdir = str(DATA_DIR if DATA_DIR.is_dir() else Path.cwd())
        reference = filedialog.askopenfilename(
            parent=root, initialdir=initialdir,
            title="1 of 2: Select REFERENCE CSV (denominator)",
            filetypes=[("CSV files", "*.csv"), ("All files", "*")],
        )
        if not reference:
            return None
        sample = filedialog.askopenfilename(
            parent=root, initialdir=str(Path(reference).parent),
            title="2 of 2: Select SAMPLE CSV (numerator)",
            filetypes=[("CSV files", "*.csv"), ("All files", "*")],
        )
        if not sample:
            return None
        return Path(reference), Path(sample)
    finally:
        root.destroy()


def load_means(path):
    """Calculate a separate arithmetic mean for every available channel."""
    readings = {channel: [] for channel in CHANNELS}
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            for channel in CHANNELS:
                try:
                    value = float(row.get(channel, ""))
                except (TypeError, ValueError):
                    continue
                if math.isfinite(value):
                    readings[channel].append(value)
    if not any(readings.values()):
        raise ValueError("No valid spectral readings found")
    return {channel: (mean(values) if values else math.nan, len(values))
            for channel, values in readings.items()}


def compare(reference, sample):
    results = []
    for channel in CHANNELS:
        ref, ref_n = reference[channel]
        sam, sam_n = sample[channel]
        ratio = (sam / ref if math.isfinite(ref) and ref != 0
                 and math.isfinite(sam) else math.nan)
        results.append({
            "wavelength_nm": WAVELENGTHS[channel],
            "channel": channel,
            "reference_mean": ref,
            "sample_mean": sam,
            "ratio": ratio,
            "reference_n": ref_n,
            "sample_n": sam_n,
        })
    return results


def print_results(results, reference, sample):
    print(f"\nReference (denominator): {reference.name}")
    print(f"Sample (numerator):      {sample.name}\n")
    print(f"{'nm':>5} {'Reference mean':>15} {'Sample mean':>15} "
          f"{'Ratio':>12} {'Ref n':>7} {'Sample n':>9}")
    print("-" * 69)
    for row in results:
        print(f"{row['wavelength_nm']:>5} {row['reference_mean']:>15.6g} "
              f"{row['sample_mean']:>15.6g} {row['ratio']:>12.6g} "
              f"{row['reference_n']:>7} {row['sample_n']:>9}")
    if any(not math.isfinite(row['ratio']) for row in results):
        print("\nNaN = missing valid readings or a zero reference mean.")
    if any(row['reference_mean'] < 0 for row in results):
        print("Warning: negative reference means found; interpret ratios with care.")


def plot_results(results, reference, sample):
    # Only show wavelengths with a valid mean in at least one recording.
    available = [row for row in results
                 if math.isfinite(row['reference_mean'])
                 or math.isfinite(row['sample_mean'])]
    wavelengths = [row['wavelength_nm'] for row in available]
    ref_rows = [row for row in available if math.isfinite(row['reference_mean'])]
    sam_rows = [row for row in available if math.isfinite(row['sample_mean'])]
    ratio_rows = [row for row in available if math.isfinite(row['ratio'])]

    fig, (ax_mean, ax_ratio) = plt.subplots(2, 1, figsize=(11, 8), sharex=True,
                                           constrained_layout=True)
    ax_mean.plot([row['wavelength_nm'] for row in ref_rows],
                 [row['reference_mean'] for row in ref_rows], 'o-',
                 label=f'Reference: {reference.name}')
    ax_mean.plot([row['wavelength_nm'] for row in sam_rows],
                 [row['sample_mean'] for row in sam_rows], 's--',
                 label=f'Sample: {sample.name}')
    ax_mean.set_title('Mean intensity per measured wavelength')
    ax_mean.set_ylabel('Mean calibrated intensity')
    ax_mean.legend(fontsize=9)

    if ratio_rows:
        ax_ratio.plot([row['wavelength_nm'] for row in ratio_rows],
                      [row['ratio'] for row in ratio_rows], 'o-',
                      label='Sample / reference')
    else:
        ax_ratio.text(0.5, 0.5, 'No wavelengths with a defined ratio',
                      transform=ax_ratio.transAxes, ha='center', va='center')
    ax_ratio.axhline(1, linestyle='--', color='gray', label='Equal intensity (1.0)')
    ax_ratio.set_title('Spectral intensity ratio')
    ax_ratio.set_ylabel('Ratio (sample / reference)')
    ax_ratio.set_xlabel('Wavelength (nm)')
    ax_ratio.set_xticks(wavelengths)
    ax_ratio.tick_params(axis='x', labelrotation=35)
    ax_ratio.legend(fontsize=9)
    for ax in (ax_mean, ax_ratio):
        ax.grid(True, alpha=0.25)
        ax.margins(x=0.05)

    # Lines guide the eye between measured channels; no values are imputed.
    omitted = [str(row['wavelength_nm']) for row in results if row not in available]
    if omitted:
        print(f"\nWavelengths omitted from plots (no valid data in either file): {', '.join(omitted)} nm")
    undefined = [str(row['wavelength_nm']) for row in available
                 if not math.isfinite(row['ratio'])]
    if undefined:
        print(f"Undefined ratios not plotted: {', '.join(undefined)} nm")
    return fig


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('reference', nargs='?', type=Path, help='Reference CSV (denominator)')
    parser.add_argument('sample', nargs='?', type=Path, help='Sample CSV (numerator)')
    parser.add_argument('--output', type=Path, help='Optional CSV output path for mean values and ratios')
    args = parser.parse_args()
    if (args.reference is None) != (args.sample is None):
        parser.error('Provide both reference and sample filenames, or neither to open the file picker.')
    if args.reference is None:
        try:
            selection = choose_files()
        except Exception as error:
            print(f'Could not open file picker: {error}. Supply two CSV paths instead.', file=sys.stderr)
            return 1
        if selection is None:
            return 0
        reference, sample = selection
    else:
        reference, sample = args.reference, args.sample
    try:
        results = compare(load_means(reference), load_means(sample))
        print_results(results, reference, sample)
        if args.output:
            if args.output.resolve() in (reference.resolve(), sample.resolve()):
                raise ValueError('Output must not overwrite either input CSV')
            with args.output.open('w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=list(results[0]))
                writer.writeheader()
                writer.writerows(results)
            print(f'\nResults saved to {args.output}')
    except (OSError, ValueError, csv.Error) as error:
        print(f'Error: {error}', file=sys.stderr)
        return 1
    plot_results(results, reference, sample)
    plt.show()
    return 0


if __name__ == '__main__':
    sys.exit(main())
