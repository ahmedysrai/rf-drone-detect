"""Two Bluetooth networks at once: how often the classifier calls them a drone link.

Each network has its own slot clock, so the captures hold packets on two 625 us grids. The
table gives the share of detected captures labelled link, with classify_emitter's check for
two networks and without it, for two networks at several offsets between their clocks, for
one network, and for links as wide as Bluetooth, which the check must leave alone. The last
rows put such a link and one Bluetooth network in the same capture at the same power. Every
capture is 10 ms from the middle of 30, which start at a random point in the traffic, and goes
through bank_detect first with the thresholds of rfdrone.scan. The last column judges the
timing over all 30 ms, as the scan command does.

    python experiments/two_networks.py --jobs 4
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import partial

import numpy as np
from detection_curves import BT, FS_HZ, LINK, MAX_BINS, QUIET_MAX

from rfdrone.classify import LINK as LINK_LABEL
from rfdrone.classify import classify_emitter
from rfdrone.detect import bank_detect
from rfdrone.links import bluetooth_br, fhss_control
from rfdrone.noise import complex_noise
from rfdrone.scan import BLOCK, THRESHOLDS_DB

DURATION_S = 30e-3  # three blocks of the scan command


def wide(kbaud, dwell_ms, packet_ms):
    return {**LINK, "sym_rate_hz": kbaud * 1e3, "dev_hz": kbaud * 200.0,
            "dwell_s": dwell_ms * 1e-3, "packet_s": packet_ms * 1e-3}


# (name, slot use, clock offsets in us of the networks, link or None)
ROWS = [("one network, every slot", 1.0, [0], None),
        ("one network, 60 % of slots", 0.6, [0], None)]
ROWS += [(f"two, {name}, {us} us apart", use, [0, us], None)
         for name, use in (("every slot", 1.0), ("60 %", 0.6))
         for us in (0, 100, 200, 312)]
WIDE = {"500 kbaud, 2 ms dwell": wide(500, 2, 0.5),
        "400 kbaud, 1.25 ms dwell": wide(400, 1.25, 0.5),
        "500 kbaud, 1.5625 ms dwell": wide(500, 1.5625, 0.5),
        "500 kbaud, 1 ms dwell": wide(500, 1, 0.3),
        "500 kbaud, 4 ms dwell": wide(500, 4, 1),
        "500 kbaud, 8 ms dwell": wide(500, 8, 1),
        "500 kbaud, 16 ms dwell": wide(500, 16, 1)}
ROWS += [(name, 0.0, [], kw) for name, kw in WIDE.items()]
ROWS += [("500 kbaud, 2 ms + Bluetooth", 1.0, [0], WIDE["500 kbaud, 2 ms dwell"]),
         ("250 kbaud, 2 ms + Bluetooth", 1.0, [0], LINK)]


def traffic(rng, use, offsets_us, link):
    """DURATION_S of noise-free signal, cut at a random point from a longer stretch."""
    n = round(DURATION_S * FS_HZ)
    x = np.zeros(n, dtype=complex)
    slot = rng.uniform(0, 625)
    for us in offsets_us:
        at = round((slot + us) % 625 * 1e-6 * FS_HZ)
        iq, _ = bluetooth_br(FS_HZ, DURATION_S + 1e-3, rng=rng, **{**BT, "slot_use": use})
        x += iq[at:at + n]
    if link:
        at = round(rng.uniform(0, link["dwell_s"]) * FS_HZ)
        iq, _ = fhss_control(FS_HZ, DURATION_S + link["dwell_s"], rng=rng, **link)
        x += iq[at:at + n]
    return x


def run_capture(job, seed):
    index, row, snr_db = job
    rng = np.random.default_rng([seed, index])
    x = traffic(rng, *ROWS[row][1:])
    x += complex_noise(len(x), 10 ** (-snr_db / 10), rng)
    block = x[BLOCK:2 * BLOCK]
    win = bank_detect(block, THRESHOLDS_DB, MAX_BINS, QUIET_MAX)
    if win is None:
        return None
    return [classify_emitter(block, *win, FS_HZ, **kw) == LINK_LABEL
            for kw in ({"grid_cut": 1.01}, {}, {"context": x})]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=100)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--snr-db", type=int, nargs="+", default=[-15, -10, 0, 10])
    ap.add_argument("--jobs", type=int, default=1, help="captures to run at the same time")
    args = ap.parse_args()

    cells = [(row, snr_db) for row in range(len(ROWS)) for snr_db in args.snr_db]
    # every capture seeds its own generator, so the table is the same for any --jobs
    jobs = [(i * args.trials + j, *cell) for i, cell in enumerate(cells)
            for j in range(args.trials)]
    print(f"{'on the air':<32}{'snr_db':>7}{'found':>7}{'link, no check':>16}{'link':>7}"
          f"{'over 30 ms':>12}")
    with ProcessPoolExecutor(args.jobs) as pool:
        results = pool.map(partial(run_capture, seed=args.seed), jobs, chunksize=10)
        for row, snr_db in cells:
            found = [r for r in (next(results) for _ in range(args.trials)) if r]
            before, after, longer = np.mean(found, axis=0) if found else [np.nan] * 3
            print(f"{ROWS[row][0]:<32}{snr_db:7d}{len(found):7d}{before:16.2f}{after:7.2f}"
                  f"{longer:12.2f}",
                  flush=True)


if __name__ == "__main__":
    main()
