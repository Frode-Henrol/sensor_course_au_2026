"""Look for spectral patterns that separate plastic from non-plastic objects.

Every recording in data/prop_scans/ is reduced to one mean spectrum per object (the 50 readings
of one object vary by <1%, so they are repeats, not independent samples). Spectra are
divided by the white-paper recording, which cancels the LED's own spectrum and the
channel sensitivities, leaving each object's reflectance relative to white paper.

Outputs (figures/ folder):
    spectral_shapes.png  - reflectance shape per object, one panel per category
    flatness_map.png     - brightness vs. deviation from a paper-like (flat) spectrum
and a console table plus a leave-one-object-out classifier check.

Usage: python analyze_materials.py   (or open material_survey.ipynb next to this file)
"""
import csv
from pathlib import Path
import re
import sys
import warnings

import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[2]   # repo root (python_scripts/material_survey/..)
DATA_DIR = ROOT / "data" / "prop_scans"
FIG_DIR = ROOT / "figures"
CHANNELS = ["R", "S", "T", "U", "V", "W"]
WAVELENGTHS = [610, 680, 730, 760, 810, 860]
REFERENCE = "paper_white"
FLAT_THRESHOLD = 0.10  # chosen by eye from this dataset, not validated on new objects

# Colour shows the answer we care about (blue = plastic, orange = not plastic,
# grey = metal or unknown); marker shape shows the material group.
PLASTIC, NOT_PLASTIC = "#2a78d6", "#eb6834"
CATEGORIES = {  # name: (colour, marker); order is fixed
    "plastic": (PLASTIC, "o"),
    "paper / wood": (NOT_PLASTIC, "s"),
    "glass": (NOT_PLASTIC, "D"),
    "textile (fibre unknown)": ("#8a8984", "P"),
    "metal": ("#5f5e5a", "^"),
    "mixed / uncertain": ("#a8a79f", "X"),
}
NON_PLASTIC_GROUPS = ("paper / wood", "glass")

# (filename prefix, category, short label). Edit here if an object is mislabelled.
LABELS = [
    ("bicycle_front_light_backside", "plastic", "bike light back"),
    ("black_care_plastic_iphonecover", "plastic", "black phone cover"),
    ("blue_plastic_solder_sucker", "plastic", "blue solder sucker"),
    ("clear_side_bicycle_front_lamp", "plastic", "bike lamp clear"),
    ("pencil_plastic", "plastic", "plastic pencil"),
    ("pla_plastic_does_not_fill_area", "plastic", "PLA (partial)"),
    ("plastic_back_transparent_woodentable", "plastic", "clear plastic on wood"),
    ("plastic_bottle_side_transparent", "plastic", "bottle side"),
    ("plastic_box_with_plastic_screwdrivers", "plastic", "screwdriver box"),
    ("plastic_card_arla", "plastic", "Arla card"),
    ("plastic_card_fitness_world", "plastic", "Fitness World card"),
    ("red_boxcutter_plastic", "plastic", "red box cutter"),
    ("foam_from_soldering_gun", "plastic", "yellow packing foam"),
    ("platic_trash_can_grey", "plastic", "grey trash can"),
    ("red_circle_plastic", "plastic", "red plastic disc"),
    ("white_circle_plastic", "plastic", "white plastic disc"),
    ("white_paper", "paper / wood", "white paper (25 Nov)"),
    ("paper_white", "paper / wood", "white paper (ref)"),
    ("white_lined_paper", "paper / wood", "lined paper"),
    ("wooden_table_asketr", "paper / wood", "ash table"),
    ("wooden_light_floor", "paper / wood", "light wood floor"),
    ("brown_cardboard_envelope", "paper / wood", "brown envelope"),
    ("carboard_with_prings", "paper / wood", "printed cardboard"),
    ("grey_cardboard_shiny", "paper / wood", "shiny grey cardboard"),
    ("shiny_cardboard_turkish", "paper / wood", "shiny turquoise cardboard"),
    ("iphone16screen", "glass", "iPhone screen"),
    ("iphone_16_pro_backside", "glass", "iPhone back"),
    ("transparent_glass_with_black", "glass", "clear glass on black"),
    ("green_wool_shirt", "textile (fibre unknown)", "green wool shirt"),
    ("bed_fabric_grey", "textile (fibre unknown)", "grey bed fabric"),
    ("white_fabric_pillow", "textile (fibre unknown)", "white pillow"),
    ("black_back_strap", "textile (fibre unknown)", "black strap fabric"),
    ("stuffed_animal", "textile (fibre unknown)", "stuffed animal"),
    ("lenovo_yoga", "metal", "Lenovo lid"),
    ("metal_pincers", "metal", "pincers"),
    ("ssd_backside_metal", "metal", "SSD back"),
    ("tang_ende_spids_metal", "metal", "plier tip"),
    # Mixed or unclear: kept out of the plastic / non-plastic comparison.
    ("black_eletric_tape", "mixed / uncertain", "black tape + paper"),
    ("large_red_electrical_tape", "mixed / uncertain", "red tape + paper"),
    ("metal_and_yellow_plastic", "mixed / uncertain", "sharpener metal+plastic"),
    ("bottle_transparent_but_at_the_label", "mixed / uncertain", "bottle at label"),
    ("garmin_forerunner", "mixed / uncertain", "silicone watch band"),
    ("wooden_table_aske_tr_c53mm", "mixed / uncertain", "ash table @ 53 mm"),
    ("white_foam_fabric_on_bed", "mixed / uncertain", "foam + fabric (bed)"),
    ("black_mouse_mat", "mixed / uncertain", "mouse mat (fabric+rubber)"),
    ("grey_logitech_mx_keys", "mixed / uncertain", "MX Keys (metal+plastic)"),
]


# Nudges (points) for scatter labels that would otherwise overlap.
LABEL_OFFSETS = {
    "light wood floor": (-45, -32), "foam + fabric (bed)": (-135, -12),
    "iPhone screen": (6, -12), "red box cutter": (-10, -26),
    "sharpener metal+plastic": (8, -16), "Fitness World card": (-100, 3),
    "grey trash can": (-5, 26),
}
# Labels for the crowded bottom-right corner, placed in a column (data coordinates).
LABEL_COLUMN = {
    "white plastic disc": (1.3, 0.095), "white pillow": (1.3, 0.072),
    "ash table": (1.3, 0.050), "white paper (25 Nov)": (1.3, 0.028),
    "lined paper": (1.3, 0.006), "white paper (ref)": (1.3, -0.014),
}
LEADER_LINE = {"arrowstyle": "-", "color": "#a8a79f", "lw": 0.7, "shrinkA": 0,
               "shrinkB": 4}


def label_for(stem):
    for prefix, category, short in LABELS:
        if stem.startswith(prefix):
            return category, short
    return "mixed / uncertain", stem[:24] + " (unlabelled)"


def load_objects():
    """Return {stem: array(n_readings, 6)} of bulb-ON readings, skipping empty files."""
    objects, empty = {}, []
    for path in sorted(DATA_DIR.glob("*.csv")):
        with path.open(newline="", encoding="utf-8") as f:
            rows = [r for r in csv.DictReader(f)
                    if r.get("bulb", "ON") in ("ON", "") and r.get("AS7263_R")]
        stem = re.sub(r"_\d{8}_\d{6}$", "", path.stem)
        if rows:
            objects[stem] = np.array([[float(r[f"AS7263_{c}"]) for c in CHANNELS]
                                      for r in rows])
        else:
            empty.append(path.name)
    return objects, empty


def describe(objects):
    """Per object: mean spectrum relative to paper, brightness and flatness."""
    reference = objects[REFERENCE].mean(axis=0)
    result = {}
    for stem, readings in objects.items():
        relative = readings.mean(axis=0) / reference
        log_rel = np.log(relative)
        shape = log_rel - log_rel.mean()        # brightness removed
        category, short = label_for(stem)
        result[stem] = {
            "category": category, "short": short, "n": len(readings),
            "shape": np.exp(shape),             # 1.0 = same shape as white paper
            "brightness": float(np.exp(log_rel.mean())),
            "deviation": float(shape.std()),    # 0 = perfectly paper-like
            "repeat_cv": float((readings.std(axis=0) / readings.mean(axis=0)).max()),
        }
    return result


def plot_shapes(info):
    fig, axes = plt.subplots(2, 3, figsize=(15, 8), sharey=True)
    for ax, (category, (colour, marker)) in zip(axes.flat, CATEGORIES.items()):
        members = [d for d in info.values() if d["category"] == category]
        for d in members:
            ax.plot(WAVELENGTHS, d["shape"], color=colour, lw=1.5, marker=marker,
                    ms=4, alpha=0.85)
        ax.axhline(1, color="#6b6a64", lw=1, ls="--")
        ax.set_title(f"{category} ({len(members)})", fontsize=11)
        ax.set_xticks(WAVELENGTHS, [f"{c}\n{w}" for c, w in zip(CHANNELS, WAVELENGTHS)],
                      fontsize=8)
        ax.set_yscale("log")
        ax.set_yticks([0.25, 0.5, 1, 2, 4], ["0.25", "0.5", "1", "2", "4"])
        ax.grid(True, axis="y", color="#e4e3dd", lw=0.8)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
    for ax in axes[:, 0]:
        ax.set_ylabel("Reflectance shape vs. white paper\n(1 = same as paper)")
    fig.suptitle("Spectral shape relative to white paper (brightness removed); "
                 "dashed line = paper", fontsize=12)
    fig.supxlabel("Channel / wavelength (nm)", fontsize=10)
    fig.tight_layout()
    return fig


def plot_flatness(info):
    fig, ax = plt.subplots(figsize=(14, 9))
    ax.axhspan(-0.02, FLAT_THRESHOLD, color=NOT_PLASTIC, alpha=0.07, lw=0)
    ax.axhline(FLAT_THRESHOLD, color="#6b6a64", lw=1, ls="--")
    ax.text(0.0155, FLAT_THRESHOLD - 0.012, "paper-like (flat) below this line",
            fontsize=9, color="#4a4944", va="top")
    for category, (colour, marker) in CATEGORIES.items():
        members = [d for d in info.values() if d["category"] == category]
        ax.scatter([d["brightness"] for d in members], [d["deviation"] for d in members],
                   s=70, color=colour, marker=marker, edgecolor="white", linewidth=1.5,
                   label=category, zorder=3)
        for d in members:
            point = (d["brightness"], d["deviation"])
            if d["short"] in LABEL_COLUMN:  # crowded bottom-right corner: column on the right
                ax.annotate(d["short"], point, xytext=LABEL_COLUMN[d["short"]], textcoords="data",
                            fontsize=8, color="#3a3935", va="center", arrowprops=LEADER_LINE)
            else:
                ax.annotate(d["short"], point, fontsize=8, color="#3a3935",
                            xytext=LABEL_OFFSETS.get(d["short"], (6, 3)), textcoords="offset points",
                            arrowprops=LEADER_LINE if d["short"] in LABEL_OFFSETS else None)
    ax.set_xscale("log")
    ax.set_xticks([0.02, 0.05, 0.1, 0.2, 0.5, 1, 2],
                  ["0.02", "0.05", "0.1", "0.2", "0.5", "1", "2"])
    ax.set_xlim(0.015, 3.2)
    ax.set_ylim(-0.02, 0.9)
    ax.set_xlabel("Brightness relative to white paper (log scale)")
    ax.set_ylabel("Deviation from paper-like spectral shape")
    ax.set_title("Matte, uncoloured surfaces sit below the line whatever they are made of; "
                 "colour, print and shine push them above it", fontsize=12)
    ax.grid(True, color="#e4e3dd", lw=0.8)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.legend(frameon=False, loc="upper right")
    fig.tight_layout()
    return fig


def leave_one_object_out(objects, info):
    """Train on all objects but one, predict the held-out one. Returns {model: wrong}."""
    try:
        from sklearn.linear_model import LogisticRegression
        from sklearn.neighbors import KNeighborsClassifier
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import StandardScaler
    except ImportError:
        return None
    reference = objects[REFERENCE].mean(axis=0)

    def features(readings):
        log_rel = np.log(readings / reference)
        return np.column_stack([log_rel - log_rel.mean(axis=1, keepdims=True),
                                log_rel.mean(axis=1)])

    keys = [k for k, d in info.items()
            if d["category"] in ("plastic",) + NON_PLASTIC_GROUPS]
    models = {
        "logistic regression": lambda: make_pipeline(
            StandardScaler(), LogisticRegression(class_weight="balanced", max_iter=2000)),
        "nearest neighbours": lambda: make_pipeline(
            StandardScaler(), KNeighborsClassifier(n_neighbors=50)),
    }
    results = {}
    for name, make in models.items():
        wrong = []
        for held_out in keys:
            train = [k for k in keys if k != held_out]
            X = np.vstack([features(objects[k]) for k in train])
            y = np.concatenate([[info[k]["category"] == "plastic"] * len(objects[k])
                                for k in train])
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                model = make().fit(X, y)
            predicted = model.predict(features(objects[held_out])).mean() > 0.5
            if predicted != (info[held_out]["category"] == "plastic"):
                wrong.append(info[held_out]["short"])
        results[name] = (len(keys) - len(wrong), len(keys), wrong)
    return results


def main():
    objects, empty = load_objects()
    if REFERENCE not in objects:
        print(f"Need a '{REFERENCE}' recording as white reference.", file=sys.stderr)
        return 1
    info = describe(objects)

    print(f"{len(objects)} objects loaded. Empty recordings skipped: {empty or 'none'}\n")
    print(f"{'object':26s} {'category':18s} {'n':>3s} {'bright':>6s} {'dev':>5s} "
          f"{'rule says':>10s} {'repeat':>7s}")
    order = list(CATEGORIES)
    for d in sorted(info.values(), key=lambda d: (order.index(d["category"]), d["deviation"])):
        verdict = "plastic" if d["deviation"] > FLAT_THRESHOLD else "not"
        print(f"{d['short'][:26]:26s} {d['category']:18s} {d['n']:3d} "
              f"{d['brightness']:6.2f} {d['deviation']:5.2f} {verdict:>10s} "
              f"{100 * d['repeat_cv']:6.2f}%")

    print(f"\nFlatness rule (deviation > {FLAT_THRESHOLD} => plastic):")
    for category in CATEGORIES:
        members = [d for d in info.values() if d["category"] == category]
        flagged = sum(d["deviation"] > FLAT_THRESHOLD for d in members)
        print(f"  {category:24s} {flagged}/{len(members)} flagged as plastic")

    results = leave_one_object_out(objects, info)
    if results:
        print("\nLeave-one-object-out (plastic vs paper/wood/glass, "
              "trained on the 7 features):")
        for name, (correct, total, wrong) in results.items():
            print(f"  {name:20s} {correct}/{total} correct; wrong: {', '.join(wrong)}")
        n_plastic = sum(d["category"] == "plastic" for d in info.values())
        print(f"  (always answering 'plastic' would get {n_plastic}/{total})")

    FIG_DIR.mkdir(exist_ok=True)
    plot_shapes(info).savefig(FIG_DIR / "spectral_shapes.png", dpi=150)
    plot_flatness(info).savefig(FIG_DIR / "flatness_map.png", dpi=150)
    print(f"\nFigures saved in {FIG_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
