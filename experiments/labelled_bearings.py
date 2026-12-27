"""A bearing and a label for every emitter on a 4 element array (receiver.label_emitters).

Each capture holds the drone link of detection_curves.py, alone or with one of three others:
a second link, Bluetooth with a packet in every slot (both as in two_emitters.py), or
Wi-Fi on the capture centre. The two sit sep_deg apart, on random sides of each other, both
within +/-60 degrees. The detector's thresholds come from noise-only captures of one
element, 1 % false alarms per capture. SNRs are packet or burst power over noise power in
the whole 20 MHz, per element.

"link" is the share of captures with a bearing within 2 degrees of the drone link that is
labelled a link, and "2nd" the same for the second emitter: link or Bluetooth, or for Wi-Fi
a bearing without a label. "wrong" is the share where either gets a label it should not
have, and "none" where the link or a hopping second emitter gets a bearing but no label.
"stray" is the mean number of labelled bearings per capture that are within 2 degrees of
neither.

    python experiments/labelled_bearings.py --jobs 4
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import partial

import numpy as np
from bearing_error import FC_HZ, MAX_BEARING_DEG, SPACING_M
from detection_curves import DURATION_S, FS_HZ, LINK, MAX_BINS, QUIET_MAX, WIFI
from two_emitters import FOUND_DEG, N_ELEMENTS, bluetooth, second_link

from rfdrone import classify
from rfdrone.array import ula_snapshots
from rfdrone.detect import bank_thresholds, tile_bank_statistic
from rfdrone.links import fhss_control, ofdm_bursts
from rfdrone.noise import complex_noise
from rfdrone.receiver import label_emitters


def wifi(rng):
    """Wi-Fi capture with at least one burst in it (about 1 in 7 has none)."""
    while True:
        iq, bursts = ofdm_bursts(FS_HZ, DURATION_S, rng=rng, **WIFI)
        if len(bursts):
            return iq


# generator of the second emitter and the label it should get
SECOND = {"link": (second_link, classify.LINK), "bluetooth": (bluetooth, classify.BLUETOOTH),
          "wifi": (wifi, None)}


def noise_statistic(index, seed):
    rng = np.random.default_rng([seed, 0, index])
    return tile_bank_statistic(complex_noise(round(DURATION_S * FS_HZ), 1.0, rng),
                               mask_wideband=True)


def score(found, emitters):
    """(first right, last right, any wrong, any hopping one unlabelled, stray labels).

    found and emitters are lists of (bearing_deg, label).
    """
    right, wrong, none = [], False, False
    for deg, label in emitters:
        got = [lab for b, lab in found if abs(b - deg) < FOUND_DEG]
        right.append(label in got)
        wrong |= any(lab not in (None, label) for lab in got)
        none |= label is not None and None in got
    stray = sum(lab is not None and all(abs(b - deg) >= FOUND_DEG for deg, _ in emitters)
                for b, lab in found)
    return right[0], right[-1], wrong, none, stray


def run_row(row, trials, seed, thresholds):
    index, kind, link_db, second_db, sep_deg = row
    rng = np.random.default_rng([seed, 1, index])
    scores = []
    for _ in range(trials):
        iq, _ = fhss_control(FS_HZ, DURATION_S, rng=rng, **LINK)
        half = rng.choice([-0.5, 0.5]) * sep_deg
        centre = rng.uniform(-MAX_BEARING_DEG + abs(half), MAX_BEARING_DEG - abs(half))
        emitters = [(centre - half, classify.LINK)]
        x = ula_snapshots(10 ** (link_db / 20) * iq, N_ELEMENTS, SPACING_M, FC_HZ,
                          centre - half, noise_power=1.0, rng=rng)
        if kind != "none":
            make, label = SECOND[kind]
            emitters.append((centre + half, label))
            x += ula_snapshots(10 ** (second_db / 20) * make(rng), N_ELEMENTS, SPACING_M,
                               FC_HZ, centre + half, noise_power=0.0)
        found = label_emitters(x, SPACING_M, FC_HZ, FS_HZ, thresholds, MAX_BINS, QUIET_MAX)
        scores.append(score(found, emitters))
    return np.mean(scores, axis=0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--noise-trials", type=int, default=1000)
    ap.add_argument("--trials", type=int, default=100)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--sep-deg", type=float, nargs="+", default=[10, 20, 40])
    ap.add_argument("--jobs", type=int, default=1, help="rows to run at the same time")
    args = ap.parse_args()

    levels = [(-15, -15), (-10, -10), (0, 0), (-10, 0)]
    cases = [(kind, *lv, sep) for kind in SECOND for lv in levels for sep in args.sep_deg]
    cases += [("none", link_db, 0, 0.0) for link_db in (-20, -15, -10, 0)]
    # every row seeds its own generator, so the table is the same for any number of jobs
    rows = [(i, *case) for i, case in enumerate(cases)]

    print(f"{'second':>9}{'link_db':>8}{'2nd_db':>7}{'sep':>5}"
          f"{'link':>7}{'2nd':>6}{'wrong':>7}{'none':>6}{'stray':>7}")
    with ProcessPoolExecutor(args.jobs) as pool:
        h0 = list(pool.map(partial(noise_statistic, seed=args.seed), range(args.noise_trials)))
        run = partial(run_row, trials=args.trials, seed=args.seed,
                      thresholds=bank_thresholds(h0, 0.01))
        for (_, kind, link_db, second_db, sep), s in zip(rows, pool.map(run, rows), strict=True):
            alone = kind == "none"
            link, second, wrong, none, stray = s
            print(f"{kind:>9}{link_db:>8}{'-' if alone else second_db:>7}"
                  f"{'-' if alone else format(sep, 'g'):>5}{link:>7.2f}"
                  f"{'-' if alone else format(second, '.2f'):>6}"
                  f"{wrong:>7.2f}{none:>6.2f}{stray:>7.2f}", flush=True)


if __name__ == "__main__":
    main()
