"""Live material detector (for fun, not part of the report).

Reads the AS7263 sketch over serial (LED ON/OFF mode) and prints, for every ON/OFF pair,
what both Experiment 3 classifiers think is under the sensor:
  - threshold: one channel above/below the midpoint between cardboard and PLA
  - profile:   spectral shape relative to white paper, nearest of cardboard / PLA / paper

Both are trained at startup from the 3A recordings in data/experiment 3/. Nothing is saved.

    python live_detector.py            # COM3
    python live_detector.py --port COM5
"""
import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import CHANNELS, DATA_DIR, corrected_pairs, read_recording  # noqa: E402
from serial_reader import parse_reading  # noqa: E402

EXP_DIR = DATA_DIR / "experiment 3"
FALLBACK_WHITE = DATA_DIR / "experiment 2"
NO_OBJECT_R = 100       # ON − OFF counts on R below this → nothing under the sensor
UNKNOWN_FACTOR = 3      # profile distance above 3× the largest training distance → unknown


def mean_counts(path):
    return corrected_pairs(read_recording(path))[CHANNELS].mean().to_numpy()


def find_white(path=None):
    if path:
        return Path(path)
    files = sorted(EXP_DIR.rglob("white_paper*.csv"), key=lambda p: p.stat().st_mtime)
    return files[-1] if files else sorted(FALLBACK_WHITE.glob("acq_3_50_*.csv"))[-1]


def shape(counts, white):
    log_r = np.log(np.clip(counts, 0.5, None) / white)
    return log_r - log_r.mean(axis=-1, keepdims=True)


class Detector:
    def __init__(self, white_path):
        self.white = mean_counts(white_path)
        spots = {m: np.array([mean_counts(p) for p in sorted(EXP_DIR.glob(f"{m}_pos*.csv"))])
                 for m in ("cardboard", "pla")}
        if any(len(s) == 0 for s in spots.values()):
            sys.exit(f"Need cardboard_pos*.csv and pla_pos*.csv in {EXP_DIR}")

        # Threshold on the channel with the largest separation d′
        c, p = spots["cardboard"], spots["pla"]
        d_prime = np.abs(c.mean(0) - p.mean(0)) / np.sqrt((c.var(0, ddof=1) + p.var(0, ddof=1)) / 2)
        self.ch = int(np.argmax(d_prime))
        self.threshold = (c[:, self.ch].mean() + p[:, self.ch].mean()) / 2
        self.cardboard_higher = c[:, self.ch].mean() > p[:, self.ch].mean()

        # Shape profiles: mean and SD of the shape per material
        self.profile = {}
        for m, s in spots.items():
            sh = shape(s, self.white)
            self.profile[m] = (sh.mean(0), sh.std(0, ddof=1))
        # Paper: the white reference itself, so its shape is flat (0 in every channel). There is
        # only one paper recording, so its spread is borrowed from cardboard (also matte cellulose).
        self.profile["paper"] = (np.zeros(len(CHANNELS)), self.profile["cardboard"][1])
        own = [self.distances(x)[m] for m, s in spots.items() for x in s]
        self.unknown_above = UNKNOWN_FACTOR * max(own)

        print(f"White reference: {white_path.name}")
        print(f"Threshold: {CHANNELS[self.ch]} {'>' if self.cardboard_higher else '<'} "
              f"{self.threshold:.1f} counts → cardboard")
        print(f"Profile: trained on {len(c)} cardboard + {len(p)} PLA spots, plus a flat paper "
              f"profile; unknown above distance {self.unknown_above:.0f}\n")

    def distances(self, counts):
        sh = shape(counts, self.white)
        return {m: float((((sh - mean) / sd) ** 2).sum()) for m, (mean, sd) in self.profile.items()}

    def classify(self, counts):
        if counts[0] < NO_OBJECT_R:
            return "nothing", "nothing", {}
        by_threshold = "cardboard" if (counts[self.ch] > self.threshold) == self.cardboard_higher else "pla"
        dist = self.distances(counts)
        nearest = min(dist, key=dist.get)
        by_profile = nearest if dist[nearest] <= self.unknown_above else "unknown"
        return by_threshold, by_profile, dist


def run(connection, detector):
    on = {}  # cycle → ON reading counts
    pending = bytearray()
    while True:
        pending.extend(connection.read_until(b"\n", size=4096))
        while b"\n" in pending:
            line, _, rest = pending.partition(b"\n")
            pending = bytearray(rest)
            reading = parse_reading(line.decode("utf-8", errors="replace"))
            if reading is None or "bulb" not in reading:
                continue
            counts = np.array([reading[f"AS7263_{c}"] for c in CHANNELS])
            if reading["bulb"] == "ON":
                on = {reading["cycle"]: counts}
                continue
            if reading["cycle"] not in on:
                continue  # OFF without its ON reading (start of the stream)
            signal = on.pop(reading["cycle"]) - counts
            by_threshold, by_profile, dist = detector.classify(signal)
            reflect = 100 * signal[0] / detector.white[0]
            detail = ("  dist " + "  ".join(f"{m} {d:6.1f}" for m, d in dist.items())
                      if dist else "")
            agree = "" if by_threshold == by_profile else "   ← disagree"
            print(f"#{reading['cycle']:<5} threshold: {by_threshold.upper():9s} "
                  f"profile: {by_profile.upper():9s} | R {reflect:5.1f} % of paper{detail}{agree}",
                  flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", default="COM3", help="Serial port (default: COM3)")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--white", help="White-paper recording to use as reference "
                                        "(default: newest white_paper*.csv in experiment 3)")
    args = parser.parse_args()

    try:
        import serial
    except ImportError:
        print("Install pySerial first: python -m pip install pyserial", file=sys.stderr)
        return 1

    detector = Detector(find_white(args.white))
    try:
        with serial.Serial(args.port, args.baud, timeout=1) as connection:
            print(f"Listening on {args.port}. Put something under the sensor; Ctrl+C to stop.\n")
            run(connection, detector)
    except KeyboardInterrupt:
        print("\nStopped.")
    except serial.SerialException as error:
        print(f"Serial connection failed: {error}\n"
              "Close the Arduino Serial Monitor and serial_reader.py first.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
