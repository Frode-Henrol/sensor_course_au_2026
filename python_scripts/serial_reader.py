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
CSV_FIELDS = ["timestamp", "sensor"] + [
    f"{model}_{ch}" for model, channels in CHANNELS.items() for ch in channels
] + ["temperature_F", "temperature_C"]


def parse_reading(line):
    """Return a complete, finite reading, or None for diagnostics/broken data."""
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


def capture(connection, csv_file, raw_file):
    """Capture until interrupted/disconnected; retain fragments across timeouts."""
    writer = csv.DictWriter(csv_file, fieldnames=CSV_FIELDS)
    writer.writeheader()
    csv_file.flush()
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
                    writer.writerow({"timestamp": timestamp, **reading})
                    csv_file.flush()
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


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", default="COM3", help="Serial port (default: COM3)")
    parser.add_argument("--baud", type=int, default=115200, help="Default: 115200")
    parser.add_argument("--output", type=Path,
                        help="New CSV filename (bare names are saved in the data folder); "
                             "must not exist")
    parser.add_argument("--list-ports", action="store_true", help="List ports and exit")
    args = parser.parse_args()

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
    output = args.output or Path(datetime.now().strftime("spectral_%Y%m%d_%H%M%S_%f.csv"))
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
                print("Waiting for readings. Press Ctrl+C to stop.")
                capture(connection, csv_file, raw_file)
    except KeyboardInterrupt:
        print("\nStopped. Captured data has been saved.")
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