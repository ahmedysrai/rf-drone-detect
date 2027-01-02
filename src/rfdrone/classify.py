"""Telling a drone control link from Bluetooth, on a capture bank_detect has found."""
from rfdrone.features import core_fraction, slot_lock, slot_misfit, two_networks
from rfdrone.links import BT_BR

LINK = "link"
BLUETOOTH = "bluetooth"


def classify_emitter(iq, n_frames, n_bins, fs_hz, slot_s=BT_BR["slot_s"], core_cut=0.85,
                     lock_cut=0.7, min_starts=3, misfit_cut=0.5, min_pairs=2,
                     grid_cut=0.95, context=None):
    """LINK or BLUETOOTH for the emitter in the n_frames x n_bins tile bank_detect picked.

    Bluetooth needs both features to say so: a core fraction under core_cut (power spread
    over about 1 MHz of GFSK rather than a narrow FSK packet) and burst starts that sit on
    its slot grid, a slot lock of lock_cut or more. Either one alone misreads a link in the
    variants of experiments/link_features.py: a 500 kbaud link is as wide as Bluetooth,
    and a link whose dwell is 4 slots locks to the grid as well as Bluetooth does.

    A third check can only turn Bluetooth into a link: when the share of burst pairs that
    slot_misfit finds no Bluetooth packet timing could give is misfit_cut or more, over at
    least min_pairs pairs, it is a link. That catches a link about as wide as Bluetooth
    that hops on its slot grid with packets too long for the slots between them, the
    400 kbaud, 1.25 ms link of experiments/classify_links.py. A link whose packets and
    gaps fit some Bluetooth packet type gets nothing from it. With one pair the share is
    0 or 1, so one misread burst would decide. Bluetooth's 95th percentile was 0.34 at
    -15 dB in a 40-capture trial on seed 1 (NOTES.md, 2026-12-13).

    Before the misfit or the slot lock turns a wide emitter into a link, two_networks looks
    for two Bluetooth networks on separate slot clocks, which fail both. If the starts fall
    on two grids with a pooled lock of grid_cut or more, and are not evenly spaced as a
    link's hops are, it is Bluetooth. A grid_cut over 1 leaves this check out.

    context is a longer stretch of the recording with iq in it. With it the slot lock and
    the misfit are measured there, over more burst starts than iq holds, and two_networks
    looks at both, as five weak starts agree more often than fifteen. The core fraction
    still comes from iq, so it belongs to the emitter bank_detect found.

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
    stretches = [iq] if context is None else [context, iq]
    misfit, pairs = slot_misfit(stretches[0], n_frames, n_bins, fs_hz, slot_s)
    lock, starts = slot_lock(stretches[0], n_frames, n_bins, slot_s, fs_hz)
    fits = pairs < min_pairs or misfit < misfit_cut
    if fits and (starts < min_starts or lock >= lock_cut):
        return BLUETOOTH
    if any(two_networks(x, n_frames, n_bins, fs_hz, slot_s, grid_cut) for x in stretches):
        return BLUETOOTH
    return LINK
