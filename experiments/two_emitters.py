"""Bearings with two emitters on the air: the interferometer against MUSIC, 4 elements.

Each capture holds the drone link of detection_curves.py and a second emitter, either
another link with the same parameters, started at a random point of its dwell, or Bluetooth
with a packet in every slot. The two sit sep_deg apart, on random sides of each other, both
within +/-60 degrees. Every estimator gets the same strong cells (cell_snapshots of the
whole capture, both emitters in it): phase_bearing, music_bearings told there are 1, 2 or 3
sources, and music_bearings with the number count_sources reads from the cells.
SNRs are packet power over noise power in the whole 20 MHz, per element.

An emitter counts as found when a bearing comes back within 2 degrees of it. "link" is the
share of captures where the drone link is found, "both" where both are, and "extra" the
mean number of bearings per capture that are within 2 degrees of neither. "n ok" is the
share of captures where count_sources gives the true number of emitters. The last rows
have the drone link alone, so there "both" is left out and a bearing is extra when it is
not the link's.

    python experiments/two_emitters.py --jobs 4
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import partial

import numpy as np
from bearing_error import FC_HZ, MAX_BEARING_DEG, SPACING_M
from detection_curves import BT, DURATION_S, FS_HZ, LINK

from rfdrone.array import (
    cell_snapshots,
    count_sources,
    music_bearings,
    phase_bearing,
    ula_snapshots,
)
from rfdrone.links import bluetooth_br, fhss_control

N_ELEMENTS = 4
FOUND_DEG = 2.0
OVERLAP = 4  # nfft / hop of cell_snapshots


def second_link(rng):
    iq, _ = fhss_control(FS_HZ, DURATION_S + LINK["dwell_s"], rng=rng, **LINK)
    late = rng.integers(round(LINK["dwell_s"] * FS_HZ))
    return iq[late:late + round(DURATION_S * FS_HZ)]


def bluetooth(rng):
    """Bluetooth capture with at least one packet inside the 20 MHz (about 1 in 100 has none)."""
    while True:
        iq, hops = bluetooth_br(FS_HZ, DURATION_S, rng=rng, **BT)
        if len(hops):
            return iq


SECOND = {"link": second_link, "bluetooth": bluetooth, "none": None}


def score(found_deg, emitters_deg):
    """(first emitter found, all emitters found, bearings near no emitter)."""
    near = np.abs(np.subtract.outer(found_deg, emitters_deg)) < FOUND_DEG
    return near[:, 0].any(), near.any(axis=0).all(), np.sum(~near.any(axis=1))


def run_row(row, trials, seed):
    """Mean score of each estimator over the captures of one table row, (5, 3), and the
    share of captures with the emitters counted right."""
    index, kind, link_db, second_db, sep_deg = row
    rng = np.random.default_rng([seed, index])
    scores, right = [], []
    for _ in range(trials):
        iq, _ = fhss_control(FS_HZ, DURATION_S, rng=rng, **LINK)
        half = rng.choice([-0.5, 0.5]) * sep_deg
        centre = rng.uniform(-MAX_BEARING_DEG + abs(half), MAX_BEARING_DEG - abs(half))
        emitters = [centre - half]
        x = ula_snapshots(10 ** (link_db / 20) * iq, N_ELEMENTS, SPACING_M, FC_HZ, emitters[0],
                          noise_power=1.0, rng=rng)
        if SECOND[kind]:
            emitters.append(centre + half)
            x += ula_snapshots(10 ** (second_db / 20) * SECOND[kind](rng), N_ELEMENTS,
                               SPACING_M, FC_HZ, emitters[1], noise_power=0.0)
        cells, _ = cell_snapshots(x)
        found = [[phase_bearing(cells, SPACING_M, FC_HZ)]]
        found += [music_bearings(cells, SPACING_M, FC_HZ, n) for n in (1, 2, 3)]
        n = count_sources(cells, OVERLAP)
        found.append(found[n] if n else np.array([]))  # found[n] is MUSIC told n
        scores.append([score(f, emitters) for f in found])
        right.append(n == len(emitters))
    return np.mean(scores, axis=0), np.mean(right)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=100)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--sep-deg", type=float, nargs="+", default=[5, 10, 20, 40])
    ap.add_argument("--jobs", type=int, default=1, help="rows to run at the same time")
    args = ap.parse_args()

    levels = [(-15, -15), (-10, -10), (0, 0), (-10, 0)]
    cases = [(kind, *lv, sep) for kind in ("link", "bluetooth") for lv in levels
             for sep in args.sep_deg]
    cases += [("none", link_db, 0, 0.0) for link_db in (-15, -10, 0)]
    # every row seeds its own generator, so the table is the same for any number of jobs
    rows = [(i, *case) for i, case in enumerate(cases)]

    print(f"{'':>29}  {'phase':>5}  {'music 1':>7}  {'music 2':>17}  {'music 3':>17}"
          f"  {'music counted':>23}")
    print(f"{'second':>9}{'link_db':>8}{'2nd_db':>7}{'sep':>5}  {'link':>5}  {'link':>7}"
          + f"  {'link':>5}{'both':>6}{'extra':>6}" * 3 + f"{'n ok':>6}")
    with ProcessPoolExecutor(args.jobs) as pool:
        results = pool.map(partial(run_row, trials=args.trials, seed=args.seed), rows)
        for (_, kind, link_db, second_db, sep), (s, right) in zip(rows, results, strict=True):
            alone = kind == "none"
            line = f"{kind:>9}{link_db:>8}{'-' if alone else second_db:>7}"
            line += f"{'-' if alone else format(sep, 'g'):>5}  {s[0, 0]:>5.2f}  {s[1, 0]:>7.2f}"
            for link, both, extra in s[2:]:
                line += f"  {link:>5.2f}{'-' if alone else format(both, '.2f'):>6}{extra:>6.2f}"
            print(f"{line}{right:>6.2f}", flush=True)


if __name__ == "__main__":
    main()
