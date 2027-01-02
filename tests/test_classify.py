import numpy as np
import pytest

from rfdrone.classify import BLUETOOTH, LINK, classify_emitter
from rfdrone.features import slot_lock, two_networks
from rfdrone.links import BT_BR, BT_CHANNELS_HZ, bluetooth_br, fhss_control
from rfdrone.noise import complex_noise

FS_HZ = 20e6
DURATION_S = 10e-3
N = 200_000
# the drone link of experiments/detection_curves.py
LINK_KW = {"channels_hz": np.arange(-8, 9) * 1e6, "dwell_s": 2e-3, "packet_s": 0.5e-3,
           "sym_rate_hz": 250e3, "dev_hz": 50e3}
BT_KW = {**BT_BR, "channels_hz": BT_CHANNELS_HZ - 2441e6, "slot_use": 1.0}


@pytest.fixture
def rng():
    return np.random.default_rng(3)


def link(rng, **kw):
    return fhss_control(FS_HZ, DURATION_S, rng=rng, **{**LINK_KW, **kw})[0] \
        + complex_noise(N, 0.1, rng)


def bluetooth(rng):
    # draw until the capture holds at least four packets, so slot lock has starts to use
    while True:
        x, hops = bluetooth_br(FS_HZ, DURATION_S, rng=rng, **BT_KW)
        if len(hops) >= 4:
            return x + complex_noise(N, 0.1, rng)


def test_narrow_link_is_a_link(rng):
    assert classify_emitter(link(rng), 39, 2, FS_HZ) == LINK


def test_bluetooth_is_bluetooth(rng):
    assert classify_emitter(bluetooth(rng), 20, 4, FS_HZ) == BLUETOOTH


def test_wide_link_off_the_grid_is_a_link(rng):
    # core fraction alone calls a 500 kbaud link Bluetooth (about 0.77)
    x = link(rng, sym_rate_hz=500e3, dev_hz=100e3)
    assert classify_emitter(x, 39, 2, FS_HZ, lock_cut=1.0) == LINK
    assert classify_emitter(x, 39, 2, FS_HZ) == LINK


def test_link_on_the_grid_is_still_a_link(rng):
    # a 2.5 ms dwell is 4 slots, so it locks like Bluetooth; core fraction keeps it a link
    x = link(rng, dwell_s=2.5e-3)
    assert slot_lock(x, 39, 2, BT_BR["slot_s"], FS_HZ)[0] > 0.9
    assert classify_emitter(x, 39, 2, FS_HZ) == LINK


def test_too_few_starts_leaves_it_to_core_fraction(rng):
    x = link(rng, sym_rate_hz=500e3, dev_hz=100e3)
    assert classify_emitter(x, 39, 2, FS_HZ, min_starts=99) == BLUETOOTH
    assert classify_emitter(link(rng), 39, 2, FS_HZ, min_starts=99) == LINK


def test_lock_cut_must_be_a_vector_length(rng):
    with pytest.raises(ValueError):
        classify_emitter(link(rng), 39, 2, FS_HZ, lock_cut=0.0)


def test_wide_link_hopping_on_the_grid_is_a_link(rng):
    # 400 kbaud, 1.25 ms dwell: as wide as Bluetooth and two slots per hop, so core
    # fraction and slot lock both say Bluetooth; 0.5 ms packets every two slots fit no
    # Bluetooth packet type
    x = link(rng, sym_rate_hz=400e3, dev_hz=80e3, dwell_s=1.25e-3)
    assert classify_emitter(x, 39, 2, FS_HZ, misfit_cut=1.01) == BLUETOOTH
    assert classify_emitter(x, 39, 2, FS_HZ) == LINK


def test_too_few_pairs_leaves_misfit_out(rng):
    x = link(rng, sym_rate_hz=400e3, dev_hz=80e3, dwell_s=1.25e-3)
    assert classify_emitter(x, 39, 2, FS_HZ, min_pairs=99) == BLUETOOTH


def test_two_bluetooth_networks_are_bluetooth(rng):
    # the second network's slots start 312.5 us after the first one's
    kw = {**BT_KW, "channels_hz": np.arange(-9, 10) * 1e6, "slot_use": 0.25}
    x = sum(bluetooth_br(FS_HZ, DURATION_S + 1e-3, rng=rng, **kw)[0][s:s + N]
            for s in (0, 6_250)) + complex_noise(N, 0.1, rng)
    assert classify_emitter(x, 20, 4, FS_HZ, grid_cut=1.01) == LINK
    assert classify_emitter(x, 20, 4, FS_HZ) == BLUETOOTH


def test_starts_from_a_longer_context_settle_a_slow_wide_link(rng):
    kw = {**LINK_KW, "sym_rate_hz": 500e3, "dev_hz": 100e3, "dwell_s": 4e-3, "packet_s": 1e-3}
    x = fhss_control(FS_HZ, 3 * DURATION_S, rng=rng, **kw)[0] + complex_noise(3 * N, 0.1, rng)
    assert classify_emitter(x[N:2 * N], 78, 2, FS_HZ) == BLUETOOTH
    assert classify_emitter(x[N:2 * N], 78, 2, FS_HZ, context=x) == LINK


def test_two_networks_in_the_capture_count_when_the_context_hides_them(rng):
    # four clocks a quarter of a slot apart in the context, two of them in the capture
    kw = {**BT_KW, "channels_hz": np.arange(-9, 10) * 1e6, "slot_use": 0.25}
    x, y = (sum(bluetooth_br(FS_HZ, DURATION_S + 1e-3, rng=rng, **kw)[0][s:s + N]
                for s in shifts) + complex_noise(N, 0.1, rng)
            for shifts in ((0, 6_250), (3_125, 9_375)))
    context = np.concatenate([x, y])
    assert not two_networks(context, 20, 4, FS_HZ)
    assert classify_emitter(x, 20, 4, FS_HZ, context=context) == BLUETOOTH
