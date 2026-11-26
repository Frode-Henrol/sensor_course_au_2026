"""One-off: compare the metal and plastic recordings as spectra in the same plot.

Left: mean calibrated intensity per channel (log scale, shaded = ±1 std).
Right: each reading divided by its own sum, so only the spectral shape is compared.

Usage: python compare_metal_plastic.py
"""
import csv
from pathlib import Path
import statistics

import matplotlib.pyplot as plt

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
FILES = {"Metal": DATA_DIR / "metal.csv", "Plastic": DATA_DIR / "plastic.csv"}
CHANNELS = ["R", "S", "T", "U", "V", "W"]
WAVELENGTHS = [610, 680, 730, 760, 810, 860]  # AS7263 channel centres, nm


def load_spectra(path):
    with path.open(newline="", encoding="utf-8") as f:
        return [[float(row[f"AS7263_{ch}"]) for ch in CHANNELS] for row in csv.DictReader(f)]


def mean_std(spectra):
    columns = list(zip(*spectra))
    return ([statistics.mean(c) for c in columns],
            [statistics.stdev(c) if len(c) > 1 else 0.0 for c in columns])


fig, (ax_raw, ax_norm) = plt.subplots(1, 2, figsize=(13, 5))

for i, (name, path) in enumerate(FILES.items()):
    spectra = load_spectra(path)
    normalized = [[v / sum(s) for v in s] for s in spectra]
    for ax, data in ((ax_raw, spectra), (ax_norm, normalized)):
        mean, std = mean_std(data)
        lower = [m - s for m, s in zip(mean, std)]
        upper = [m + s for m, s in zip(mean, std)]
        ax.plot(WAVELENGTHS, mean, "o-", color=f"C{i}", label=f"{name} (n={len(data)})")
        ax.fill_between(WAVELENGTHS, lower, upper, color=f"C{i}", alpha=0.2)

ax_raw.set_yscale("log")
ax_raw.set_title("Mean spectrum")
ax_raw.set_ylabel("Calibrated intensity (log scale)")
ax_norm.set_title("Normalized spectrum (each reading / its sum)")
ax_norm.set_ylabel("Fraction of total signal")

for ax in (ax_raw, ax_norm):
    ax.set_xlabel("Wavelength (nm)")
    ax.set_xticks(WAVELENGTHS, [f"{ch}\n{wl}" for ch, wl in zip(CHANNELS, WAVELENGTHS)])
    ax.grid(True, alpha=0.3)
    ax.legend()

fig.suptitle("Metal vs. plastic, AS7263 NIR spectrum")
fig.tight_layout()
plt.show()
