import argparse
import csv
from datetime import datetime
import math
from pathlib import Path
import re
import sys
import time


DATA_DIR = Path(__file__).resolve().parent.parent / "data"

CHANNELS = {
    "AS7262": ("V", "B", "G", "Y", "O", "R"),
    "AS7263": ("R", "S", "T", "U", "V", "W"),
}

NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"


PATTERNS = {
    model: re.compile(
        r"Reading:\s*"
        + r"\s*".join(rf"{ch}\[(?P<{ch}>{NUMBER})\]" for ch in channels)
        + rf"\s*tempF\[(?P<tempF>{NUMBER})\]"
    )
    for model, channels in CHANNELS.items()
}
# Newer sketch (AS7263 only): cycle,ON|OFF,millis,R,S,T,U,V,W,tempC[,acq_ms]
# acq_ms (duration of the measurement call) is optional, so older recordings still parse.
BULB_PATTERN = re.compile(
    r"(?P<cycle>\d+),(?P<bulb>ON|OFF),(?P<millis>\d+),"
    + ",".join(rf"(?P<{ch}>{NUMBER})" for ch in CHANNELS["AS7263"])
    + rf",(?P<tempC>{NUMBER})(?:,(?P<acq>\d+))?"
)

CSV_FIELDS = ["timestamp", "material", "sensor", "cycle", "bulb", "arduino_ms", "acq_ms"] + [
    f"{model}_{ch}" for model, channels in CHANNELS.items() for ch in channels
] + ["temperature_F", "temperature_C"]


def parse_reading(line):
    """Return a complete, finite reading, or None for diagnostics/broken data."""
    match = BULB_PATTERN.fullmatch(line.strip())
    if match:
        values = {ch: float(match[ch]) for ch in CHANNELS["AS7263"] + ("tempC",)}
        if not all(math.isfinite(value) for value in values.values()):
            return None
        result = {"sensor": "AS7263", "cycle": int(match["cycle"]),
                  "bulb": match["bulb"], "arduino_ms": int(match["millis"])}
        if match["acq"] is not None:
            result["acq_ms"] = int(match["acq"])
        result.update({f"AS7263_{ch}": values[ch] for ch in CHANNELS["AS7263"]})
        result["temperature_C"] = values["tempC"]
        result["temperature_F"] = round(values["tempC"] * 9 / 5 + 32, 1)
        return result

    for model, pattern in PATTERNS.items():
        match = pattern.fullmatch(line.strip())
        if not match:
            continue
        values = {key: float(value) for key, value in match.groupdict().items()}
        if not all(math.isfinite(value) for value in values.values()):
            return None
        result = {"sensor": model}
        result.update({f"{model}_{ch}": values[ch] for ch in CHANNELS[model]})
        result["temperature_F"] = values["tempF"]
        result["temperature_C"] = round((values["tempF"] - 32) * 5 / 9, 2)
        return result
    return None


def capture(connection, csv_file, raw_file, material="", target=None):
    """Capture until `target` measurements are saved (None = until Ctrl+C/disconnect).

    One measurement is one bulb-ON reading plus its bulb-OFF (dark) reading, or one
    reading for sketches without bulb switching. Fragments are kept across timeouts.
    """
    writer = csv.DictWriter(csv_file, fieldnames=CSV_FIELDS)
    writer.writeheader()
    csv_file.flush()
    measurements = 0
    awaiting_dark = False  # target reached, waiting for the last ON reading's OFF reading
    pending = bytearray()
    last_received = time.monotonic()
    warned = False
    try:
        while True:
            chunk = connection.read_until(b"\n", size=4096)
            if not chunk:
                if not warned and time.monotonic() - last_received >= 15:
                    print("No serial bytes for 15 seconds; still waiting. "
                          "Check the board, port and sketch.", file=sys.stderr)
                    warned = True
                continue

            last_received = time.monotonic()
            warned = False
            pending.extend(chunk)
            while b"\n" in pending:
                line_bytes, _, remaining = pending.partition(b"\n")
                pending = bytearray(remaining)
                line = line_bytes.decode("utf-8", errors="replace").rstrip("\r")
                timestamp = datetime.now().astimezone().isoformat(timespec="milliseconds")
                raw_file.write(f"{timestamp}\t{line}\n")
                raw_file.flush()
                if not line.strip():
                    continue
                print(f"{timestamp} | {line.strip()}", flush=True)
                reading = parse_reading(line)
                if reading is not None:
                    bulb = reading.get("bulb")
                    if awaiting_dark and bulb != "OFF":
                        return measurements  # next cycle started; its reading is not needed
                    writer.writerow({"timestamp": timestamp, "material": material,
                                     **reading})
                    csv_file.flush()
                    if awaiting_dark:
                        return measurements
                    if bulb != "OFF":
                        measurements += 1
                        if target is not None:
                            print(f"Measurement {measurements}/{target}", flush=True)
                    if target is not None and measurements >= target:
                        if bulb != "ON":
                            return measurements
                        awaiting_dark = True
                elif "Reading:" in line:
                    print("Incomplete/invalid measurement: kept in raw log, "
                          "excluded from CSV.", file=sys.stderr)

            if len(pending) > 16384:
                raw_file.write("[UNTERMINATED DATA] "
                               + pending.decode("utf-8", errors="replace") + "\n")
                raw_file.flush()
                pending.clear()
                print("Missing newline or oversized record; check Serial.println().",
                      file=sys.stderr)
    finally:
        if pending:
            raw_file.write("[PARTIAL AT STOP] "
                           + pending.decode("utf-8", errors="replace") + "\n")
            raw_file.flush()


def rebuild_csv(raw_path):
    """Re-parse a raw log (timestamp<TAB>line) into a CSV next to it."""
    stem = raw_path.stem[:-4] if raw_path.stem.endswith("_raw") else raw_path.stem
    output = raw_path.with_name(stem + ".csv")
    count = 0
    try:
        with raw_path.open(encoding="utf-8") as raw_file, \
                output.open("w", newline="", encoding="utf-8") as csv_file:
            writer = csv.DictWriter(csv_file, fieldnames=CSV_FIELDS)
            writer.writeheader()
            for entry in raw_file:
                timestamp, sep, line = entry.rstrip("\n").partition("\t")
                reading = parse_reading(line) if sep else None
                if reading is not None:
                    writer.writerow({"timestamp": timestamp, **reading})
                    count += 1
    except OSError as error:
        print(f"File error: {error}", file=sys.stderr)
        return 1
    print(f"Wrote {count} readings to {output}")
    return 0


def ask_material():
    while True:
        text = input("Material being measured (e.g. pet_bottle): ").strip().lower()
        name = re.sub(r"[^a-z0-9]+", "_", text).strip("_")
        if name:
            return name
        print("Please type a material name.")


def ask_count():
    while True:
        text = input("Number of measurements (Enter = until Ctrl+C): ").strip()
        if not text:
            return None
        if text.isdigit() and int(text) > 0:
            return int(text)
        print("Please type a whole number above 0, or just press Enter.")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", default="COM3", help="Serial port (default: COM3)")
    parser.add_argument("--baud", type=int, default=115200, help="Default: 115200")
    parser.add_argument("--output", type=Path,
                        help="New CSV filename (bare names are saved in the data folder); "
                             "must not exist")
    parser.add_argument("--material", help="Material name (asked for if not given)")
    parser.add_argument("--count", type=int,
                        help="Number of measurements, then stop (asked for if not given)")
    parser.add_argument("--list-ports", action="store_true", help="List ports and exit")
    parser.add_argument("--from-raw", type=Path, metavar="RAW_LOG",
                        help="Rebuild the CSV from an existing raw log instead of reading "
                             "serial (overwrites the matching CSV)")
    args = parser.parse_args()

    if args.from_raw:
        return rebuild_csv(args.from_raw)

    try:
        import serial
        from serial.tools import list_ports
    except ImportError:
        print("Install pySerial first: python -m pip install pyserial", file=sys.stderr)
        return 1

    if args.list_ports:
        ports = list(list_ports.comports())
        for port in ports:
            print(f"{port.device}: {port.description}")
        if not ports:
            print("No serial ports found.")
        return 0

    if args.baud <= 0:
        parser.error("--baud must be positive")
    if args.count is not None and args.count <= 0:
        parser.error("--count must be positive")

    try:
        if args.material:
            material = re.sub(r"[^a-z0-9]+", "_", args.material.lower()).strip("_")
            if not material:
                parser.error("--material must contain letters or digits")
        else:
            material = ask_material()
        target = args.count if args.count is not None else ask_count()
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.")
        return 0

    output = args.output or Path(
        datetime.now().strftime(f"{material}_%Y%m%d_%H%M%S.csv"))
    if output.parent == Path("."):
        output = DATA_DIR / output
    output.parent.mkdir(parents=True, exist_ok=True)
    raw_output = output.with_name(output.stem + "_raw.txt")
    if output.resolve() == raw_output.resolve():
        parser.error("CSV and raw log paths must differ")
    if output.exists() or raw_output.exists():
        parser.error("Output already exists. Choose a new --output filename.")

    try:
        with serial.Serial(args.port, args.baud, timeout=1) as connection:
            with output.open("x", newline="", encoding="utf-8") as csv_file, \
                    raw_output.open("x", encoding="utf-8") as raw_file:
                print(f"Connected: {args.port} at {args.baud} baud")
                print(f"CSV: {output.resolve()}\nRaw log: {raw_output.resolve()}")
                print(f"Material: {material}. "
                      + (f"Taking {target} measurements." if target
                         else "Measuring until Ctrl+C."))
                print("Waiting for readings. Press Ctrl+C to "
                      + ("cancel (nothing is saved)." if target else "stop."))
                done = capture(connection, csv_file, raw_file, material, target)
                print(f"Done: {done} measurements saved.")
    except KeyboardInterrupt:
        if target is None:
            print("\nStopped. Captured data has been saved.")
            return 0
        # An incomplete series is discarded so every saved file has the full count.
        output.unlink(missing_ok=True)
        raw_output.unlink(missing_ok=True)
        print(f"\nCancelled before {target} measurements: files deleted, nothing saved.")
        return 0
    except serial.SerialException as error:
        print(f"Serial connection failed: {error}\n"
              "Close Arduino Serial Monitor/Plotter and other serial programs. "
              "Check the port with --list-ports. If USB disconnected, reconnect "
              "and run again. Any captured data remains saved.", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"File or device error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())