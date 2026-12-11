"""Features of a detected region, for telling one kind of emitter from another."""
import numpy as np

from rfdrone.detect import _box_mean, _peak_tile, _spectrogram_and_floor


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
    starts = np.array(starts)
    if len(starts) < 2:
        return float("nan"), len(starts)
    phase = 2 * np.pi * starts * nfft / fs_hz / slot_s
    return float(np.abs(np.exp(1j * phase).mean())), len(starts)
