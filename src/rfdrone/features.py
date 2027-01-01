"""Features of a detected region, for telling one kind of emitter from another."""
from itertools import pairwise

import numpy as np

from rfdrone.detect import _box_mean, _peak_tile, _spectrogram_and_floor
from rfdrone.links import BT_MAX_PACKET_S


def core_fraction(iq, n_frames, n_bins, core=1, half=8, nfft=256, mask_wideband=True):
    """Share of the detected emitter's power that sits within core bins of its peak bin.

    The spectrogram is averaged over the frames of the strongest n_frames x n_bins tile,
    as in occupied_bins, and its median bin is taken off as the floor (occupied_bins'
    local_floor). The peak bin is the strongest bin inside the tile. The excess power in
    the 2 * core + 1 bins around it is divided by the excess in the 2 * half + 1 bins
    around it, wrapping at the band edges as the DFT does.

    A narrow emitter keeps most of its power in the core: a tone on a bin centre puts all
    of it in the main lobe of the Hann window, three bins wide. A wider one spreads it
    over the half-window, so the share falls. The window is centred on the peak bin, not on
    the emitter's centre: for an emitter with a flat top 17 bins wide the share comes out
    anywhere from 3/17 to 3/9, depending on which bin of the top is highest. With 78.1 kHz bins the default half-window
    is 1.33 MHz across, wider than a 1 MHz Bluetooth channel. It is a ratio of sums rather
    than a width read off at some level under the peak, so it uses every bin's power and
    holds up closer to the detection threshold, where a level crossing lands on the noise.
    Noise alone can push it above 1 or below 0, as the excess of a bin can be negative.
    mask_wideband is as in occupied_bins, and on by default because the classifier works
    on what bank_detect found, which uses the mask.
    """
    if not 0 <= core < half or 2 * half + 1 > nfft:
        raise ValueError(f"need 0 <= core < half and 2 * half + 1 <= {nfft} bins")
    P, _ = _spectrogram_and_floor(iq, nfft, mask_wideband)
    f0, b0 = _peak_tile(P, n_frames, n_bins)
    s = P[f0:f0 + n_frames].mean(axis=0)
    s = s - np.median(s)
    peak = b0 + int(s[b0:b0 + n_bins].argmax())
    inner = s[(peak + np.arange(-core, core + 1)) % nfft].sum()
    outer = s[(peak + np.arange(-half, half + 1)) % nfft].sum()
    return float(inner / outer)


def _patches(on, min_run):
    """Patches of set cells in a boolean (frames, columns) map.

    A patch is a set of runs of set cells, each run within one column and at least min_run
    frames long, joined when runs in neighbouring columns overlap in time. Returns a list
    of patches, each a list of (column, first frame, frame after the last).
    """
    runs = []
    for c in range(on.shape[1]):
        edges = np.flatnonzero(np.diff(np.r_[0, on[:, c].astype(np.int8), 0]))
        runs += [(c, a, b) for a, b in zip(edges[::2], edges[1::2]) if b - a >= min_run]
    parent = list(range(len(runs)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, (c, a, b) in enumerate(runs):
        for j, (c2, a2, b2) in enumerate(runs[:i]):
            if c2 == c - 1 and a < b2 and a2 < b:
                parent[root(i)] = root(j)
    patches = {}
    for i, run in enumerate(runs):
        patches.setdefault(root(i), []).append(run)
    return list(patches.values())


def _burst_starts(iq, n_frames, n_bins, nfft, k_sigma, mask_wideband):
    """First frame of every burst that did not begin before the capture (see slot_lock)."""
    P, med = _spectrogram_and_floor(iq, nfft, mask_wideband)
    floor = med / np.log(2)
    A = _box_mean(P, n_frames, n_bins)
    thr = max(floor + 0.5 * (A.max() - floor),
              floor * (1 + k_sigma / np.sqrt(n_frames * n_bins)))
    starts = []
    for patch in _patches(A > thr, max(n_frames // 4, 1)):
        t, c = max(((t, c) for c, a, b in patch for t in range(a, b)), key=lambda tc: A[tc])
        above = A[:t + 1, c] > floor + 0.5 * (A[t, c] - floor)
        first = t + 1 - np.argmin(above[::-1]) if not above.all() else 0
        if first > 0:
            starts.append(first)
    return np.array(starts)


def slot_lock(iq, n_frames, n_bins, slot_s, fs_hz, nfft=256, k_sigma=5.0,
              mask_wideband=True):
    """How closely the bursts in a capture start on a common grid of slot_s.

    The spectrogram is averaged over n_frames x n_bins tiles, the tile size bank_detect
    picked, at every frame and bin. A tile is on when its excess over the floor is more
    than half that of the strongest tile, and more than k_sigma noise standard deviations
    (floor / sqrt(n_frames * n_bins)) whatever the strongest tile is. Each burst is a
    patch of tiles that are on, in any channel, and runs shorter than a quarter of a tile
    are taken as noise. The burst's start is read in the patch's strongest tile: the first
    frame of the stretch, ending there, over which that tile column stays above half the
    tile's own excess. Half of each burst's own level rather than of the strongest burst's
    keeps one that falls between two bins, and so peaks lower, from reading late. Each
    start becomes a phase, 2 pi times start time over slot_s, and the length of the mean
    of the unit vectors at those phases is returned with the number of starts.

    Bursts that start on the grid, as Bluetooth packets start on its 625 us slots, give
    phases that agree and a length near 1. Starts off the grid, or on a period that is not
    a whole number of slots, give a length near 0, or about 1 / sqrt(n) for n random
    starts. A link whose dwell is a whole number of slots also reads near 1: this measures
    the grid, not the protocol. The start sits about half a tile before the burst for any
    burst at least a tile long, so the offset is the same for every burst and drops out of
    the phases. A start at frame 0 means the burst began before the capture, so it is left
    out. One start has nothing to agree with, so with fewer than two the length is nan.
    """
    if slot_s <= 0:
        raise ValueError(f"slot {slot_s:g} s is not positive")
    starts = _burst_starts(iq, n_frames, n_bins, nfft, k_sigma, mask_wideband)
    if len(starts) < 2:
        return float("nan"), len(starts)
    phase = 2 * np.pi * starts * nfft / fs_hz / slot_s
    return float(np.abs(np.exp(1j * phase).mean())), len(starts)


def _run_around(above, i):
    """First and last index of the run of True in above that holds index i."""
    first = i - int(np.argmin(above[i::-1])) + 1 if not above[:i + 1].all() else 0
    last = i + int(np.argmin(above[i:])) - 1 if not above[i:].all() else len(above) - 1
    return first, last


def _measured_bursts(iq, n_frames, n_bins, nfft, smooth, k_sigma, mask_wideband):
    """(first, last) frame of every burst wholly inside the capture (see slot_misfit)."""
    P, med = _spectrogram_and_floor(iq, nfft, mask_wideband)
    floor = med / np.log(2)
    A = _box_mean(P, n_frames, n_bins)
    thr = max(floor + 0.5 * (A.max() - floor),
              floor * (1 + k_sigma / np.sqrt(n_frames * n_bins)))
    kernel = np.ones(smooth) / smooth
    bursts = []
    for patch in _patches(A > thr, max(n_frames // 4, 1)):
        t, _ = max(((t, c) for c, a, b in patch for t in range(a, b)), key=lambda tc: A[tc])
        lo = min(c for c, _, _ in patch)
        hi = max(c for c, _, _ in patch) + n_bins
        excess = P[:, lo:hi].sum(axis=1) - floor * (hi - lo)
        fine = np.convolve(excess, kernel, mode="same")
        peak = t + int(fine[t:t + n_frames].argmax())
        first, last = _run_around(fine > 0.5 * excess[t:t + n_frames].mean(), peak)
        if last >= first:
            first, last = _run_around(fine > 0.5 * np.median(fine[first:last + 1]), peak)
        if first > 0 and last < len(P) - 1:
            bursts.append((first, last))
    return bursts


def _misfit_pairs(bursts, frame_s, slot_s, max_packet_s, tol_frames):
    """Burst pairs that no Bluetooth packet timing allows, and pairs in all (slot_misfit)."""
    merged = []
    for a, b in sorted(bursts):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    bursts = merged
    limits = sorted(max_packet_s.items())
    bad = 0
    for (a, b), (a2, _) in pairwise(bursts):
        length_s = (b - a + 1 - tol_frames) * frame_s
        gap_s = (a2 - a + tol_frames) * frame_s
        slots = next((k for k, lim in limits if length_s <= lim), None)
        bad += slots is None or gap_s < slots * slot_s
    return bad, max(len(bursts) - 1, 0)


def slot_misfit(iq, n_frames, n_bins, fs_hz, slot_s=625e-6, max_packet_s=None, smooth=16,
                tol_frames=6, nfft=256, k_sigma=5.0, mask_wideband=True):
    """Share of burst pairs whose timing a Bluetooth piconet could not have produced.

    Bluetooth basic rate is time division duplex on 625 us slots: one packet at a time, and
    a packet longer than one slot allows (366 us) takes three or five slots, so the next
    packet, from either side, starts three or five slots after it at the earliest. A burst
    of length L followed by the next start at a gap G breaks this when L is longer than
    any packet may be, or when G is shorter than the slots a packet of length L takes.
    Slot lock and core fraction do not see this: a link of about Bluetooth's width that
    hops every two slots passes both (NOTES.md, 2026-12-12), but its 0.5 ms packets every
    1.25 ms fit no Bluetooth packet type.

    Bursts are found as in slot_lock: patches of n_frames x n_bins tiles over half the
    strongest tile's excess and k_sigma noise standard deviations. Each burst is then
    measured on the excess power summed over every bin the patch covers, so all of the
    emitter's power counts and not only the share in one tile column: bank_detect can pick
    a tile one bin wide on an emitter four bins wide, and in that one column a 2 ms packet
    at -15 dB broke into pieces short enough to fit a 3-slot packet (NOTES.md,
    2026-12-14). The sum is averaged over smooth frames (205 us by default) rather than
    over a whole tile: a tile longer than the burst would stretch it to the tile's length,
    and a Bluetooth packet read as one 39 frame tile (499 us) would look too long for one
    slot. With fewer frames, noisy frames dipped under the level at -15 dB and broke long
    bursts into pieces that fit a shorter packet (8 frames, NOTES.md 2026-12-16). The
    burst is first taken as the stretch around the highest frame, within the strongest
    tile's frames, over half the sum's mean over those frames, and then again over half
    the median of the smoothed sum along that first stretch. The second level comes from
    the packet itself: the tile's mean falls with the share of the tile the packet fills,
    and at a quarter of the packet's level the ramps of the smoothing put each edge a few
    frames out (NOTES.md, 2026-12-17). Bursts that touch
    either end of the capture are cut and are left out. Bursts that overlap in time are
    joined into one, as neither a piconet nor a hopping link sends two packets at once:
    one packet could otherwise be counted twice, by two patches that its spectrum or the
    noise split, and the pair would read as a gap of zero. tol_frames is taken off each
    length and added to each gap before the check, for the spread of the edges at low SNR
    and the ramps of the smoothing.

    max_packet_s maps slots to the longest packet for that many (BT_MAX_PACKET_S by
    default). Returns the share of consecutive pairs that break the rule and the number of
    pairs, nan with no pairs. Bursts of two emitters in one capture make pairs of their
    own, so a second emitter can raise the share (two_networks handles two piconets).
    """
    if max_packet_s is None:
        max_packet_s = BT_MAX_PACKET_S
    if slot_s <= 0 or smooth < 1:
        raise ValueError("need slot_s > 0 and smooth >= 1")
    bursts = _measured_bursts(iq, n_frames, n_bins, nfft, smooth, k_sigma, mask_wideband)
    bad, pairs = _misfit_pairs(bursts, nfft / fs_hz, slot_s, max_packet_s, tol_frames)
    return (bad / pairs if pairs else float("nan")), pairs


def _two_grids(phase):
    """Best split of the phases into two groups, as (lock, (direction, direction)).

    Each group is a run of neighbours round the circle, two phases or more. The lock is the
    sum of the two groups' vector lengths over the number of phases, so it is 1 when each
    group agrees within itself, whatever the angle between the two.
    """
    z = np.exp(1j * np.sort(phase % (2 * np.pi)))
    n, total = len(z), z.sum()
    c = np.r_[0, np.cumsum(z)]
    best, directions = 0.0, None
    for i in range(n):
        for j in range(i + 2, min(n, i + n - 2) + 1):
            one = c[j] - c[i]
            two = total - one
            lock = (abs(one) + abs(two)) / n
            if lock > best:
                best, directions = lock, (one / abs(one), two / abs(two))
    return best, directions


def _even_hops(starts, min_gap, tol_frames):
    """True if the starts sit on one period of min_gap frames or more, with any missing."""
    gaps = np.diff(np.sort(starts))
    if gaps.min() < min_gap:
        return False
    steps = np.round(gaps / gaps.min())
    return bool(np.all(np.abs(gaps - steps * gaps.sum() / steps.sum()) <= tol_frames))


def two_networks(iq, n_frames, n_bins, fs_hz, slot_s=625e-6, grid_cut=0.95, misfit_cut=0.5,
                 min_starts=5, min_pairs=2, hop_tol=8, smooth=16, tol_frames=6, nfft=256,
                 k_sigma=5.0, mask_wideband=True):
    """True if the bursts look like two Bluetooth networks, each on a slot clock of its own.

    Two clocks break both slot measurements: half a slot apart their phases cancel in
    slot_lock, and a packet of one soon after a packet of the other is a pair slot_misfit
    turns down. Here the burst starts are split into two groups by phase, and three things
    have to hold. The groups' pooled lock is grid_cut or more. Inside the groups the share
    of misfit pairs is under misfit_cut, unless there are fewer than min_pairs of them to go
    by. And the starts are not evenly spaced: a link hops with one period, and one with a
    dwell of 2.5 slots falls on two grids half a slot apart as neatly as two networks do.
    Spaced evenly means every gap is a whole number of the shortest, to hop_tol frames, and
    the shortest is at least 1.25 slots, since two networks half a slot apart also keep all
    their gaps to a multiple of half a slot.

    Under min_starts starts the answer is False. Four starts of a 2.2 ms dwell split into
    two pairs at a lock of 0.95 in most captures (NOTES.md, 2027-01-01). The bursts are
    found and measured as in slot_lock and slot_misfit.
    """
    frame_s = nfft / fs_hz
    starts = _burst_starts(iq, n_frames, n_bins, nfft, k_sigma, mask_wideband)
    if len(starts) < max(min_starts, 4):
        return False
    lock, directions = _two_grids(2 * np.pi * starts * frame_s / slot_s)
    if lock < grid_cut or _even_hops(starts, 1.25 * slot_s / frame_s, hop_tol):
        return False
    groups = [], []
    for first, last in _measured_bursts(iq, n_frames, n_bins, nfft, smooth, k_sigma,
                                        mask_wideband):
        z = np.exp(2j * np.pi * first * frame_s / slot_s)
        one, two = ((z * d.conjugate()).real for d in directions)
        groups[int(two > one)].append((first, last))
    counts = [_misfit_pairs(g, frame_s, slot_s, BT_MAX_PACKET_S, tol_frames) for g in groups]
    bad, pairs = (sum(c) for c in zip(*counts, strict=True))
    return pairs < min_pairs or bad / pairs < misfit_cut
