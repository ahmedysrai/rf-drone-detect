"""The fixed 39 x 2 tile against the bank of tile sizes, on links with other packet lengths.

Both detectors mask wideband cells first and apply the 12-bin width gate, as the "masked"
column of detection_curves.py does; the bank applies it with the tile that won. The fixed
tile's threshold is the 99th percentile of its noise-only values and the bank's come from
detect.bank_thresholds at 1 %, all from the same noise captures. The link is the one in
detection_curves.py with only the packet length changed; a 2 ms packet fills its whole
dwell. SNR is packet power over noise power in the whole capture bandwidth. The burst
length limit of detection_curves.py is left out here: it is set from the 0.5 ms packet.
The "quiet" column is the bank with a test that the winning tile's bins go quiet
somewhere else in the capture (detect.quiet_level at or under 0), which a hopping link
passes and a carrier that stays on does not. A last table has such a carrier and no link,
so every detection there is a false alarm.

    python experiments/tile_bank.py
"""
import argparse

import numpy as np
from detection_curves import DURATION_S, FS_HZ, LINK, MAX_BINS, WIFI

from rfdrone.detect import (
    TILE_BANK,
    bank_thresholds,
    occupied_bins,
    quiet_level,
    tile_bank_statistic,
)
from rfdrone.links import fhss_control, ofdm_bursts
from rfdrone.noise import complex_noise

FIXED = TILE_BANK.index((39, 2))
# A hopping link leaves the winning tile's bins, so its quietest stretch there holds only
# noise and quiet_level comes out below 0: the lowest of many noisy stretches. In a trial
# run on seed 1 it was -0.04 at most on packets of 0.125 to 2 ms (2 ms at -20 dB), and
# a carrier detected at -25 dB was over 0 in 0.95 of captures (NOTES.md, 2026-12-04).
QUIET_MAX = 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--noise-trials", type=int, default=2000)
    ap.add_argument("--check-trials", type=int, default=1000,
                    help="fresh noise-only captures to check the false alarm rate on")
    ap.add_argument("--trials", type=int, default=200)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--packet-ms", type=float, nargs="+", default=[0.125, 0.25, 0.5, 1, 2])
    ap.add_argument("--snr-db", type=int, nargs="+", default=[-26, -23, -20, -17, -14, -11, -8])
    args = ap.parse_args()

    rng = np.random.default_rng(args.seed)
    n = round(DURATION_S * FS_HZ)

    def stats(x):
        return tile_bank_statistic(x, mask_wideband=True)

    h0 = np.array([stats(complex_noise(n, 1.0, rng)) for _ in range(args.noise_trials)])
    thr_fixed = np.quantile(h0[:, FIXED], 0.99)
    thr_bank = bank_thresholds(h0, 0.01)
    q = np.mean(h0[:, FIXED] <= thr_bank[FIXED])
    print(f"fixed 39x2 threshold {thr_fixed:.2f} dB; bank holds each tile at its {q:.4f} "
          f"quantile, 39x2 at {thr_bank[FIXED]:.2f} dB ({args.noise_trials} noise captures)")

    def decide(x):
        s = stats(x)
        fixed = s[FIXED] > thr_fixed and occupied_bins(
            x, *TILE_BANK[FIXED], mask_wideband=True, local_floor=True) <= MAX_BINS
        margin = s - thr_bank
        win = TILE_BANK[margin.argmax()]
        bank = margin.max() > 0 and occupied_bins(
            x, *win, mask_wideband=True, local_floor=True) <= MAX_BINS
        quiet = bank and quiet_level(x, *win, mask_wideband=True) <= QUIET_MAX
        return fixed, bank, quiet, win

    h1 = np.array([stats(complex_noise(n, 1.0, rng)) for _ in range(args.check_trials)])
    print(f"false alarms on {args.check_trials} fresh noise captures, before the width gate: "
          f"fixed {np.mean(h1[:, FIXED] > thr_fixed):.3f}, "
          f"bank {np.mean((h1 > thr_bank).any(axis=1)):.3f}")

    def run(make, *make_args):
        hits, wins = np.zeros(3), []
        for _ in range(args.trials):
            fixed, bank, quiet, win = decide(make(*make_args))
            hits += fixed, bank, quiet
            if bank:
                wins.append(win)
        return hits / args.trials, wins

    def link_capture(link, snr_db):
        iq, _ = fhss_control(FS_HZ, DURATION_S, rng=rng, **link)
        return iq + complex_noise(n, 10 ** (-snr_db / 10), rng)

    def wifi_capture(wifi_db):
        iq, _ = ofdm_bursts(FS_HZ, DURATION_S, rng=rng, **WIFI)
        return iq + complex_noise(n, 10 ** (-wifi_db / 10), rng)

    # as in detection_curves.py: a carrier somewhere in the link's channel span
    def carrier_capture(snr_db):
        f_hz = rng.uniform(LINK["channels_hz"].min(), LINK["channels_hz"].max())
        phase = 2 * np.pi * (f_hz * np.arange(n) / FS_HZ + rng.uniform())
        return 10 ** (snr_db / 20) * np.exp(1j * phase) + complex_noise(n, 1.0, rng)

    for packet_ms in args.packet_ms:
        link = {**LINK, "packet_s": packet_ms * 1e-3}
        print(f"\n{packet_ms:g} ms packet ({packet_ms * 1e-3 * FS_HZ / 256:.0f} frames)")
        print("snr_db   fixed    bank   quiet   bank tile (median frames x bins when detected)")
        for snr_db in args.snr_db:
            (fixed, bank, quiet), wins = run(link_capture, link, snr_db)
            tile = "-" if not wins else \
                "{:g} x {:g}".format(*np.median(np.array(wins), axis=0))
            print(f"{snr_db:6d}  {fixed:6.3f}  {bank:6.3f}  {quiet:6.3f}   {tile}")

    print("\nWi-Fi only, centred, no link (false alarms)")
    print("wifi_db  fixed    bank   quiet")
    for wifi_db in [-10, -5, 0, 10]:
        (fixed, bank, quiet), _ = run(wifi_capture, wifi_db)
        print(f"{wifi_db:7d}  {fixed:6.3f}  {bank:6.3f}  {quiet:6.3f}")

    print("\nCarrier only, no link (false alarms)")
    print("snr_db   fixed    bank   quiet")
    for snr_db in [-30, -28, -27, -26, -25, -23, -20, 0]:
        (fixed, bank, quiet), _ = run(carrier_capture, snr_db)
        print(f"{snr_db:6d}  {fixed:6.3f}  {bank:6.3f}  {quiet:6.3f}")


if __name__ == "__main__":
    main()
