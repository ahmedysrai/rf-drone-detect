"""Telling a drone control link from Bluetooth, on a capture bank_detect has found."""
from rfdrone.features import core_fraction, slot_lock
from rfdrone.links import BT_BR

LINK = "link"
BLUETOOTH = "bluetooth"


def classify_emitter(iq, n_frames, n_bins, fs_hz, slot_s=BT_BR["slot_s"], core_cut=0.85,
                     lock_cut=0.7, min_starts=3):
    """LINK or BLUETOOTH for the emitter in the n_frames x n_bins tile bank_detect picked.

    Bluetooth needs both features to say so: a core fraction under core_cut (power spread
    over about 1 MHz of GFSK rather than a narrow FSK packet) and burst starts that sit on
    its slot grid, a slot lock of lock_cut or more. Either one alone misreads a link in the
    variants of experiments/link_features.py: a 500 kbaud link is as wide as Bluetooth,
    and a link whose dwell is 4 slots locks to the grid as well as Bluetooth does.

    With fewer than min_starts burst starts the slot lock is left out and core fraction
    decides alone. Two starts give a lock of |cos(half their phase gap)|, which is 0.7 or
    more for half of all pairs of random starts, so two say little; with three random
    starts it is about 0.27, with four 0.15. A 10 ms capture gives a median of only 3 or
    4 Bluetooth starts (NOTES.md, 2026-12-11), so a higher min_starts would leave most
    Bluetooth captures to core fraction alone.

    The cuts come from the 2026-12-10 and 2026-12-11 tables: core fraction 0.85 sits
    between the 95th percentile of Bluetooth and the 5th of the 100 and 250 kbaud links
    from -10 dB up, and slot lock 0.7 above the 95th percentile of every link whose dwell
    is not a whole number of slots (0.52).
    """
    if not 0 < lock_cut <= 1:
        raise ValueError(f"lock_cut {lock_cut:g} is outside (0, 1]")
    if core_fraction(iq, n_frames, n_bins) >= core_cut:
        return LINK
    lock, starts = slot_lock(iq, n_frames, n_bins, slot_s, fs_hz)
    if starts < min_starts:
        return BLUETOOTH
    return BLUETOOTH if lock >= lock_cut else LINK
