"""Take 50 ultrasonic readings per tape-measure distance and print their average.

Works with UltrasonicCalibration.ino or BinPickingArduino_v2 (same commands). Close the
Arduino Serial Monitor first - only one program can use the port.

    python measure_ultrasonic.py            (finds the Arduino if it is the only serial port)
    python measure_ultrasonic.py --port COM5 --readings 50

At start you are asked once for the tape-measure offset (default 65 mm). It is added to every
tape reading: reference distance = tape + offset. Then type the tape reading in mm and press
Enter for each distance; an empty line quits. Every distance is saved as one row in
data/ultrasonic_calibration/<date>_ultrasonic.csv (semicolon-separated, decimal comma, for Excel).
"""
import argparse
import csv
from datetime import datetime
from pathlib import Path
import statistics
import time

import serial
from serial.tools import list_ports

DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "ultrasonic_calibration"
DEFAULT_OFFSET_MM = 65.0
PING_INTERVAL_S = 0.06  # let the previous echo die out before the next ping (HC-SR04: >= 60 ms)


def find_port():
    ports = list(list_ports.comports())
    if len(ports) == 1:
        return ports[0].device
    names = ", ".join(p.device for p in ports) or "none"
    raise SystemExit(f"Give the port with --port (serial ports found: {names})")


def send(ser, command, timeout=2.0):
    """Send one command and return its reply, skipping the READY line printed at startup."""
    ser.write((command + "\n").encode("ascii"))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        line = ser.readline().decode("ascii", "replace").strip()
        if line and not line.startswith("READY"):
            return line
    raise TimeoutError(f"No reply to {command} - is the sketch flashed and the baud rate 115200?")


def connect(port, baud):
    ser = serial.Serial(port, baud, timeout=0.1)
    time.sleep(3.0)  # opening the port can reset the board; give the sketch time to start
    ser.reset_input_buffer()
    if send(ser, "PING") != "PONG":
        ser.close()
        raise SystemExit("The Arduino did not answer PING - flash UltrasonicCalibration.ino first.")
    return ser


def read_distance(ser):
    """One reading in mm, or None if the sensor got no echo."""
    reply = send(ser, "READ_ULTRASONIC")
    if reply.startswith("ULTRASONIC,"):
        return float(reply.split(",", 1)[1])
    return None


def ask_number(prompt, default=None):
    """A number typed by the user (comma or dot); Enter gives `default` (None = quit)."""
    while True:
        entry = input(prompt).strip().replace(",", ".")
        if not entry:
            return default
        try:
            return float(entry)
        except ValueError:
            print("Not a number - try again.")


def comma(value, decimals=2):
    return "" if value is None else f"{value:.{decimals}f}".replace(".", ",")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", help="e.g. COM5 or /dev/ttyACM0 (default: the only serial port)")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--readings", type=int, default=50, help="sensor readings per distance")
    args = parser.parse_args()

    offset = ask_number(f"Tape measure offset in mm, added to every tape reading "
                        f"(Enter = {DEFAULT_OFFSET_MM:g}): ", DEFAULT_OFFSET_MM)
    print(f"Offset: {offset:+.1f} mm  ->  reference distance = tape {'+' if offset >= 0 else '-'} {abs(offset):g} mm")

    port = args.port or find_port()
    print(f"Connecting to {port} ...")
    ser = connect(port, args.baud)
    print("Connected.")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = DATA_DIR / f"{datetime.now():%Y-%m-%d_%H%M%S}_ultrasonic.csv"
    header = (["reference_mm", "average_mm", "sd_mm", "valid_readings", "difference_mm",
               "tape_mm", "offset_mm", "time"]
              + [f"reading_{i + 1}_mm" for i in range(args.readings)])
    saved = 0

    with ser:
        while True:
            tape = ask_number("\nTape measure reading in mm (Enter to quit): ")
            if tape is None:
                break
            reference = tape + offset
            print(f"  Reference distance: {tape:g} {offset:+g} = {reference:.1f} mm. "
                  f"Taking {args.readings} readings ...")

            readings = []
            for i in range(args.readings):
                readings.append(read_distance(ser))
                time.sleep(PING_INTERVAL_S)
                if (i + 1) % 10 == 0 or i + 1 == args.readings:
                    row = readings[-((i % 10) + 1):]
                    print(f"  {i + 2 - len(row):3d}-{i + 1:<3d} " + " ".join(
                        f"{d:7.2f}" if d is not None else "no echo" for d in row))

            valid = [d for d in readings if d is not None]
            if not valid:
                print("  No valid readings - check the target and wiring. Nothing saved.")
                continue
            average = statistics.mean(valid)
            sd = statistics.stdev(valid) if len(valid) > 1 else None
            print(f"  Average: {average:.2f} mm   (SD {comma(sd).replace(',', '.') or '-'} mm, "
                  f"{len(valid)}/{args.readings} valid)")
            print(f"  Sensor - reference: {average - reference:+.2f} mm")

            new_file = not csv_path.exists()
            with open(csv_path, "a", newline="") as f:
                writer = csv.writer(f, delimiter=";")
                if new_file:
                    writer.writerow(header)
                writer.writerow([comma(reference, 1), comma(average), comma(sd), len(valid),
                                 comma(average - reference), comma(tape, 1), comma(offset, 1),
                                 datetime.now().strftime("%H:%M:%S")]
                                + [comma(d) for d in readings])
            saved += 1

    if saved:
        print(f"\nSaved {saved} distance(s) to {csv_path}")


if __name__ == "__main__":
    main()
