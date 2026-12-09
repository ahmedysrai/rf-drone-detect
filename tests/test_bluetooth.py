import numpy as np
import pytest

from rfdrone.links import BT_BR, BT_CHANNELS_HZ, bluetooth_br

FS_HZ = 20e6
# capture tuned to 2441 MHz: channels 2432 to 2450 MHz fit, 19 of the 79
CHANNELS_HZ = BT_CHANNELS_HZ - 2441e6
N_SLOT = round(625e-6 * FS_HZ)
N_PKT = round(366e-6 * FS_HZ)


def make(duration_s=200e-3, slot_use=1.0, rng=1):
    return bluetooth_br(FS_HZ, duration_s, CHANNELS_HZ, slot_use, rng=rng, **BT_BR)


def packet_mask(n, hops):
    on = np.zeros(n, dtype=bool)
    for start, _ in hops:
        on[int(start):int(start) + N_PKT] = True
    return on


def test_only_channels_inside_the_capture_on_slot_boundaries():
    _, hops = make()
    assert set(hops[:, 1]) <= set(np.arange(-9, 10) * 1e6)
    assert np.all(hops[:, 0] % N_SLOT == 0)
    # 320 slots, each in the capture with probability 19/79: mean 77, sd about 7.6
    assert 50 < len(hops) < 105


def test_slot_use_thins_the_packets():
    _, full = make(duration_s=1.0)
    _, quarter = make(duration_s=1.0, slot_use=0.25)
    assert len(quarter) / len(full) == pytest.approx(0.25, abs=0.06)
    _, none = make(slot_use=0.0)
    assert none.shape == (0, 2)


def test_unit_power_during_packets_and_silence_between():
    iq, hops = make()
    on = packet_mask(len(iq), hops)
    np.testing.assert_allclose(np.abs(iq[on]), 1.0, rtol=1e-12)
    assert not np.any(iq[~on])


def test_gfsk_deviation_and_smooth_transitions():
    iq, hops = make(duration_s=20e-3)
    for start, ch in hops:
        seg = iq[int(start):int(start) + N_PKT]
        f_hz = np.angle(seg[1:] * np.conj(seg[:-1])) * FS_HZ / (2 * np.pi) - ch
        # h = 0.32 at 1 Msym/s is 160 kHz, reached on runs of equal bits
        assert np.abs(f_hz).max() == pytest.approx(160e3, rel=1e-3)
        # unshaped FSK would jump 320 kHz between two samples at a bit change
        assert np.abs(np.diff(f_hz)).max() < 40e3


def test_packet_power_stays_in_its_1_mhz_channel():
    iq, hops = make(duration_s=50e-3)
    f = np.fft.fftfreq(N_PKT, 1 / FS_HZ)
    inside = total = 0.0
    for start, ch in hops:
        p = np.abs(np.fft.fft(iq[int(start):int(start) + N_PKT])) ** 2
        inside += p[np.abs(f - ch) < 0.5e6].sum()
        total += p.sum()
    assert inside / total > 0.99


def test_rejects_bad_parameters():
    with pytest.raises(ValueError, match="longer than slot"):
        bluetooth_br(FS_HZ, 1e-3, CHANNELS_HZ, 1.0, **{**BT_BR, "packet_s": 1e-3})
    with pytest.raises(ValueError, match="probability"):
        bluetooth_br(FS_HZ, 1e-3, CHANNELS_HZ, 1.5, **BT_BR)
