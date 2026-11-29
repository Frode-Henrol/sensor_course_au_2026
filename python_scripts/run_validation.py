"""Experiment 3C helper: record the validation tests in random order with one serial connection.

For each test it tells you which material to place, waits for Enter, lets any reading that
started while you were placing the sample pass, then records one ON/OFF pair to
data/experiment 3/validation/<material>_vNN_<date>_<time>.csv (same format as serial_reader.py).

Starts with a white-paper reference if the folder has none. Rerun to continue an interrupted
session: tests that already exist are skipped.

    python run_validation.py                 # 50 cardboard + 50 PLA on COM3
    python run_validation.py --per-material 20 --port COM5

At the prompt: Enter = record, r = redo the previous test, q = quit.
"""
import argparse
import contextlib
import io
import random
import re
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from serial_reader import capture, parse_reading  # noqa: E402

OUT_DIR = Path(__file__).resolve().parent.parent / "data" / "experiment 3" / "validation"
MATERIALS = ("cardboard", "pla")
SETTLE_S = 1.0          # readings arriving later than this after Enter started after Enter
NO_OBJECT_R = 100       # ON − OFF on R below this: probably nothing under the sensor
OFF_WARN = 10           # OFF counts above this: stray light (normally 0–2 with the skirt on)


def wait_for_sensor(connection, timeout_s=20):
    """Block until the sketch sends a valid reading (the board may reset when the port opens)."""
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        line = connection.readline().decode("utf-8", errors="replace")
        if parse_reading(line):
            return True
    return False


def record(connection, name, pairs=1):
    """Record `pairs` ON/OFF pairs to a new CSV + raw log; return (csv path, raw path, spectrum)."""
    connection.reset_input_buffer()
    time.sleep(SETTLE_S)
    connection.reset_input_buffer()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    csv_path = OUT_DIR / f"{name}_{stamp}.csv"
    raw_path = OUT_DIR / f"{name}_{stamp}_raw.txt"
    with csv_path.open("x", newline="", encoding="utf-8") as csv_file, \
            raw_path.open("x", encoding="utf-8") as raw_file, \
            contextlib.redirect_stdout(io.StringIO()):
        capture(connection, csv_file, raw_file, name, pairs)
    return csv_path, raw_path, spectrum(csv_path)


CHANNELS = ("R", "S", "T", "U", "V", "W")


def spectrum(csv_path):
    """First complete ON/OFF pair: {"signal": ON − OFF per channel, "off_max": largest OFF value,
    "temp": °C}, or None if the recording has no complete pair."""
    import csv
    with csv_path.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    on = {r["cycle"]: r for r in rows if r["bulb"] == "ON"}
    for off in rows:
        if off["bulb"] == "OFF" and off["cycle"] in on:
            row_on = on[off["cycle"]]
            return {
                "signal": {c: float(row_on[f"AS7263_{c}"]) - float(off[f"AS7263_{c}"]) for c in CHANNELS},
                "off_max": max(float(off[f"AS7263_{c}"]) for c in CHANNELS),
                "temp": row_on["temperature_C"],
            }
    return None


def describe(spec):
    s = spec["signal"]
    return ("  ".join(f"{c} {s[c]:6.0f}" for c in CHANNELS)
            + f"  | OFF max {spec['off_max']:.1f}  | {spec['temp']} °C")


def recorded():
    """Names of the tests already in the folder, e.g. {"cardboard_v23", "white_paper"}."""
    return {re.sub(r"_\d{8}_\d{6}$", "", p.stem) for p in OUT_DIR.glob("*.csv")}


def plan(per_material):
    done = recorded()
    tests = [f"{m}_v{n:02d}" for m in MATERIALS for n in range(1, per_material + 1)]
    tests = [t for t in tests if t not in done]
    random.shuffle(tests)
    return tests


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", default="COM3")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--per-material", type=int, default=50)
    args = parser.parse_args()

    try:
        import serial
    except ImportError:
        print("Install pySerial first: python -m pip install pyserial", file=sys.stderr)
        return 1

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    tests = plan(args.per_material)
    need_white = "white_paper" not in recorded()
    if not tests and not need_white:
        print(f"All {args.per_material} + {args.per_material} tests already exist in {OUT_DIR}")
        return 0

    try:
        with serial.Serial(args.port, args.baud, timeout=1) as connection:
            print(f"Connected to {args.port}. Waiting for the sensor...")
            if not wait_for_sensor(connection):
                print("No readings from the sketch. Is the LED ON/OFF sketch running?", file=sys.stderr)
                return 1

            if need_white:
                input("\nWhite reference: place WHITE PAPER under the sensor, then press Enter ")
                path, _, spec = record(connection, "white_paper", pairs=5)
                print(f"  saved {path.name}\n  {describe(spec) if spec else 'no complete pair!'}")

            print(f"\n{len(tests)} tests in random order. Enter = record, r = redo previous, q = quit.")
            previous = None
            i = 0
            while True:
                if i == len(tests):
                    answer = input("\nAll tests recorded. Enter = finish, r = redo the last test ")
                    if answer.strip().lower() != "r":
                        break
                    answer = "r"
                else:
                    name = tests[i]
                    material = "CARDBOARD" if name.startswith("cardboard") else "PLA"
                    answer = input(f"\nTest {i + 1}/{len(tests)}: place {material} "
                                   f"(new piece or spot) → Enter ").strip().lower()
                if answer == "q":
                    print("Stopped. Rerun the script to continue where you left off.")
                    return 0
                if answer == "r":
                    if previous is None:
                        print("  Nothing to redo yet.")
                        continue
                    for path in previous[1]:
                        path.unlink(missing_ok=True)
                    i -= 1
                    print(f"  Deleted {previous[0]}; redo it now.")
                    previous = None
                    continue
                csv_path, raw_path, spec = record(connection, name)
                previous = (name, (csv_path, raw_path))
                if spec is None:
                    print(f"  {name}: no complete ON/OFF pair. Type r to redo it.")
                else:
                    print(f"  saved {name}\n  {describe(spec)}")
                    if spec["signal"]["R"] < NO_OBJECT_R:
                        print("  ⚠ Very dark: nothing under the sensor? Type r to redo.")
                    if spec["off_max"] > OFF_WARN:
                        print("  ⚠ OFF reading high: room light getting in? Check the skirt; r to redo.")
                i += 1
            print(f"\nDone. Run experiment_3.ipynb to get the confusion matrices.")
    except KeyboardInterrupt:
        print("\nStopped. The test being recorded may be incomplete; rerun to continue.")
    except serial.SerialException as error:
        print(f"Serial connection failed: {error}\n"
              "Close the Arduino Serial Monitor and other serial programs first.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
