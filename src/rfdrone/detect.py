"""Link detectors. Each returns a statistic; the threshold is set by the caller."""
import hashlib

import numpy as np

from rfdrone.spectro import spectrogram


def energy_statistic(iq, nfft=256):
    """Wideband energy detector: peak frame energy over median frame energy, in dB.

    The median stands in for the noise floor. It is biased upwards once a link is on in
    more than half the frames, which a hopping control link with short packets is not.
    """
    e = spectrogram(iq, nfft).sum(axis=1)
    return 10 * np.log10(e.max() / np.median(e))


def _box_mean(P, n_frames, n_bins):
    """Mean of P over every n_frames x n_bins block (valid positions only)."""
    c = np.cumsum(np.cumsum(P, axis=0), axis=1)
    c = np.pad(c, ((1, 0), (1, 0)))
    s = c[n_frames:, n_bins:] - c[:-n_frames, n_bins:] - c[n_frames:, :-n_bins] \
        + c[:-n_frames, :-n_bins]
    return s / (n_frames * n_bins)


def _moving_mean(x, n):
    """Mean over n rows centred on each row of x, over the rows that exist at the ends."""
    c = np.pad(np.cumsum(x, axis=0), ((1, 0), (0, 0)))
    i = np.arange(len(x)) - n // 2
    lo, hi = np.clip(i, 0, None), np.minimum(i + n, len(x))
    return (c[hi] - c[lo]) / (hi - lo)[:, None]


def _sub_band_rise(P, n_sub, n_avg, ref_quantile):
    """Level of each sub-band in each frame, and that level over its quiet reference.

    The level is the lower quartile of the n_sub bins of the spectrogram averaged over
    n_avg frames. Averaging first leaves each bin with a small spread, and the lower
    quartile ignores a narrowband signal and its skirts until they cover most of the
    sub-band. The reference is the ref_quantile of the level over the capture.
    """
    n_frames, nfft = P.shape
    if nfft % n_sub:
        raise ValueError(f"{nfft} bins do not split into sub-bands of {n_sub}")
    A = _moving_mean(P, n_avg).reshape(n_frames, nfft // n_sub, n_sub)
    level = np.quantile(A, 0.25, axis=2)
    return level, level / np.quantile(level, ref_quantile, axis=0)


def _grow(x, n_frames, n_cols):
    """Running maximum of x over n_frames rows and n_cols columns each way.

    Columns wrap around: the DFT is circular, so the leakage of a strong emitter just under
    +fs/2 lands in the first bins at -fs/2.
    """
    out = x.copy()
    for d in range(1, n_frames + 1):
        out[d:] = np.maximum(out[d:], x[:-d])
        out[:-d] = np.maximum(out[:-d], x[d:])
    grown = out.copy()
    for d in range(1, n_cols + 1):
        grown = np.maximum(grown, np.maximum(np.roll(out, d, axis=1), np.roll(out, -d, axis=1)))
    return grown


def _hold(high, low, min_run):
    """Runs of low, column by column, that hold a cell of high or last min_run frames.

    A run is a stretch of consecutive frames where low is set in that column. high is
    taken to be a subset of low.
    """
    starts = low & ~np.pad(low, ((1, 0), (0, 0)))[:-1]
    run = np.cumsum(starts, axis=0) * low
    out = np.zeros_like(low)
    for c in range(low.shape[1]):
        length = np.bincount(run[:, c])
        keep = np.union1d(run[high[:, c], c], np.flatnonzero(length >= min_run))
        out[:, c] = np.isin(run[:, c], keep[keep > 0])
    return out


# Sub-band widths in bins and the rise each needs. Each rise sits just above the largest
# ratio seen in 500 noise-only captures of 781 frames on seed 1 (1.42, 1.26, 1.18, 1.12);
# none of 500 more on seed 2 reached them (NOTES.md, 2026-11-27).
SUB_BANDS = ((32, 1.45), (64, 1.28), (128, 1.2), (256, 1.13))


def wideband_cells(P, sub_bands=SUB_BANDS, n_avg=32, ref_quantile=0.1, keep_db=15.0,
                   hold=0.5, min_run=64):
    """Boolean mask, shape of P, of the cells that a wideband emitter has raised.

    For each (width, rise) in sub_bands the band is cut into sub-bands of that many bins,
    and a sub-band is flagged in a frame when its level is more than rise times its quiet
    reference (_sub_band_rise). Narrow sub-bands keep a Wi-Fi channel that covers only part
    of the capture visible, where over the whole band its median barely moves (NOTES.md,
    2026-11-26). Wide ones average more bins, so their level spreads less and a weaker
    burst that fills them still shows. A cell is flagged if any width flags it. The
    reference is a low quantile because Wi-Fi can be on for more than half of a capture,
    so only ref_quantile of the frames need to be quiet.

    A weak burst can sit just under the rise and cross it in a few frames only, or not at
    all (NOTES.md, 2026-12-01). So a sub-band is also flagged through every run of frames
    where its rise stays above 1 + hold * (rise - 1) and that either crosses the full rise
    somewhere or lasts min_run frames. Noise crosses the lower level in about 1 % of frames,
    but its runs there were 39 frames at the longest in 1000 captures (seeds 1 and 2), and
    a 2 ms burst is 156 frames. A burst shorter than min_run still needs the full rise.

    A sub-band that a channel edge covers in part rises less and the averaging blurs the
    start and end of a burst, so the flags are grown by n_avg // 2 frames and one sub-band
    each way, wrapping from one band edge to the other. Inside the flagged region only cells
    within keep_db of the highest flagged level nearby are marked: a drone link strong
    enough to raise its own sub-band with its skirts (about 20 dB SNR and up with this
    unshaped CPFSK) keeps its packet. A Wi-Fi cell in a sub-band it fills exceeds keep_db
    with a probability of about e^-28, as cell powers are exponential. The level comes from
    the flagged sub-bands nearby, not the cell's own, because a sub-band that a channel edge
    only grazes has a level near the noise and strong Wi-Fi bins in it.
    """
    busy = np.zeros(P.shape, dtype=bool)
    near = np.zeros(P.shape)
    for n_sub, rise in sub_bands:
        level, r = _sub_band_rise(P, n_sub, n_avg, ref_quantile)
        flagged = _hold(r > rise, r > 1 + hold * (rise - 1), min_run)
        busy |= np.repeat(_grow(flagged, n_avg // 2, 1), n_sub, axis=1)
        near = np.maximum(near, np.repeat(_grow(level * flagged, n_avg // 2, 1), n_sub, axis=1))
    return busy & (P < near * 10 ** (keep_db / 10))


def local_level(P, n_frames=8, n_bins=9, busy=None, min_cells=64):
    """Mean power around each cell of P, from its own frames and the bins next to it.

    P is averaged over the n_frames frames up to each frame and over the n_frames from it
    on (fewer at the capture ends), and each average is reduced to the median over n_bins
    bins centred on the cell, wrapping at the band edges. The larger of the two is
    returned: at the start or end of a burst one of them still holds only noise, and the
    larger keeps the burst's first and last frames from being set against it. A packet 2
    to 3 bins wide raises a few of the n_bins and moves the median little, so a cell of a
    packet is set against the level of what is around it, not against itself.

    The median across bins misses a ripple that the emitter puts on its own spectrum: an
    OFDM burst in 12.8 us frames shows a pattern 4 bins long (its 312.5 kHz subcarrier
    spacing) about 2.5 dB from peak to trough, and its peak bins stood 1.3 to 1.5 times over
    the median (NOTES.md, 2026-12-08). So with busy, a boolean mask of the cells the
    emitter covers, each bin's level is multiplied by the median, over its busy frames, of
    its 8-frame average over that level. A packet holds a bin for a fraction of a burst and
    moves the median little. A bin with fewer than min_cells busy frames keeps its level.
    """
    if n_bins % 2 == 0:
        raise ValueError(f"n_bins must be odd to centre on a bin, got {n_bins}")
    c = np.pad(np.cumsum(P, axis=0), ((1, 0), (0, 0)))
    i = np.arange(len(P))
    before = (c[i + 1] - c[np.maximum(i + 1 - n_frames, 0)]) / \
        (i + 1 - np.maximum(i + 1 - n_frames, 0))[:, None]
    hi = np.minimum(i + n_frames, len(P))
    after = (c[hi] - c[i]) / (hi - i)[:, None]
    shifts = range(-(n_bins // 2), n_bins // 2 + 1)

    def across(A):
        # n_bins is odd, so the median is the middle value and a partial sort finds it
        stack = np.stack([np.roll(A, d, axis=1) for d in shifts])
        return np.partition(stack, n_bins // 2, axis=0)[n_bins // 2]

    level = np.maximum(across(before), across(after))
    if busy is None:
        return level
    ratio = np.where(busy, _moving_mean(P, n_frames) / level, np.nan)
    enough = busy.sum(axis=0) >= min_cells
    shape = np.ones(P.shape[1])
    shape[enough] = np.nanmedian(ratio[:, enough], axis=0)
    return level * shape


# The last result of _spectrogram_and_floor, keyed on the capture's bytes. bank_detect and
# the experiments ask for the masked spectrogram of one capture up to six times, and with
# the local level it takes about 0.2 s.
_last_spectrogram = {}


def _spectrogram_and_floor(iq, nfft, mask_wideband):
    """_masked_spectrogram, worked out again only when the capture or the arguments change.

    The key is a hash of the capture's bytes, not the array object, so a capture changed in
    place is worked out again. The caller gets a copy and may change it.
    """
    iq = np.ascontiguousarray(iq)
    key = (hashlib.blake2b(iq.view(np.uint8)).digest(), iq.dtype.str, iq.shape, nfft,
           mask_wideband)
    if key not in _last_spectrogram:
        _last_spectrogram.clear()
        _last_spectrogram[key] = _masked_spectrogram(iq, nfft, mask_wideband)
    P, med = _last_spectrogram[key]
    return P.copy(), med


def _masked_spectrogram(iq, nfft, mask_wideband):
    """Spectrogram and its median cell, with wideband cells scaled down if asked.

    The median is then taken over the cells left. Each flagged cell is divided by its
    local_level and multiplied by the noise mean, median / ln 2, so a Wi-Fi burst neither
    raises the floor nor offers the tile detector a region to pick, while a packet that
    stands over the Wi-Fi around it keeps that margin. Setting flagged cells to the noise
    mean, as before, lost a packet up to 15 dB over the Wi-Fi it sat in (NOTES.md,
    2026-12-08). A local level under the noise mean is taken as the noise mean, so a
    flagged cell is never raised.
    """
    P = spectrogram(iq, nfft)
    if not mask_wideband:
        return P, np.median(P)
    busy = wideband_cells(P)
    med = np.median(P[~busy])
    if busy.any():
        floor = med / np.log(2)
        P[busy] *= floor / np.maximum(local_level(P, busy=busy)[busy], floor)
    return P, med


def tile_statistic(iq, n_frames, n_bins, nfft=256, mask_wideband=False):
    """Peak over median of the spectrogram averaged over n_frames x n_bins tiles, in dB.

    A narrowband burst only raises the bins it occupies, so averaging over a tile about the
    size of one packet keeps its energy and drops the noise in the rest of the band. The
    tile slides one frame and one bin at a time; tiles do not wrap around the band edge.
    With mask_wideband, cells flagged by wideband_cells are left out first.
    """
    P, med = _spectrogram_and_floor(iq, nfft, mask_wideband)
    return _tile_db(P, med, n_frames, n_bins)


def _tile_db(P, med, n_frames, n_bins):
    if n_frames > P.shape[0] or n_bins > P.shape[1]:
        raise ValueError(f"tile {n_frames}x{n_bins} larger than spectrogram {P.shape}")
    return 10 * np.log10(_box_mean(P, n_frames, n_bins).max() / med)


# Tile sizes for tile_bank_statistic: 10 to 156 frames (0.13 to 2 ms) by doubling, and 1, 2
# or 4 bins (78 to 313 kHz). The 39 x 2 tile tuned to the simulated packet is one of them.
TILE_BANK = tuple((f, b) for f in (10, 20, 39, 78, 156) for b in (1, 2, 4))


def tile_bank_statistic(iq, tiles=TILE_BANK, nfft=256, mask_wideband=False):
    """tile_statistic for each (n_frames, n_bins) in tiles, from one spectrogram.

    Returns an array with one value in dB per tile. A burst gives the highest value over
    noise in the tile nearest its own shape, but the tiles' noise-only values differ (a
    small tile has a higher peak over the median), so the values are compared after each
    is set against its own threshold (bank_thresholds).
    """
    P, med = _spectrogram_and_floor(iq, nfft, mask_wideband)
    return np.array([_tile_db(P, med, f, b) for f, b in tiles])


def bank_thresholds(noise_stats, p_fa):
    """Per-tile thresholds for a tile bank, from tile_bank_statistic over noise captures.

    noise_stats is (n_captures, n_tiles). Every tile gets the same quantile q of its own
    noise-only values, and q is the lowest at which no more than p_fa of the captures have
    any tile over its threshold. The tiles overlap, so their exceedances are correlated and
    q lies between 1 - p_fa (all tiles alike) and 1 - p_fa / n_tiles (all independent).
    A capture is then detected when its largest margin, value minus threshold, is over 0,
    and the tile with that margin is the bank's estimate of the burst's shape.
    """
    noise_stats = np.asarray(noise_stats)
    n = len(noise_stats)
    if p_fa * n < 1:
        raise ValueError(f"{n} noise captures cannot set a false alarm rate of {p_fa:g}")

    def rate(q):
        thr = np.quantile(noise_stats, q, axis=0)
        return np.mean((noise_stats > thr).any(axis=1)), thr

    lo, hi = 1 - p_fa, 1 - p_fa / noise_stats.shape[1]
    if rate(lo)[0] <= p_fa:
        return rate(lo)[1]
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if rate(mid)[0] <= p_fa else (mid, hi)
    return rate(hi)[1]


# Limits for bank_detect. 16 bins (1.25 MHz) is the widest a strong Bluetooth packet came out
# in a trial run on seed 1; a control packet gave 12 or fewer. Wi-Fi inside the band is the
# mask's job. The limit is for a Wi-Fi channel the band edge cuts to a strip, and a strip
# under about 1.3 MHz gets past it to the band edge check (NOTES.md, 2026-12-28).
MAX_BINS = 16
# A hopping link leaves the winning tile's bins, so its quietest stretch there holds only
# noise and quiet_level comes out below 0: the lowest of many noisy stretches. In a trial run
# on seed 1 it was -0.04 at most on packets of 0.125 to 2 ms (2 ms at -20 dB), and a carrier
# detected at -25 dB was over 0 in 0.95 of captures (NOTES.md, 2026-12-04).
QUIET_MAX = 0.0


def bank_detect(iq, thresholds, max_bins, quiet_max, tiles=TILE_BANK, nfft=256, stats=None,
                span=16, edge_max=0.2):
    """Tile bank detector with the Wi-Fi mask and side, width, quiet and band edge checks.

    Returns the winning (n_frames, n_bins) tile, or None if nothing was detected. The
    capture is detected when some tile is over its threshold (bank_thresholds, from
    masked noise captures), the tile with the largest margin stays over it against the
    bins either side (side_tile_db), occupies max_bins bins or fewer within span bins of
    it (occupied_bins with the mask and the local floor), its bins go quiet somewhere
    else in the capture (quiet_level at or under quiet_max), and it does not run on to the
    band edge (edge_level at or under edge_max). stats, if given, is
    tile_bank_statistic(iq, tiles, nfft, mask_wideband=True), to save working it out
    again.

    span is 16 bins (1.25 MHz) each side, the reach of side_tile_db's ring and guard.
    Over the whole band, unmasked Wi-Fi bins far from a strong packet were counted with it
    (NOTES.md, 2026-12-07).

    edge_max sits between links and Bluetooth up to 9.5 MHz off centre, 0.17 at most but for
    Bluetooth at -15 dB (0.26), and strips of a Wi-Fi channel, 0.24 or more in 95 % of
    captures (seed 1 trial, NOTES.md, 2026-12-30).
    """
    if stats is None:
        stats = tile_bank_statistic(iq, tiles, nfft, mask_wideband=True)
    margin = np.asarray(stats) - thresholds
    if margin.max() <= 0:
        return None
    i = margin.argmax()
    win = tiles[i]
    if side_tile_db(iq, *win, nfft=nfft, mask_wideband=True) <= thresholds[i]:
        return None
    if occupied_bins(iq, *win, nfft=nfft, mask_wideband=True, local_floor=True,
                     span=span) > max_bins:
        return None
    if quiet_level(iq, *win, nfft=nfft, mask_wideband=True) > quiet_max:
        return None
    if edge_level(iq, *win, nfft=nfft, mask_wideband=True) > edge_max:
        return None
    return win


# A Hann window correlates the powers of adjacent bins by 4/9 and of bins two apart by 1/36,
# so a mean over many bins of noise has 1 + 2 (4/9 + 1/36) = 1.94 times the variance it
# would have over independent bins.
HANN_VAR_FACTOR = 1.94


def side_tile_db(iq, n_frames, n_bins, guard=4, ring=16, k_sigma=2.0, nfft=256,
                 mask_wideband=False):
    """tile_statistic of the strongest tile, against the bins either side if they are raised.

    The spectrogram is averaged over the frames of the strongest n_frames x n_bins tile.
    Each side of the tile, past guard bins, ring bins give a mean level, and the larger of
    the two is the side level (a side cut off by the band edge is left out). If the side
    level is more than k_sigma noise standard deviations over the capture's floor, the
    tile's mean is set against the side level instead of the floor, on the same scale as
    tile_statistic, so the same threshold applies.

    It is for a weak Wi-Fi channel that the mask does not flag, around -9 dB per cell. Over
    a long or wide tile that small rise lifts the noise enough to cross a threshold, but
    the bins either side carry it too, and against them the tile is only noise. A drone
    packet is 2 to 3 bins wide, so its sides hold noise unless another emitter is there,
    and a packet over weak Wi-Fi is measured against the Wi-Fi it sits on. The larger side
    rather than the mean of both is the greatest-of rule from radar CFAR: a tile at the
    edge of a Wi-Fi channel has Wi-Fi on one side only. The side level spreads by
    floor * sqrt(HANN_VAR_FACTOR / (ring * n_frames)), and in noise alone the larger side
    passes 2 sigma in about 5 % of captures. The background then rises by a few percent,
    which costs a link only near its threshold. Floor and mask_wideband are as in
    occupied_bins.
    """
    P, med = _spectrogram_and_floor(iq, nfft, mask_wideband)
    if 2 * (guard + ring) + n_bins > P.shape[1]:
        raise ValueError(f"no room for {ring} side bins past a guard of {guard} each side")
    f0, b0 = _peak_tile(P, n_frames, n_bins)
    s = P[f0:f0 + n_frames].mean(axis=0)
    floor = med / np.log(2)
    lo, hi = b0 - guard - ring, b0 + n_bins + guard
    sides = [s[lo:lo + ring]] if lo >= 0 else []
    sides += [s[hi:hi + ring]] if hi + ring <= len(s) else []
    side = max(x.mean() for x in sides)
    sigma = floor * np.sqrt(HANN_VAR_FACTOR / (ring * n_frames))
    background = side if side > floor + k_sigma * sigma else floor
    return float(10 * np.log10(s[b0:b0 + n_bins].mean() / (background * np.log(2))))


def _peak_tile(P, n_frames, n_bins):
    """First frame and first bin of the n_frames x n_bins tile with the highest mean."""
    if n_frames > P.shape[0] or n_bins > P.shape[1]:
        raise ValueError(f"tile {n_frames}x{n_bins} larger than spectrogram {P.shape}")
    t = _box_mean(P, n_frames, n_bins)
    return np.unravel_index(t.argmax(), t.shape)


def tile_position(iq, n_frames, n_bins, fs_hz, nfft=256, mask_wideband=False):
    """(start_s, freq_hz) of the strongest n_frames x n_bins tile.

    start_s counts from the start of the capture, and freq_hz is the tile's centre as an
    offset from the capture centre. It is good to about a bin, since the tile that wins
    may sit one off the packet.
    """
    f0, b0 = _peak_tile(_spectrogram_and_floor(iq, nfft, mask_wideband)[0], n_frames, n_bins)
    return float(f0 * nfft / fs_hz), float((b0 + (n_bins - 1) / 2 - nfft // 2) * fs_hz / nfft)


def occupied_bins(iq, n_frames, n_bins, nfft=256, k_sigma=3.0, drop_db=20.0,
                  mask_wideband=False, local_floor=False, span=None):
    """Number of spectrogram bins occupied during the strongest n_frames x n_bins tile.

    The spectrogram is averaged over the frames of the tile that tile_statistic would pick,
    giving one spectrum. A bin counts as occupied if it is more than k_sigma noise standard
    deviations above the floor and within drop_db of the strongest bin. The floor is the
    median cell over ln 2, since the median of exponentially distributed cell powers is ln 2
    times their mean; averaging n_frames independent frames leaves a standard deviation of
    floor / sqrt(n_frames). The drop_db limit keeps the window sidelobes and the skirts of a
    strong narrowband signal from counting as bandwidth.

    Bins are counted over the whole band, not only those next to the peak, so a second
    emitter on the air during the same frames adds its bins to the count. span limits the
    count to the tile's bins and span bins either side (cut at the band edges), so an
    emitter further off in frequency no longer counts; the floor is still taken over the
    whole band. An emitter wide enough to cover the tile covers most of that window too,
    so it still reads as wide. mask_wideband
    leaves out the cells flagged by wideband_cells, so a Wi-Fi burst only adds bins where
    it was too weak to be flagged. The floor estimate assumes more than half the cells hold
    only noise; a band that is busy most of the time raises it and hides the occupied bins.

    local_floor takes the floor from the median bin of the tile's own spectrum instead of
    the median cell of the capture. A Wi-Fi burst too weak for the mask (about -6 dB and
    under) then raises the floor along with its own bins, and they stop counting. The median
    of a mean of n_frames cells is close to the mean, so there is no ln 2 here. Without
    the mask it would let Wi-Fi through the width gate, since a burst that fills the tile's
    frames sets the floor itself.
    """
    P, med = _spectrogram_and_floor(iq, nfft, mask_wideband)
    f0, b0 = _peak_tile(P, n_frames, n_bins)
    s = P[f0:f0 + n_frames].mean(axis=0)
    floor = np.median(s) if local_floor else med / np.log(2)
    thr = max(floor * (1 + k_sigma / np.sqrt(n_frames)), s.max() * 10 ** (-drop_db / 10))
    if span is not None:
        s = s[max(b0 - span, 0):b0 + n_bins + span]
    return int(np.count_nonzero(s > thr))


def burst_frames(iq, n_frames, n_bins, window=256, nfft=256, mask_wideband=False):
    """Length in frames of the burst in the strongest n_frames x n_bins tile.

    The excess power over the floor in the tile's bins is summed over window frames
    centred on the tile, and divided by the tile's mean excess per frame. A burst that
    fills the tile and lies inside the window gives its own length; one longer than the
    window, or cut by the capture end, gives about the part inside. The sum is of power,
    not a count of frames over a threshold, so it holds at a per-cell SNR of 0 dB and below,
    where a frame by frame decision would not. Its noise is about the floor times
    sqrt(window / n_bins) over the tile's excess, so a burst near the detection threshold
    is measured to within a few tile lengths.

    A burst longer than the tile reads short at low SNR. The tile is the best of all the
    positions along the burst, so its mean sits above the burst's level by the luck of the
    noise (and of the symbols, for Wi-Fi). A continuous tone about 13 dB over the noise in
    its bins reads about 0.9 of the window; one the packet tile only just detects, about
    half. A burst as long as the tile has one position and no such bias.

    The window should be shorter than twice the time a hopping link takes to come back to
    the same channel, or its next packet in the tile's bins is counted as well. Floor and
    mask_wideband are as in occupied_bins.
    """
    P, med = _spectrogram_and_floor(iq, nfft, mask_wideband)
    f0, b0 = _peak_tile(P, n_frames, n_bins)
    excess = P[:, b0:b0 + n_bins].mean(axis=1) - med / np.log(2)
    mid = f0 + n_frames // 2
    lo, hi = max(mid - window // 2, 0), min(mid + window // 2, len(P))
    peak = excess[f0:f0 + n_frames].mean()
    return float(excess[lo:hi].sum() / peak)


def quiet_level(iq, n_frames, n_bins, guard=None, nfft=256, mask_wideband=False):
    """Level in the strongest tile's bins at their quietest, over the level in the tile.

    The excess power over the floor in the tile's bins is averaged over every stretch of
    n_frames // 2 frames that stays clear of the tile and of guard frames each side of it
    (n_frames // 4 by default). The lowest of these over the tile's own excess is
    returned. An emitter that stays on gives about its level over the tile's in every
    stretch, so 0.5 to 1 once it is clear of the noise. A hopping link leaves its channel,
    so some stretch holds only noise and the value is near 0, or below it, since it is the
    lowest of many noisy stretches.

    It is meant for tiles as long as a dwell, where burst_frames cannot tell a packet that
    fills its dwell from a carrier. The link cannot use the same channel in two dwells in
    a row, so after a dwell-long burst there is at least a dwell of noise in its bins, and
    a stretch of half a tile fits in it with the guard. The lowest stretch rather than the
    mean over the capture keeps a link that comes back to the channel later from reading
    like a carrier. The guard allows for the tile starting a little off the burst. Floor
    and mask_wideband are as in occupied_bins.
    """
    P, med = _spectrogram_and_floor(iq, nfft, mask_wideband)
    f0, b0 = _peak_tile(P, n_frames, n_bins)
    excess = P[:, b0:b0 + n_bins].mean(axis=1) - med / np.log(2)
    guard = n_frames // 4 if guard is None else guard
    n = max(n_frames // 2, 1)
    lows = [_moving_min_mean(x, n) for x in (excess[:max(f0 - guard, 0)],
                                              excess[f0 + n_frames + guard:])]
    lows = [v for v in lows if v is not None]
    if not lows:
        raise ValueError(f"no stretch of {n} frames outside the tile and its guard")
    return float(min(lows) / excess[f0:f0 + n_frames].mean())


def edge_level(iq, n_frames, n_bins, block=4, nfft=256, mask_wideband=False):
    """Lowest level between the strongest tile and a band edge, over the level in the tile.

    The spectrogram is averaged over the tile's frames, then over every block adjacent bins
    from the tile out to one band edge. The lowest of these means over the floor is divided
    by the tile's own excess, and the larger of the two sides is returned. A Wi-Fi channel
    that the edge cuts fills every bin up to it, so one side stays near the tile's level. A
    packet with its whole channel inside the capture has noise or its own skirts somewhere
    on both sides, which gives about 0.

    A tile that ends less than block bins from an edge gives 1. A packet centred less than
    about 0.4 MHz from the edge (at 78 kHz a bin) reads like a strip, since half a block or
    more is then its own.

    mask_wideband picks the tile and the floor as in occupied_bins. The levels themselves
    come from the spectrogram before masking, as the mask often takes part of a strong strip
    and would leave a gap between the tile and the edge.
    """
    P, med = _spectrogram_and_floor(iq, nfft, mask_wideband)
    f0, b0 = _peak_tile(P, n_frames, n_bins)
    floor = med / np.log(2)
    s = spectrogram(iq[f0 * nfft:(f0 + n_frames) * nfft], nfft).mean(axis=0) - floor
    lows = [_moving_min_mean(x, block) for x in (s[:b0 + n_bins], s[b0:])]
    tile = s[b0:b0 + n_bins].mean()
    return float(max(1.0 if v is None else v / tile for v in lows))


def _moving_min_mean(x, n):
    """Lowest mean of x over n consecutive values, or None if x is shorter than n."""
    if len(x) < n:
        return None
    c = np.concatenate([[0.0], np.cumsum(x)])
    return (c[n:] - c[:-n]).min() / n
