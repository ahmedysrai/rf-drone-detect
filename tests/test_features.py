import numpy as np
import pytest

from rfdrone.features import core_fraction
from rfdrone.links import BT_BR, bluetooth_br, fhss_control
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
