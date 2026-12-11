"""Spread of the classification features over drone links and Bluetooth, at several SNRs.

Every capture goes through bank_detect first (thresholds from noise-only captures, 1 %
false alarms) and the features are read on the tile it picked, as a classifier would.
Missed captures are counted and left out. The features are core_fraction (share of the
emitter's power within one bin of its peak), burst_frames (packet length in 12.8 us
frames) and slot_lock (how closely burst starts in the capture sit on Bluetooth's 625 us
slot grid, 1 when they all do), with the number of starts it used. The drone link is run with the parameters of detection_curves.py and with
others, since those are assumptions and a feature that only works for them is no use:
shorter and longer packets, a longer dwell, a dwell of a whole number of slots (2.5 ms,
4 slots), and faster and slower symbol rates. Bluetooth
is basic rate with the capture tuned to 2441 MHz, as in detection_curves.py.

    python experiments/link_features.py
"""
import argparse

import numpy as np
from detection_curves import BT, DURATION_S, FS_HZ, LINK, MAX_BINS, QUIET_MAX

from rfdrone.detect import bank_detect, bank_thresholds, burst_frames, tile_bank_statistic
from rfdrone.features import core_fraction, slot_lock
from rfdrone.links import BT_BR, bluetooth_br, fhss_control
from rfdrone.noise import complex_noise

# Modulation index stays at 0.4 (deviation 0.2 x symbol rate) in every variant.
LINKS = {
    "link": LINK,
    "packet 0.25 ms": {**LINK, "packet_s": 0.25e-3},
    "packet 1 ms": {**LINK, "packet_s": 1e-3},
    "dwell 4 ms": {**LINK, "dwell_s": 4e-3, "packet_s": 2e-3},
    "dwell 2.5 ms": {**LINK, "dwell_s": 2.5e-3},
    "500 kbaud": {**LINK, "sym_rate_hz": 500e3, "dev_hz": 100e3},
    "100 kbaud": {**LINK, "sym_rate_hz": 100e3, "dev_hz": 20e3},
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--noise-trials", type=int, default=1000)
    ap.add_argument("--trials", type=int, default=100)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--snr-db", type=int, nargs="+", default=[-15, -10, 0, 20])
    args = ap.parse_args()

    rng = np.random.default_rng(args.seed)
    n = round(DURATION_S * FS_HZ)
    h0 = [tile_bank_statistic(complex_noise(n, 1.0, rng), mask_wideband=True)
          for _ in range(args.noise_trials)]
    thr = bank_thresholds(h0, 0.01)

    def make(name):
        if name == "Bluetooth":
            return bluetooth_br(FS_HZ, DURATION_S, rng=rng, **BT)[0]
        return fhss_control(FS_HZ, DURATION_S, rng=rng, **LINKS[name])[0]

    print("5th, 50th and 95th percentile over detected captures")
    print(f"{'emitter':<16}{'snr_db':>7}{'found':>7}  {'core fraction':<20}  "
          f"{'burst frames':<17}  {'slot lock':<20}  starts")
    for name in [*LINKS, "Bluetooth"]:
        for snr_db in args.snr_db:
            core, length, lock, starts = [], [], [], []
            for _ in range(args.trials):
                x = make(name) + complex_noise(n, 10 ** (-snr_db / 10), rng)
                win = bank_detect(x, thr, MAX_BINS, QUIET_MAX)
                if win is None:
                    continue
                core.append(core_fraction(x, *win))
                length.append(burst_frames(x, *win, mask_wideband=True))
                v, k = slot_lock(x, *win, BT_BR["slot_s"], FS_HZ)
                lock.append(v)
                starts.append(k)
            if not core:
                print(f"{name:<16}{snr_db:7d}{0:7d}")
                continue
            c = np.percentile(core, [5, 50, 95])
            b = np.percentile(length, [5, 50, 95])
            # nan (fewer than two starts) counts as no lock at all
            g = np.percentile(np.nan_to_num(lock, nan=0.0), [5, 50, 95])
            m = np.percentile(starts, [5, 50, 95])
            print(f"{name:<16}{snr_db:7d}{len(core):7d}  "
                  + " ".join(f"{v:6.2f}" for v in c) + "  "
                  + " ".join(f"{v:5.0f}" for v in b) + "  "
                  + " ".join(f"{v:6.2f}" for v in g) + "  "
                  + " ".join(f"{v:3.0f}" for v in m))


if __name__ == "__main__":
    main()
