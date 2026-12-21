"""Bearing error of the phase interferometer against SNR, for the drone link on a small ULA.

Each capture is the control link of detection_curves.py on a uniform linear array at
2441 MHz, elements half a wavelength apart, from a bearing drawn uniformly in +/-60
degrees, with receiver noise of power 1 on every element. SNR is packet power over noise
power in the whole 20 MHz, per element, as in the detection tables. phase_bearing is run
on the whole 10 ms capture, and again on the packet samples alone, picked from the
generator's own hop list: that column is what gating on a perfect detection would give,
not something the receiver can do yet. The third column runs it on the spectrogram cells
that cell_snapshots picks from the captures themselves, which a receiver can do, and the
fourth runs music_bearings (one source) on the same cells. Error is in degrees, RMS and
90th percentile of the absolute error over the captures.

    python experiments/bearing_error.py
    python experiments/bearing_error.py --plot figures/bearing_error_vs_snr.png
"""
import argparse

import numpy as np
from detection_curves import DURATION_S, FS_HZ, LINK

from rfdrone.array import C_M_S, cell_snapshots, music_bearings, phase_bearing, ula_snapshots
from rfdrone.links import fhss_control

FC_HZ = 2.441e9
SPACING_M = C_M_S / FC_HZ / 2
MAX_BEARING_DEG = 60.0


def packet_samples(hops, n):
    """Boolean mask of the samples that hold a packet, from fhss_control's hop list."""
    n_pkt = round(LINK["packet_s"] * FS_HZ)
    keep = np.zeros(n, dtype=bool)
    for start in hops[:, 0].astype(int):
        keep[start:start + n_pkt] = True
    return keep


def errors(n_elements, snr_db, trials, rng):
    whole, gated, cells, music = [], [], [], []
    for _ in range(trials):
        iq, hops = fhss_control(FS_HZ, DURATION_S, rng=rng, **LINK)
        bearing_deg = rng.uniform(-MAX_BEARING_DEG, MAX_BEARING_DEG)
        x = ula_snapshots(np.sqrt(10 ** (snr_db / 10)) * iq, n_elements, SPACING_M, FC_HZ,
                          bearing_deg, noise_power=1.0, rng=rng)
        whole.append(phase_bearing(x, SPACING_M, FC_HZ) - bearing_deg)
        gated.append(phase_bearing(x[:, packet_samples(hops, iq.size)], SPACING_M, FC_HZ)
                     - bearing_deg)
        kept = cell_snapshots(x)[0]
        cells.append(phase_bearing(kept, SPACING_M, FC_HZ) - bearing_deg)
        music.append(music_bearings(kept, SPACING_M, FC_HZ)[0] - bearing_deg)
    return np.abs(whole), np.abs(gated), np.abs(cells), np.abs(music)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=200)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--elements", type=int, nargs="+", default=[2, 4])
    ap.add_argument("--snr-db", type=int, nargs="+", default=list(range(-30, 11, 5)))
    ap.add_argument("--plot", help="write a figure of RMS error against SNR to this path")
    args = ap.parse_args()

    rng = np.random.default_rng(args.seed)
    rows = {}
    print(f"{'elements':>8}{'snr_db':>7}  {'whole rms':>9}{'p90':>7}  {'packets rms':>11}{'p90':>7}"
          f"  {'cells rms':>9}{'p90':>7}  {'music rms':>9}{'p90':>7}")
    for m in args.elements:
        for snr_db in args.snr_db:
            errs = errors(m, snr_db, args.trials, rng)
            rows[m, snr_db] = [np.sqrt(np.mean(e ** 2)) for e in errs]
            print(f"{m:>8}{snr_db:>7}  {rows[m, snr_db][0]:>9.2f}{np.percentile(errs[0], 90):>7.2f}"
                  f"  {rows[m, snr_db][1]:>11.2f}{np.percentile(errs[1], 90):>7.2f}"
                  f"  {rows[m, snr_db][2]:>9.2f}{np.percentile(errs[2], 90):>7.2f}"
                  f"  {rows[m, snr_db][3]:>9.2f}{np.percentile(errs[3], 90):>7.2f}")

    if args.plot:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, ax = plt.subplots(figsize=(6, 4))
        for m in args.elements:
            ax.semilogy(args.snr_db, [rows[m, s][0] for s in args.snr_db], "o-",
                        label=f"{m} elements, whole capture")
            ax.semilogy(args.snr_db, [rows[m, s][1] for s in args.snr_db], "s--",
                        label=f"{m} elements, packet samples only")
            ax.semilogy(args.snr_db, [rows[m, s][2] for s in args.snr_db], "^:",
                        label=f"{m} elements, strong cells")
            ax.semilogy(args.snr_db, [rows[m, s][3] for s in args.snr_db], "d-.",
                        label=f"{m} elements, MUSIC on strong cells")
        ax.set_xlabel("packet SNR in 20 MHz, per element (dB)")
        ax.set_ylabel("RMS bearing error (deg)")
        ax.grid(True, which="both", alpha=0.3)
        ax.legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(args.plot, dpi=150)


if __name__ == "__main__":
    main()
