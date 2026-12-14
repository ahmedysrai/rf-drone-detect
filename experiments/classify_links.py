"""Confusion table of classify_emitter over drone links, Bluetooth and noise.

Each capture goes through bank_detect (thresholds from noise-only captures, 1 % false
alarms) and every one it finds is classified as a link or as Bluetooth. The cuts in
classify_emitter were read off the link_features.py tables, so the link variants there
are the ones the classifier was tuned on. The held-out variants below were not looked at
before the cuts were fixed: other symbol rates, dwells, packet lengths and channel grids,
including one whose dwell is a whole number of slots and whose symbol rate makes it about
as wide as Bluetooth, which the first two measurements call Bluetooth. That one set the
slot misfit cut and is now listed as tuned; the 450 kbaud variant, wide, on the slot grid
(4 slots) and with 2 ms packets, longer than a 3-slot packet may be, replaced it as the
held-out test of the misfit. Bluetooth is also run
with fewer slots in use, which gives fewer starts. Noise-only captures make the last row.

    python experiments/classify_links.py
"""
import argparse

import numpy as np
from detection_curves import BT, DURATION_S, FS_HZ, LINK, MAX_BINS, QUIET_MAX
from link_features import LINKS

from rfdrone.classify import BLUETOOTH, classify_emitter
from rfdrone.detect import bank_detect, bank_thresholds, tile_bank_statistic
from rfdrone.links import bluetooth_br, fhss_control
from rfdrone.noise import complex_noise

# Modulation index 0.4 (deviation 0.2 x symbol rate) as in link_features.py.
HELD_OUT = {
    "300 kbaud, 3 ms": {**LINK, "sym_rate_hz": 300e3, "dev_hz": 60e3, "dwell_s": 3e-3},
    "200 kbaud, 1.5 ms": {**LINK, "sym_rate_hz": 200e3, "dev_hz": 40e3, "dwell_s": 1.5e-3,
                          "packet_s": 0.3e-3},
    "2 MHz grid": {**LINK, "channels_hz": np.arange(-8, 9, 2) * 1e6},
    "dwell 5 ms": {**LINK, "dwell_s": 5e-3, "packet_s": 1e-3},
    "450 kbaud, 2.5 ms": {**LINK, "sym_rate_hz": 450e3, "dev_hz": 90e3, "dwell_s": 2.5e-3,
                          "packet_s": 2e-3},
}
# The slot misfit cut was set on this one (NOTES.md, 2026-12-13), so it counts as tuned.
TUNED_ON_MISFIT = {
    "400 kbaud, 1.25 ms": {**LINK, "sym_rate_hz": 400e3, "dev_hz": 80e3, "dwell_s": 1.25e-3},
}
BLUETOOTHS = {
    "Bluetooth": BT,
    "BT 60 % slots": {**BT, "slot_use": 0.6},
    "BT 30 % slots": {**BT, "slot_use": 0.3},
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

    def counts(make, noise_power):
        found = as_bt = 0
        for _ in range(args.trials):
            x = make() + complex_noise(n, noise_power, rng)
            win = bank_detect(x, thr, MAX_BINS, QUIET_MAX)
            if win is None:
                continue
            found += 1
            as_bt += classify_emitter(x, *win, FS_HZ) == BLUETOOTH
        return found, found - as_bt, as_bt

    rows = [(name, "tuned", lambda kw=kw: fhss_control(FS_HZ, DURATION_S, rng=rng, **kw)[0])
            for name, kw in {**LINKS, **TUNED_ON_MISFIT}.items()]
    rows += [(name, "held out", lambda kw=kw: fhss_control(FS_HZ, DURATION_S, rng=rng, **kw)[0])
             for name, kw in HELD_OUT.items()]
    rows += [(name, "tuned" if name == "Bluetooth" else "held out",
              lambda kw=kw: bluetooth_br(FS_HZ, DURATION_S, rng=rng, **kw)[0])
             for name, kw in BLUETOOTHS.items()]

    print(f"{args.trials} captures per row; found by bank_detect, then classified")
    print(f"{'emitter':<20}{'set':<10}{'snr_db':>7}{'found':>7}{'link':>6}{'BT':>5}")
    for name, kind, make in rows:
        for snr_db in args.snr_db:
            f, lk, bt = counts(make, 10 ** (-snr_db / 10))
            print(f"{name:<20}{kind:<10}{snr_db:7d}{f:7d}{lk:6d}{bt:5d}")
    f, lk, bt = counts(lambda: np.zeros(n, dtype=complex), 1.0)
    print(f"{'noise only':<20}{'':<10}{'':>7}{f:7d}{lk:6d}{bt:5d}")


if __name__ == "__main__":
    main()
