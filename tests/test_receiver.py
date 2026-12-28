import numpy as np
import pytest

from rfdrone.array import C_M_S, ula_snapshots
from rfdrone.classify import BLUETOOTH, LINK
from rfdrone.detect import bank_thresholds, tile_bank_statistic
from rfdrone.links import (
    BT_BR,
    BT_CHANNELS_HZ,
    WIFI_20MHZ,
    bluetooth_br,
    fhss_control,
    ofdm_bursts,
)
from rfdrone.noise import complex_noise
from rfdrone.receiver import label_emitters

FS_HZ = 20e6
DURATION_S = 10e-3
FC_HZ = 2.441e9
HALF_WAVE_M = C_M_S / FC_HZ / 2
LINK_KW = {"channels_hz": np.arange(-8, 9) * 1e6, "dwell_s": 2e-3, "packet_s": 0.5e-3,
           "sym_rate_hz": 250e3, "dev_hz": 50e3}
BT_KW = {**BT_BR, "channels_hz": BT_CHANNELS_HZ - 2441e6, "slot_use": 1.0}


@pytest.fixture(scope="module")
def bank_thr():
    rng = np.random.default_rng(30)
    h0 = [tile_bank_statistic(complex_noise(200_000, 1.0, rng), mask_wideband=True)
          for _ in range(40)]
    return bank_thresholds(h0, 0.05)


def on_array(iq, bearing_deg, snr_db):
    return ula_snapshots(10 ** (snr_db / 20) * iq, 4, HALF_WAVE_M, FC_HZ, bearing_deg,
                         noise_power=0.0)


def noise(rng):
    return complex_noise(800_000, 1.0, rng).reshape(4, -1)


def labels(x, thr):
    return label_emitters(x, HALF_WAVE_M, FC_HZ, FS_HZ, thr, max_bins=16, quiet_max=0.0)


@pytest.mark.parametrize("link_deg, bt_deg", [(-20.0, 15.0), (15.0, -20.0)])
def test_link_and_bluetooth_each_get_their_own_label(bank_thr, link_deg, bt_deg):
    rng = np.random.default_rng(31)
    x = noise(rng)
    x += on_array(fhss_control(FS_HZ, DURATION_S, rng=rng, **LINK_KW)[0], link_deg, -10)
    x += on_array(bluetooth_br(FS_HZ, DURATION_S, rng=rng, **BT_KW)[0], bt_deg, -10)
    found = sorted(labels(x, bank_thr), key=lambda f: f[1])
    assert [label for _, label in found] == [BLUETOOTH, LINK]
    assert [b for b, _ in found] == pytest.approx([bt_deg, link_deg], abs=1.0)


def test_strong_bluetooth_is_labelled(bank_thr):
    # at 0 dB its skirts clear the floor over 11 to 16 bins, 13 in the median capture
    rng = np.random.default_rng(34)
    for _ in range(3):
        x = noise(rng)
        x += on_array(bluetooth_br(FS_HZ, DURATION_S, rng=rng, **BT_KW)[0], 10.0, 0)
        (bearing, label), = labels(x, bank_thr)
        assert label == BLUETOOTH
        assert bearing == pytest.approx(10.0, abs=1.0)


def test_wifi_gets_a_bearing_but_no_label(bank_thr):
    rng = np.random.default_rng(32)
    x = noise(rng)
    x += on_array(fhss_control(FS_HZ, DURATION_S, rng=rng, **LINK_KW)[0], -20.0, -10)
    wifi, starts = ofdm_bursts(FS_HZ, DURATION_S, fc_hz=0.0, burst_s=2e-3, gap_s=5e-3,
                               rng=rng, **WIFI_20MHZ)
    assert len(starts)
    x += on_array(wifi, 15.0, 0)
    found = labels(x, bank_thr)
    assert [label for _, label in found] == [LINK, None]
    assert [b for b, _ in found] == pytest.approx([-20.0, 15.0], abs=1.0)


def test_noise_alone_has_no_emitters(bank_thr):
    assert labels(noise(np.random.default_rng(33)), bank_thr) == []
