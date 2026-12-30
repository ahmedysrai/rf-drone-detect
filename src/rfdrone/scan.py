"""Look for a drone control link in a recorded capture, 10 ms at a time.

    python -m rfdrone.scan capture.cf32 --fc-mhz 2441

The file holds interleaved I and Q samples and nothing else, at 20 MS/s: cf32 (float32, what
GNU Radio writes), cs16 (int16) or cs8 (int8, what hackrf_transfer writes). The format comes
from the file's extension unless --format is given. One line is printed for every block
with a hopping emitter in it: when, where, and whether it looks like a drone link or
Bluetooth. Blocks where nothing passed the checks print nothing.
"""
import argparse
from pathlib import Path

import numpy as np

from rfdrone.classify import classify_emitter
from rfdrone.detect import MAX_BINS, QUIET_MAX, bank_detect, tile_position

# The detector's tiles are in cells of 12.8 us by 78.1 kHz, and the thresholds below hold for
# captures of this rate and length only.
FS_HZ = 20e6
BLOCK = 200_000
FORMATS = {"cf32": np.float32, "cs16": np.int16, "cs8": np.int8}
# bank_thresholds of 2000 noise-only blocks at 1 % false alarms, one per tile of TILE_BANK:
# the ones experiments/detection_curves.py works out at seed 0. The statistics are ratios, so
# the receiver's gain does not matter.
THRESHOLDS_DB = np.array([
    7.559, 6.943, 6.055,  # 10 frames by 1, 2 and 4 bins
    6.165, 5.549, 4.741,  # 20
    4.977, 4.409, 3.879,  # 39
    4.038, 3.678, 3.208,  # 78
    3.334, 3.077, 2.711,  # 156
])


def read_blocks(path, fmt):
    """Complex blocks of BLOCK samples from the file, one at a time. A short tail is dropped."""
    raw = np.memmap(path, dtype=FORMATS[fmt], mode="r")
    for i in range(0, raw.size - 2 * BLOCK + 1, 2 * BLOCK):
        yield raw[i:i + 2 * BLOCK].astype(np.float32).view(np.complex64)


def scan_block(iq):
    """(start_s, freq_hz, label) of the strongest hopping emitter in one block, or None.

    The mean is taken off first. A direct conversion receiver leaves a spike at its centre
    frequency, which is a carrier to the detector. The quiet check turns a carrier down,
    but as the strongest tile it would take a link elsewhere in the block with it. A block
    where a whole 256-sample frame is zero gives None: samples were dropped there, and the
    gap would pull the noise floor down.
    """
    if (iq[:len(iq) // 256 * 256].reshape(-1, 256) == 0).all(axis=1).any():
        return None
    iq = iq - iq.mean()
    tile = bank_detect(iq, THRESHOLDS_DB, MAX_BINS, QUIET_MAX)
    if tile is None:
        return None
    start_s, freq_hz = tile_position(iq, *tile, FS_HZ, mask_wideband=True)
    return start_s, freq_hz, classify_emitter(iq, *tile, FS_HZ)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Look for a drone control link in a 20 MS/s "
                                             "capture file.")
    ap.add_argument("file", type=Path)
    ap.add_argument("--format", choices=FORMATS, help="default: the file's extension")
    ap.add_argument("--fc-mhz", type=float, default=0.0,
                    help="frequency the receiver was tuned to; without it the frequencies "
                         "printed are offsets from the centre")
    args = ap.parse_args(argv)
    fmt = args.format or args.file.suffix.lstrip(".")
    if fmt not in FORMATS:
        ap.error(f"cannot tell the format from {args.file.name}, pass --format")

    if not args.file.is_file():
        ap.error(f"no such file: {args.file}")
    if args.file.stat().st_size < 2 * BLOCK * np.dtype(FORMATS[fmt]).itemsize:
        ap.error(f"{args.file.name} is shorter than one block of 10 ms")

    n, labels = 0, []
    for i, iq in enumerate(read_blocks(args.file, fmt)):
        n += 1
        found = scan_block(iq)
        if found:
            start_s, freq_hz, label = found
            labels.append(label)
            print(f"{i * BLOCK / FS_HZ + start_s:9.4f} s  {args.fc_mhz + freq_hz / 1e6:9.2f} MHz"
                  f"  {label}", flush=True)
    counts = ", ".join(f"{labels.count(k)} {k}" for k in sorted(set(labels))) or "nothing found"
    print(f"{n} blocks of 10 ms: {counts} (noise alone sets off about 1 in 100)")


if __name__ == "__main__":
    main()
