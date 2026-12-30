"""Detection rate of the wideband energy detector and the tile detector on an FHSS link.

Each detector's threshold is the 99th percentile of its statistic over noise-only
captures, so the false alarm rate per capture is about 1 %. Both detectors see the same
captures. The tile is n_frames x n_bins spectrogram cells (256-point FFT, 12.8 us and
78.1 kHz per cell). SNR is packet power over noise power in the
whole capture bandwidth (fs_hz). The link parameters are assumptions chosen to look like
a 2.4 GHz FSK control radio; they are not taken from a particular protocol. A second
table runs the same detectors on captures holding only a Wi-Fi interferer, so every
detection there is a false alarm, and the last tables put the link and Wi-Fi in one
capture, one table per Wi-Fi level (--wifi-db, power over the noise).
The "narrow" column is the tile detector with a limit on the occupied bandwidth of the
region it found, which is meant to reject wideband emitters such as Wi-Fi. "masked" is
the same after leaving out the cells a wideband burst raised (detect.wideband_cells),
with its own noise-only threshold, and with the width gate's floor taken from the peak
tile's own spectrum (occupied_bins local_floor). "short" is "masked" with a limit on the
length of the burst it found (detect.burst_frames), and a last table has a carrier that
stays on and no link, so every detection there is a false alarm too. The very last table
has Bluetooth basic rate traffic and no link: a hopping emitter that is not a drone, which
these detectors are expected to find and a classifier will have to turn down. "bank" is the
bank of tile sizes with the mask, a check of the tile that won against the bins either
side of it, the width gate on that tile, the quiet test in place of the length limit and a
check that the emitter does not run on to the band edge (detect.bank_detect). It needs
neither the packet shape nor its length in advance.

    python experiments/detection_curves.py
    python experiments/detection_curves.py --plot figures/detection_vs_snr.png

--plot draws the energy and bank columns of the link-only table and of the mixed
table at the strongest --wifi-db level against link SNR (needs matplotlib). --jobs runs the
detectors in that many processes. The captures are still drawn one after another from one
generator, so the tables are the same for any number of jobs.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from itertools import islice

import numpy as np

from rfdrone.detect import (
    TILE_BANK,
    bank_detect,
    bank_thresholds,
    burst_frames,
    energy_statistic,
    occupied_bins,
    tile_bank_statistic,
    tile_statistic,
)
from rfdrone.links import (
    BT_BR,
    BT_CHANNELS_HZ,
    WIFI_20MHZ,
    bluetooth_br,
    fhss_control,
    ofdm_bursts,
)
from rfdrone.noise import complex_noise

FS_HZ = 20e6
DURATION_S = 10e-3
LINK = {"channels_hz": np.arange(-8, 9) * 1e6, "dwell_s": 2e-3, "packet_s": 0.5e-3,
        "sym_rate_hz": 250e3, "dev_hz": 50e3}
# Wi-Fi interferer on the capture centre unless --wifi-fc-mhz moves it. Its level is the
# power of the whole channel, so a channel partly outside the capture puts less in it.
# Burst length and mean gap are assumptions (about a 1500 byte frame at 6 Mbit/s, and a
# lightly loaded channel), not measured traffic.
WIFI = {**WIFI_20MHZ, "fc_hz": 0.0, "burst_s": 2e-3, "gap_s": 5e-3}
# "narrow" is the tile detector plus a limit on occupied bandwidth (78.1 kHz bins). 16 bins
# (1.25 MHz) is the widest a strong Bluetooth packet came out in a trial run on seed 1; a
# control packet gave 12 or fewer. Wi-Fi inside the band is the mask's job. The limit is for
# a Wi-Fi channel the band edge cuts to a strip, and a strip under about 1.3 MHz gets past
# it (NOTES.md, 2026-12-28). The bank turns that down by its band edge check; "narrow",
# "masked" and "short" do not have it. The tables below use seed 0.
MAX_BINS = 16
# "short" adds a limit on burst length (12.8 us frames). A packet is 39 frames. 80 frames
# sits above every link value in a trial run on seed 1 (79 at most, link at -20 dB with
# 0 dB Wi-Fi) and under the 69 to 77 of a carrier just strong enough to be detected (1st
# and 5th percentiles at -25 dB). NOTES.md, 2026-12-02; the tables below use seed 0.
MAX_FRAMES = 80
# "bank" asks the winning tile's bins to go quiet somewhere else in the capture. A hopping
# link leaves them, so its quietest stretch there holds only noise and quiet_level comes
# out below 0: the lowest of many noisy stretches. In a trial run on seed 1 it was -0.04 at
# most on packets of 0.125 to 2 ms (2 ms at -20 dB), and a carrier detected at -25 dB was
# over 0 in 0.95 of captures (NOTES.md, 2026-12-04).
QUIET_MAX = 0.0
# Bluetooth with the capture tuned to 2441 MHz, so 19 of its 79 channels fit, and a packet
# in every slot: a busy link, an assumption standing in for audio or file transfer.
BT = {**BT_BR, "channels_hz": BT_CHANNELS_HZ - 2441e6, "slot_use": 1.0}


def statistics(x, tile):
    """Statistic of each single detector, and the bank's one per tile size."""
    tile = tuple(tile)
    bank = tile_bank_statistic(x, mask_wideband=True)
    # the masked tile is one of the bank's tiles unless --tile picks another
    masked = bank[TILE_BANK.index(tile)] if tile in TILE_BANK else \
        tile_statistic(x, *tile, mask_wideband=True)
    return {"energy": energy_statistic(x), "tile": tile_statistic(x, *tile),
            "masked": masked}, bank


def decide(x, tile, thr_db, thr_bank, max_bins, max_frames):
    """Which of the table's columns detect something in the capture."""
    s, bank = statistics(x, tile)
    d = {k: s[k] > thr_db[k] for k in s}
    d["narrow"] = d["tile"] and occupied_bins(x, *tile) <= max_bins
    d["masked"] = d["masked"] and \
        occupied_bins(x, *tile, mask_wideband=True, local_floor=True) <= max_bins
    d["short"] = d["masked"] and burst_frames(x, *tile, mask_wideband=True) <= max_frames
    d["bank"] = bank_detect(x, thr_bank, max_bins, QUIET_MAX, stats=bank) is not None
    return d


def map_captures(pool, f, captures, jobs):
    """f of each capture, in order. A capture is 3.2 MB and pool.map takes in all it is
    given at once, so they go to the pool a few per process at a time."""
    captures = iter(captures)
    while batch := list(islice(captures, 8 * jobs)):
        yield from pool.map(f, batch)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--noise-trials", type=int, default=2000)
    ap.add_argument("--trials", type=int, default=200)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--tile", type=int, nargs=2, default=[39, 2], metavar=("FRAMES", "BINS"))
    ap.add_argument("--max-bins", type=int, default=MAX_BINS)
    ap.add_argument("--max-frames", type=float, default=MAX_FRAMES)
    ap.add_argument("--wifi-db", type=int, nargs="+", default=[-10, -8, -6, -3, 0],
                    help="Wi-Fi burst power over noise for the mixed tables, one table each")
    ap.add_argument("--wifi-fc-mhz", type=float, default=0.0,
                    help="Wi-Fi channel centre from the capture centre; past 1.875 MHz part "
                         "of the channel falls outside the capture")
    ap.add_argument("--plot", metavar="PNG", help="save detection rate against link SNR here")
    ap.add_argument("--jobs", type=int, default=1, help="captures to work on at the same time")
    args = ap.parse_args()
    wifi_params = {**WIFI, "fc_hz": args.wifi_fc_mhz * 1e6}

    rng = np.random.default_rng(args.seed)
    n = round(DURATION_S * FS_HZ)
    pool = ProcessPoolExecutor(args.jobs)
    h0, h0_bank = {}, []
    noise = (complex_noise(n, 1.0, rng) for _ in range(args.noise_trials))
    for s, bank in map_captures(pool, partial(statistics, tile=args.tile), noise, args.jobs):
        for k, v in s.items():
            h0.setdefault(k, []).append(v)
        h0_bank.append(bank)
    thr_db = {k: np.quantile(v, 0.99) for k, v in h0.items()}
    for k, t in thr_db.items():
        print(f"{k} threshold {t:.2f} dB from {args.noise_trials} noise-only captures")
    thr_bank = bank_thresholds(h0_bank, 0.01)
    print(f"bank thresholds {thr_bank.min():.2f} to {thr_bank.max():.2f} dB, 1 % over all tiles")

    detect = partial(decide, tile=args.tile, thr_db=thr_db, thr_bank=thr_bank,
                     max_bins=args.max_bins, max_frames=args.max_frames)
    columns = ["energy", "tile", "narrow", "masked", "short", "bank"]

    def table(title, snrs, make):
        print(title)
        print("snr_db  " + "  ".join(f"{k:>6}" for k in columns))
        rates = {}
        for snr_db in snrs:
            hits = dict.fromkeys(columns, 0)
            captures = (make(snr_db) for _ in range(args.trials))
            for d in map_captures(pool, detect, captures, args.jobs):
                for k, v in d.items():
                    hits[k] += v
            rates[snr_db] = {k: hits[k] / args.trials for k in columns}
            print(f"{snr_db:6d}  " + "  ".join(f"{rates[snr_db][k]:6.3f}" for k in columns),
                  flush=True)
        return rates

    def link_only(snr_db):
        iq, _ = fhss_control(FS_HZ, DURATION_S, rng=rng, **LINK)
        return iq + complex_noise(n, 10 ** (-snr_db / 10), rng)

    # SNR is burst power over noise power in the whole capture
    def wifi_only(snr_db):
        iq, _ = ofdm_bursts(FS_HZ, DURATION_S, rng=rng, **wifi_params)
        return iq + complex_noise(n, 10 ** (-snr_db / 10), rng)

    # a carrier that stays on for the whole capture, somewhere in the link's channel span,
    # standing in for a receiver spur or any narrowband emitter that does not hop
    def carrier_only(snr_db):
        f_hz = rng.uniform(LINK["channels_hz"].min(), LINK["channels_hz"].max())
        phase = 2 * np.pi * (f_hz * np.arange(n) / FS_HZ + rng.uniform())
        return 10 ** (snr_db / 20) * np.exp(1j * phase) + complex_noise(n, 1.0, rng)

    # SNR is packet power over noise power in the whole capture, as for the link
    def bluetooth_only(snr_db):
        iq, _ = bluetooth_br(FS_HZ, DURATION_S, rng=rng, **BT)
        return iq + complex_noise(n, 10 ** (-snr_db / 10), rng)

    # Wi-Fi bursts at a fixed level over the noise under the link; SNR is the link's, as in
    # the first table
    def link_and_wifi(wifi_db):
        def make(snr_db):
            iq, _ = fhss_control(FS_HZ, DURATION_S, rng=rng, **LINK)
            wifi, _ = ofdm_bursts(FS_HZ, DURATION_S, rng=rng, **wifi_params)
            p_noise = 10 ** (-snr_db / 10)
            wifi *= np.sqrt(p_noise * 10 ** (wifi_db / 10))
            return iq + wifi + complex_noise(n, p_noise, rng)
        return make

    alone = table("FHSS link",
                  [-30, -25, -22, -20, -18, -15, -10, -8, -6, -4, 0, 10, 20, 30, 40], link_only)
    table("Wi-Fi only, no link", [-20, -15, -10, -5, 0, 10], wifi_only)
    mixed = {}
    for wifi_db in args.wifi_db:
        mixed[wifi_db] = table(f"FHSS link with {wifi_db} dB Wi-Fi", [-20, -15, -10, -5, 0, 10],
                               link_and_wifi(wifi_db))
    table("Carrier only, no link", [-30, -27, -25, -20, -10, 0, 10], carrier_only)
    table("Bluetooth only, no link", [-25, -20, -15, -10, 0, 10, 20], bluetooth_only)
    pool.shutdown()
    if args.plot:
        wifi_db = max(args.wifi_db)
        where = "centred" if args.wifi_fc_mhz == 0 else f"{args.wifi_fc_mhz:g} MHz off centre"
        plot_rates(args.plot, alone, mixed[wifi_db], f"{wifi_db} dB Wi-Fi {where}", args.trials)


def plot_rates(path, alone, mixed, mixed_label, trials):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(6, 4))
    for rates, style, label in [(alone, "-", "link alone"), (mixed, "--", mixed_label)]:
        snrs = sorted(rates)
        for k, color in [("energy", "tab:gray"), ("bank", "tab:blue")]:
            name = "energy detector" if k == "energy" else "tile bank"
            ax.plot(snrs, [rates[s][k] for s in snrs], style, color=color, marker="o",
                    markersize=3, label=f"{name}, {label}")
    ax.set_xlabel("link SNR over the 20 MHz capture (dB)")
    ax.set_ylabel("detection rate")
    ax.set_title(f"1 % false alarms per capture, {trials} captures per point")
    ax.set_xlim(-31, 11)
    ax.set_ylim(-0.02, 1.02)
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8, loc="lower right")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    print(f"saved {path}")


if __name__ == "__main__":
    main()
