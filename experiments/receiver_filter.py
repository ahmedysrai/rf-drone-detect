"""What a receiver's filter does to the detector, with and without levelling the noise.

The other experiments have noise that is level over the whole 20 MHz. Here each recording,
10 blocks of 10 ms, goes through a low-pass filter with a Butterworth power response,
1 / (1 + (f / fc)^(2 n)), 3 dB down at --cutoff-mhz either side of the centre. The signals
are filtered with the noise, as in a receiver, so the SNR in each bin stays what it was
before the filter. Level noise 40 dB under the noise in front of the filter is added after it,
for the stages behind it. SNRs are power over noise power in the whole 20 MHz before the
filter. The link and Wi-Fi are those of detection_curves.py.

"as is" hands each block to scan.scan_block unchanged, and "levelled" does what
python -m rfdrone.scan does: scan.noise_shape over the recording, then scan.flatten. For rows
with a link the figure is the share of blocks labelled link, otherwise the share with any
detection, so a false alarm rate.

    python experiments/receiver_filter.py --jobs 4
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import partial

import numpy as np
from detection_curves import LINK, WIFI

from rfdrone import classify, scan
from rfdrone.links import fhss_control, ofdm_bursts
from rfdrone.noise import complex_noise

N_BLOCKS = 10
AFTER_DB = -40.0
# link and Wi-Fi level in dB, None for absent
CASES = [(None, None), (-20, None), (0, None), (None, 0), (-15, 0)]


def recording(link_db, wifi_db, order, cutoff_hz, rng):
    """N_BLOCKS blocks end to end with scan.MARGIN samples more on each side."""
    n = N_BLOCKS * scan.BLOCK + 4 * scan.MARGIN
    iq = complex_noise(n, 1.0, rng)
    if link_db is not None:
        iq += 10 ** (link_db / 20) * fhss_control(scan.FS_HZ, n / scan.FS_HZ, rng=rng, **LINK)[0]
    if wifi_db is not None:
        iq += 10 ** (wifi_db / 20) * ofdm_bursts(scan.FS_HZ, n / scan.FS_HZ, rng=rng, **WIFI)[0]
    if order:
        f = np.fft.fftfreq(n, 1 / scan.FS_HZ)
        iq = np.fft.ifft(np.fft.fft(iq) / np.sqrt(1 + (f / cutoff_hz) ** (2 * order)))
    iq += complex_noise(n, 10 ** (AFTER_DB / 10), rng)
    # the FFT joins the two ends of the recording, so the outermost samples go
    return iq[scan.MARGIN:-scan.MARGIN]


def run_recording(job, seed, cutoff_hz):
    index, order, link_db, wifi_db = job
    rng = np.random.default_rng([seed, index])
    iq = recording(link_db, wifi_db, order, cutoff_hz, rng)
    blocks = [iq[i * scan.BLOCK:(i + 1) * scan.BLOCK + 2 * scan.MARGIN] for i in range(N_BLOCKS)]
    shape = scan.noise_shape(blocks)
    hits = np.zeros(2)
    for block in blocks:
        for k, x in enumerate((block[scan.MARGIN:-scan.MARGIN], scan.flatten(block, shape))):
            found = scan.scan_block(x)
            hits[k] += found is not None and (link_db is None or found[2] == classify.LINK)
    return hits / N_BLOCKS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--recordings", type=int, default=20, help="per row, 10 blocks each")
    ap.add_argument("--orders", type=int, nargs="+", default=[0, 3, 8, 20],
                    help="filter orders, 0 for no filter")
    ap.add_argument("--cutoff-mhz", type=float, default=7.5)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=1, help="recordings to run at the same time")
    args = ap.parse_args()

    rows = [(order, *case) for order in args.orders for case in CASES]
    # every recording seeds its own generator, so the table is the same for any --jobs
    jobs = [(i * args.recordings + j, *row) for i, row in enumerate(rows)
            for j in range(args.recordings)]
    print(f"{'order':>5}{'link_db':>9}{'wifi_db':>9}{'as is':>8}{'levelled':>10}")
    with ProcessPoolExecutor(args.jobs) as pool:
        results = pool.map(partial(run_recording, seed=args.seed,
                                   cutoff_hz=args.cutoff_mhz * 1e6), jobs)
        for order, link_db, wifi_db in rows:
            as_is, levelled = np.mean([next(results) for _ in range(args.recordings)], axis=0)
            print(f"{order or 'none':>5}{'-' if link_db is None else link_db:>9}"
                  f"{'-' if wifi_db is None else wifi_db:>9}{as_is:>8.3f}{levelled:>10.3f}",
                  flush=True)


if __name__ == "__main__":
    main()
