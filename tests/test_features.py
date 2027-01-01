import numpy as np
import pytest

from rfdrone.features import core_fraction, slot_lock, slot_misfit, two_networks
from rfdrone.links import BT_BR, BT_CHANNELS_HZ, bluetooth_br, fhss_control
from rfdrone.noise import complex_noise

FS_HZ = 20e6
N = 200_000  # 10 ms


@pytest.fixture
def rng():
    return np.random.default_rng(3)


def tone(f_hz, start, stop, amp=1.0):
    x = np.zeros(N, dtype=complex)
    k = np.arange(start, stop)
    x[start:stop] = amp * np.exp(2j * np.pi * f_hz * k / FS_HZ)
    return x


def test_tone_on_a_bin_centre_is_all_core(rng):
    # bin 160 of 256 is +2.5 MHz; a Hann window puts the tone in bins 159 to 161
    x = tone(2.5e6, 50_000, 60_000) + complex_noise(N, 1e-3, rng)
    assert core_fraction(x, 39, 2) == pytest.approx(1.0, abs=0.01)


def test_floor_is_taken_off(rng):
    # tone about 10 dB over the noise in its bin; without the floor taken off, the 17 bins
    # of noise would add about as much as the tone itself to the half-window (0.81 to 1.13
    # over seeds 0 to 99 with it taken off)
    x = tone(2.5e6, 50_000, 60_000) + complex_noise(N, 17.0, rng)
    assert core_fraction(x, 39, 2) == pytest.approx(1.0, abs=0.25)


def test_tone_between_two_bins_keeps_most_of_it(rng):
    x = tone(2.5e6 + 39.0625e3, 50_000, 60_000) + complex_noise(N, 1e-3, rng)
    assert 0.85 < core_fraction(x, 39, 2) < 0.99


def test_flat_band_spreads_it(rng):
    # random values on bins 152 to 168 (+1.9 to +3.1 MHz), one frame at a time. The peak
    # bin lands anywhere in the band, so the core holds 3/17 to 3/9 of the half-window
    spec = np.zeros((40, 256), dtype=complex)
    spec[:, 152:169] = complex_noise((40, 17), 1.0, rng)
    x = complex_noise(N, 1e-4, rng)
    x[256 * 200:256 * 240] += np.fft.ifft(np.fft.ifftshift(spec, axes=1), axis=1).ravel()
    assert 0.1 < core_fraction(x, 39, 2) < 0.4


def test_peak_near_the_band_edge_wraps(rng):
    # bin 255 is the top bin: the half-window wraps to the bottom of the band
    x = tone(10e6 - FS_HZ / 256, 50_000, 60_000) + complex_noise(N, 1e-3, rng)
    assert core_fraction(x, 39, 2) == pytest.approx(1.0, abs=0.01)


def test_emitter_outside_the_half_window_is_left_out(rng):
    # a weaker tone 1 MHz (12.8 bins) away, on at the same time, is outside the 8 bins
    x = tone(2.5e6, 50_000, 60_000) + tone(3.5e6, 50_000, 60_000, amp=0.7) \
        + complex_noise(N, 1e-3, rng)
    assert core_fraction(x, 39, 2) == pytest.approx(1.0, abs=0.01)


def test_bluetooth_is_wider_than_the_control_link(rng):
    link, _ = fhss_control(FS_HZ, 10e-3, np.arange(-8, 9) * 1e6, 2e-3, 0.5e-3, 250e3, 50e3,
                           rng=rng)
    bt, _ = bluetooth_br(FS_HZ, 10e-3, np.arange(-9, 10) * 1e6, 1.0, rng=rng, **BT_BR)
    noise = complex_noise(N, 0.01, rng)
    assert core_fraction(link + noise, 39, 2) > 0.9
    assert core_fraction(bt + noise, 20, 2) < 0.8


def test_rejects_a_core_as_wide_as_the_window():
    with pytest.raises(ValueError):
        core_fraction(np.zeros(N, dtype=complex), 39, 2, core=8, half=8)


SLOT_S = 625e-6
LINK = {"channels_hz": np.arange(-8, 9) * 1e6, "packet_s": 0.5e-3, "sym_rate_hz": 250e3,
        "dev_hz": 50e3}


def bursts(starts, f_hz=2.5e6, length=7_000, noise=1e-2, rng=None):
    x = complex_noise(N, noise, rng)
    for s in starts:
        x += tone(f_hz, s, s + length)
    return x


def test_bursts_on_the_slot_grid_lock(rng):
    # starts 1, 2, 4 and 7 slots in (12_500 samples a slot), same channel, gaps between
    x = bursts([12_500, 25_000, 50_000, 87_500], length=4_000, rng=rng)
    lock, n = slot_lock(x, 10, 2, SLOT_S, FS_HZ)
    assert n == 4
    assert lock > 0.99


def test_bursts_off_the_grid_do_not(rng):
    # quarter slots apart: phases 0, 90, 180 and 270 degrees cancel
    x = bursts([12_500, 28_125, 43_750, 59_375], length=2_000, rng=rng)
    lock, n = slot_lock(x, 10, 2, SLOT_S, FS_HZ)
    assert n == 4
    assert lock < 0.05


def test_burst_cut_by_the_capture_start_is_left_out(rng):
    # the first burst starts before the capture, so its start says nothing about the grid
    x = bursts([0, 12_500 + 3_000, 37_500 + 3_000, 62_500 + 3_000], rng=rng)
    lock, n = slot_lock(x, 39, 2, SLOT_S, FS_HZ)
    assert n == 3
    assert lock > 0.99


def test_bursts_in_different_channels_count_once_each(rng):
    # one burst on a channel 2 bins wide is one patch however many tiles it lights
    x = complex_noise(N, 1e-2, rng)
    for s, f in [(12_500, -3e6), (25_000, 1e6), (37_500, 4e6)]:
        x += tone(f + 39.0625e3, s, s + 7_000)
    lock, n = slot_lock(x, 39, 2, SLOT_S, FS_HZ)
    assert n == 3
    assert lock > 0.99


def test_bluetooth_locks_and_the_drone_link_does_not(rng):
    bt = bluetooth_br(FS_HZ, 10e-3, np.arange(-9, 10) * 1e6, 1.0, rng=rng, **BT_BR)[0]
    lock_bt, n_bt = slot_lock(bt + complex_noise(N, 1.0, rng), 20, 2, SLOT_S, FS_HZ)
    # a 2 ms dwell is 3.2 slots, so the four starts after the first sit 0.2 slot apart
    link = fhss_control(FS_HZ, 10e-3, dwell_s=2e-3, rng=rng, **LINK)[0]
    lock_link, n_link = slot_lock(link + complex_noise(N, 1.0, rng), 39, 2, SLOT_S, FS_HZ)
    assert n_bt >= 10 and lock_bt > 0.95
    assert n_link == 4 and lock_link < 0.35


def test_dwell_of_whole_slots_locks_too(rng):
    # 2.5 ms is 4 slots: the feature sees the grid, not which protocol made it
    link = fhss_control(FS_HZ, 10e-3, dwell_s=2.5e-3, rng=rng, **LINK)[0]
    lock, n = slot_lock(link + complex_noise(N, 1.0, rng), 39, 2, SLOT_S, FS_HZ)
    assert n == 3 and lock > 0.95


def test_one_start_gives_nan(rng):
    lock, n = slot_lock(bursts([30_000], rng=rng), 39, 2, SLOT_S, FS_HZ)
    assert n == 1 and np.isnan(lock)


def test_slot_must_be_positive(rng):
    with pytest.raises(ValueError):
        slot_lock(complex_noise(N, 1.0, rng), 39, 2, 0.0, FS_HZ)


def test_short_runs_near_the_threshold_are_dropped():
    # five bursts about 4 dB over the noise in their bin, tile 10 x 1: noise lifts tiles
    # around the threshold for a frame or two and would add starts. Mean count over these
    # ten seeds is 6.8 with the quarter-tile minimum run and 11.9 without it
    counts = []
    for seed in range(10):
        x = bursts([12_500, 37_500, 62_500, 87_500, 112_500], length=4_000, noise=100.0,
                   rng=np.random.default_rng(seed))
        counts.append(slot_lock(x, 10, 1, SLOT_S, FS_HZ)[1])
    assert np.mean(counts) < 9


def hopping_bursts(starts, length, freqs, amp=1.0):
    # tones of `length` samples hopping over `freqs`, one per start
    x = np.zeros(N, dtype=complex)
    for i, s in enumerate(starts):
        x += tone(freqs[i % len(freqs)], s, min(s + length, N), amp)
    return x


HOPS = [-6e6, 2e6, -1e6, 5e6, -4e6, 7e6, 0.5e6, -7.5e6]


def test_bluetooth_traffic_fits(rng):
    x, _ = bluetooth_br(FS_HZ, 10e-3, BT_CHANNELS_HZ[30:50] - 2441e6, rng=rng,
                        **{**BT_BR, "slot_use": 1.0})
    share, pairs = slot_misfit(x + complex_noise(N, 1e-2, rng), 20, 2, FS_HZ)
    assert pairs >= 2
    assert share == 0


def test_long_packets_two_slots_apart_do_not_fit(rng):
    # 0.5 ms every 1.25 ms: too long for one slot, too close for three
    x = hopping_bursts(range(5_000, N - 10_000, 25_000), 10_000, HOPS) + complex_noise(N, 1e-2, rng)
    share, pairs = slot_misfit(x, 39, 2, FS_HZ)
    assert pairs >= 5
    assert share == 1


def test_long_packets_three_slots_apart_fit(rng):
    # the same packets every 2 ms, which a three-slot packet allows
    x = hopping_bursts(range(5_000, N - 10_000, 40_000), 10_000, HOPS) + complex_noise(N, 1e-2, rng)
    assert slot_misfit(x, 39, 2, FS_HZ)[0] == 0


def test_one_slot_packets_closer_than_a_slot_do_not_fit(rng):
    # 300 us packets: one slot each, 500 us apart is too close, 625 us is not
    close = hopping_bursts(range(5_000, N - 10_000, 10_000), 6_000, HOPS)
    apart = hopping_bursts(range(5_000, N - 10_000, 12_500), 6_000, HOPS)
    assert slot_misfit(close + complex_noise(N, 1e-2, rng), 20, 2, FS_HZ)[0] == 1
    assert slot_misfit(apart + complex_noise(N, 1e-2, rng), 20, 2, FS_HZ)[0] == 0


def test_burst_is_measured_over_the_whole_patch(rng):
    # 0.5 ms packets two slots apart that step up one bin halfway through: either bin alone
    # holds a 250 us burst, which one slot allows, so only both together show the misfit
    bin_hz = FS_HZ / 256
    x = complex_noise(N, 1e-2, rng)
    for i, s in enumerate(range(5_000, N - 10_000, 25_000)):
        f_hz = HOPS[i % len(HOPS)]
        x += tone(f_hz, s, s + 5_000) + tone(f_hz + bin_hz, s + 5_000, s + 10_000)
    share, pairs = slot_misfit(x, 39, 1, FS_HZ)
    assert pairs >= 5
    assert share == 1


def test_one_packet_split_over_two_patches_counts_once(rng):
    # each 300 us packet shows in two channels 6 MHz apart, as two patches at the same time
    starts = range(5_000, N - 10_000, 12_500)
    x = hopping_bursts(starts, 6_000, [-3e6]) + hopping_bursts(starts, 6_000, [3e6])
    share, pairs = slot_misfit(x + complex_noise(N, 1e-2, rng), 20, 2, FS_HZ)
    assert pairs == len(starts) - 1
    assert share == 0


def test_burst_longer_than_five_slots_never_fits(rng):
    # 3.5 ms, longer than a DH5 packet, with plenty of time before the next
    x = hopping_bursts([5_000, 120_000], 70_000, HOPS) + complex_noise(N, 1e-2, rng)
    assert slot_misfit(x, 156, 4, FS_HZ) == (1.0, 1)


def test_tile_longer_than_the_packet_does_not_stretch_it(rng):
    # 366 us packets every slot, read with a 39 frame (499 us) tile
    x = hopping_bursts(range(5_000, N - 10_000, 12_500), 7_320, HOPS) + complex_noise(N, 1e-2, rng)
    share, pairs = slot_misfit(x, 39, 2, FS_HZ)
    assert pairs >= 10
    assert share == 0


def test_burst_level_comes_from_the_packet_not_the_tile(rng):
    # 340 us packets two slots apart read with a 98 frame (1.25 ms) tile: the tile's mean
    # is about a quarter of the packet's level, and half of that stretched them past 366 us
    x = hopping_bursts(range(5_000, N - 10_000, 25_000), 6_800, HOPS) + complex_noise(N, 1e-2, rng)
    share, pairs = slot_misfit(x, 98, 2, FS_HZ)
    assert pairs >= 5
    assert share == 0


def test_bursts_cut_by_the_capture_ends_are_left_out(rng):
    # first burst starts at sample 0 and last runs past the end: only the middle two count
    x = hopping_bursts([0, 50_000, 100_000, 195_000], 10_000, HOPS) + complex_noise(N, 1e-2, rng)
    assert slot_misfit(x, 39, 2, FS_HZ)[1] == 1


def test_one_burst_gives_nan(rng):
    x = hopping_bursts([50_000], 10_000, HOPS) + complex_noise(N, 1e-2, rng)
    share, pairs = slot_misfit(x, 39, 2, FS_HZ)
    assert pairs == 0 and np.isnan(share)


def test_misfit_rejects_bad_arguments(rng):
    x = complex_noise(N, 1.0, rng)
    with pytest.raises(ValueError):
        slot_misfit(x, 39, 2, FS_HZ, smooth=0)


# two networks with clocks half a slot apart: each packet of the second starts 312.5 us after
# one of the first, too soon for a single network
NET_A = [5_000, 42_500, 92_500, 155_000]
NET_B = [s + 6_250 for s in NET_A]


def test_two_slot_clocks_are_two_networks(rng):
    x = hopping_bursts(sorted(NET_A + NET_B), 4_000, HOPS) + complex_noise(N, 1e-2, rng)
    assert slot_lock(x, 10, 2, SLOT_S, FS_HZ)[0] < 0.3
    assert two_networks(x, 10, 2, FS_HZ)


def test_starts_off_any_grid_are_not_two_networks(rng):
    # phases a fifth of a slot apart all round the circle, at uneven gaps
    starts = [5_000, 32_500, 72_500, 100_000, 140_000]
    x = hopping_bursts(starts, 6_000, HOPS) + complex_noise(N, 1e-2, rng)
    assert not two_networks(x, 20, 2, FS_HZ)
    assert two_networks(x, 20, 2, FS_HZ, grid_cut=0.5)


@pytest.mark.parametrize("missing", [None, 2])
def test_even_hops_of_two_and_a_half_slots_are_one_link(rng, missing):
    # every other hop falls on the same grid, so only the even spacing says it is a link
    starts = [s for i, s in enumerate(range(5_000, N - 10_000, 31_250)) if i != missing]
    x = hopping_bursts(starts, 6_000, HOPS) + complex_noise(N, 1e-2, rng)
    assert len(starts) >= 5
    assert not two_networks(x, 20, 2, FS_HZ)
    assert two_networks(x, 20, 2, FS_HZ, hop_tol=-1)


def test_packets_too_long_for_their_own_grid_are_not_two_networks(rng):
    # 0.5 ms packets, longer than one slot allows, two slots apart inside each group
    starts = [5_000, 30_000, 55_000, 86_250, 111_250, 136_250]
    x = hopping_bursts(starts, 10_000, HOPS) + complex_noise(N, 1e-2, rng)
    assert not two_networks(x, 39, 2, FS_HZ)
    assert two_networks(x, 39, 2, FS_HZ, misfit_cut=1.01)


def test_four_starts_are_too_few_for_two_networks(rng):
    x = hopping_bursts(sorted(NET_A[:2] + NET_B[:2]), 6_000, HOPS) + complex_noise(N, 1e-2, rng)
    assert not two_networks(x, 20, 2, FS_HZ)
    assert two_networks(x, 20, 2, FS_HZ, min_starts=4)
