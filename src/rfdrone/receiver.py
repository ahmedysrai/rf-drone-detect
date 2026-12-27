"""The whole chain on one array capture: a bearing and a label for each emitter."""
from rfdrone.array import cell_snapshots, count_sources, music_bearings, split_emitters
from rfdrone.classify import classify_emitter
from rfdrone.detect import bank_detect

NFFT = 256
HOP = 64


def label_emitters(x, spacing_m, fc_hz, fs_hz, thresholds, max_bins, quiet_max):
    """(bearing_deg, label) for each emitter in the (n_elements, n_samples) capture x.

    The bearings come from every strong cell in the capture (cell_snapshots, count_sources,
    music_bearings). The capture is then split into one per bearing with the other
    emitters nulled (split_emitters), and each goes through bank_detect and
    classify_emitter as if it came from a single antenna. thresholds, max_bins and
    quiet_max are bank_detect's; it compares a tile with the median cell of the same
    capture, so thresholds set on one element hold for the split captures, whose noise is
    white at another level.

    label is LINK, BLUETOOTH, or None where the detector finds no narrow hopping emitter at
    that bearing: Wi-Fi, a carrier, a false bearing, or a hopping emitter that one of its
    checks turned down. The list is ascending in bearing, and empty when too few cells
    stand out to count emitters.
    """
    cells, _ = cell_snapshots(x, NFFT, HOP)
    overlap = NFFT // HOP
    if cells.shape[1] < overlap * cells.shape[0]:
        return []
    n = count_sources(cells, overlap)
    if n == 0:
        return []
    bearings = music_bearings(cells, spacing_m, fc_hz, n)
    found = []
    for bearing, iq in zip(bearings, split_emitters(x, spacing_m, fc_hz, bearings),
                           strict=True):
        tile = bank_detect(iq, thresholds, max_bins, quiet_max)
        found.append((float(bearing), classify_emitter(iq, *tile, fs_hz) if tile else None))
    return found
