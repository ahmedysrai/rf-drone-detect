"""Look for a drone control link in a recorded capture, 10 ms at a time.

    python -m rfdrone.scan capture.cf32 --fc-mhz 2441

The file holds interleaved I and Q samples and nothing else, at 20 MS/s: cf32 (float32, what
GNU Radio writes), cs16 (int16) or cs8 (int8, what hackrf_transfer writes). The format comes
from the file's extension unless --format is given. One line is printed for every block
with a hopping emitter in it: when, where, and whether it looks like a drone link or
Bluetooth. Blocks where nothing passed the checks print nothing.

The file is read twice. The first pass measures the noise level across the band, and the
second divides it out, because the detector expects level noise and a receiver's filter rolls
off inside the 20 MHz. Whether an emitter keeps Bluetooth's timing is judged over its block and
the ones before and after it, since 10 ms can hold as few as two packets.
"""
import argparse
from itertools import chain
from pathlib import Path

import numpy as np

from rfdrone.classify import classify_emitter
from rfdrone.detect import MAX_BINS, QUIET_MAX, bank_detect, tile_position
from rfdrone.spectro import spectrogram

# The detector's tiles are in cells of 12.8 us by 78.1 kHz, and the thresholds below hold for
# captures of this rate and length only.
FS_HZ = 20e6
BLOCK = 200_000
MARGIN = 1024  # samples either side of a block that flatten uses up
SHAPE_BLOCKS = 100  # at most this many blocks, spread over the file, set the noise shape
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


def read_blocks(path, fmt, step=1):
    """Every step-th block of the file, complex, with MARGIN samples more on each side.

    The margins are the neighbouring samples, mirrored where the file starts or ends. A tail
    shorter than BLOCK is dropped.
    """
    raw = np.memmap(path, dtype=FORMATS[fmt], mode="r")
    n = raw.size // 2
    for i in range(0, n - BLOCK + 1, BLOCK * step):
        lo, hi = max(i - MARGIN, 0), min(i + BLOCK + MARGIN, n)
        iq = raw[2 * lo:2 * hi].astype(np.float32).view(np.complex64)
        yield np.pad(iq, (lo - i + MARGIN, i + BLOCK + MARGIN - hi), mode="reflect")


def has_dropout(iq):
    """True if a whole 256-sample frame is zero, as where the receiver dropped samples."""
    return bool((iq[:len(iq) // 256 * 256].reshape(-1, 256) == 0).all(axis=1).any())


def noise_shape(blocks, nfft=256, n_frames=32, n_bins=9):
    """Noise power in each spectrogram bin over the blocks: the receiver's passband.

    Each bin is averaged over n_frames frames at a time, and the lower quartile of those
    means is taken over all blocks, so Wi-Fi that is on for less than about three quarters
    of the time does not shape it. The median over n_bins bins then takes out a carrier or a
    spur. It keeps a filter's slope, where the bins are in order already. None if every
    block has a dropout.
    """
    means = []
    for iq in blocks:
        if has_dropout(iq):
            continue
        P = spectrogram(iq - iq.mean(), nfft)
        n = len(P) // n_frames
        means.append(P[:n * n_frames].reshape(n, n_frames, nfft).mean(axis=1))
    if not means:
        return None
    quiet = np.pad(np.quantile(np.concatenate(means), 0.25, axis=0), n_bins // 2, mode="edge")
    return np.median(np.lib.stride_tricks.sliding_window_view(quiet, n_bins), axis=1)


def flatten(iq, shape):
    """iq filtered so that noise of the given power per bin (noise_shape) comes out level.

    The filter is 2 * MARGIN taps long, and the MARGIN samples at each end of iq that it
    needs from outside the block are cut off. Without them the jump between the block's two
    ends would be a click, raised by as much as the filter raises the receiver's stopband.
    """
    f = np.fft.fftfreq(2 * MARGIN)
    bins = (np.arange(len(shape)) - len(shape) // 2) / len(shape)
    gain = np.exp(-0.5 * np.interp(f, bins, np.log(shape), period=1.0))
    taps = np.zeros(len(iq), dtype=complex)
    taps[:2 * MARGIN] = np.fft.fftshift(np.fft.ifft(gain))
    # the taps are centred on MARGIN, so output sample n + MARGIN belongs to input sample n
    out = np.fft.ifft(np.fft.fft(iq) * np.fft.fft(taps))
    return out[2 * MARGIN:]


def scan_block(iq, context=None):
    """(start_s, freq_hz, label) of the strongest hopping emitter in one block, or None.

    The mean is taken off first. A direct conversion receiver leaves a spike at its centre
    frequency, which is a carrier to the detector. The quiet check turns a carrier down,
    but as the strongest tile it would take a link elsewhere in the block with it. A block
    where a whole 256-sample frame is zero gives None: samples were dropped there, and the
    gap would pull the noise floor down. The Wi-Fi mask and the thresholds take the noise to be
    level across the band, so a block from a receiver goes through flatten first. context is a
    longer stretch with the block in it, for classify_emitter.
    """
    if has_dropout(iq):
        return None
    iq = iq - iq.mean()
    tile = bank_detect(iq, THRESHOLDS_DB, MAX_BINS, QUIET_MAX)
    if tile is None:
        return None
    start_s, freq_hz = tile_position(iq, *tile, FS_HZ, mask_wideband=True)
    if context is not None:
        context = context - context.mean()
    return start_s, freq_hz, classify_emitter(iq, *tile, FS_HZ, context=context)


def scan_blocks(blocks, shape):
    """(searched, scan_block's answer) for each of read_blocks' blocks, in order.

    Each block is filtered level with shape (noise_shape) and gets its two neighbours as
    context, or the one it has at the ends of the file and beside a block with samples
    missing. Such a block is not searched itself.
    """
    flat = (None if has_dropout(iq) else flatten(iq, shape) for iq in blocks)
    before, block = None, next(flat, None)
    for after in chain(flat, [None]):
        near = [x for x in (before, block, after) if x is not None]
        yield block is not None, None if block is None else scan_block(block, np.concatenate(near))
        before, block = block, after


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

    n_blocks = args.file.stat().st_size // (2 * BLOCK * np.dtype(FORMATS[fmt]).itemsize)
    shape = noise_shape(read_blocks(args.file, fmt, step=-(-n_blocks // SHAPE_BLOCKS)))

    n, skipped, labels = 0, 0, []
    for i, (searched, found) in enumerate(scan_blocks(read_blocks(args.file, fmt), shape)):
        n += 1
        skipped += not searched
        if found:
            start_s, freq_hz, label = found
            labels.append(label)
            print(f"{i * BLOCK / FS_HZ + start_s:9.4f} s  {args.fc_mhz + freq_hz / 1e6:9.2f} MHz"
                  f"  {label}", flush=True)
    counts = ", ".join(f"{labels.count(k)} {k}" for k in sorted(set(labels))) or "nothing found"
    print(f"{n} blocks of 10 ms: {counts} (noise alone sets off about 1 in 100)")
    if skipped:
        print(f"{skipped} of them not searched: samples missing (a run of zeros)")


if __name__ == "__main__":
    main()
