import numpy as np
import pytest

from rfdrone.array import C_M_S, phase_bearing, ula_snapshots, ula_steering

FC_HZ = 2.441e9
HALF_WAVE_M = C_M_S / FC_HZ / 2


def test_broadside_wave_arrives_in_phase_everywhere():
    assert np.allclose(ula_steering(4, HALF_WAVE_M, FC_HZ, 0.0), 1.0)


def test_phase_step_between_elements():
    # half a wavelength apart, 30 degrees: path difference a quarter wavelength, pi / 2
    a = ula_steering(4, HALF_WAVE_M, FC_HZ, 30.0)
    assert np.allclose(np.abs(a), 1.0)
    assert a[0] == pytest.approx(1.0)
    assert np.allclose(np.angle(a[1:] * np.conj(a[:-1])), np.pi / 2)


def test_negative_bearing_turns_the_other_way():
    a = ula_steering(3, HALF_WAVE_M, FC_HZ, 20.0)
    assert np.allclose(ula_steering(3, HALF_WAVE_M, FC_HZ, -20.0), np.conj(a))


def test_one_wavelength_spacing_cannot_tell_two_bearings_apart():
    # sin(40 deg) - 1 is a second bearing with the same phase step, minus 2 pi
    alias_deg = np.degrees(np.arcsin(np.sin(np.radians(40.0)) - 1))
    a = ula_steering(4, 2 * HALF_WAVE_M, FC_HZ, 40.0)
    assert np.allclose(a, ula_steering(4, 2 * HALF_WAVE_M, FC_HZ, alias_deg))


def test_needs_an_element():
    with pytest.raises(ValueError):
        ula_steering(0, HALF_WAVE_M, FC_HZ, 0.0)


def test_snapshots_without_noise_are_the_steered_signal():
    rng = np.random.default_rng(3)
    iq = np.exp(2j * np.pi * rng.uniform(size=500))
    x = ula_snapshots(iq, 4, HALF_WAVE_M, FC_HZ, 25.0, noise_power=0.0, rng=rng)
    assert x.shape == (4, 500)
    assert np.allclose(x, np.outer(ula_steering(4, HALF_WAVE_M, FC_HZ, 25.0), iq))


def test_snapshot_noise_has_its_power_and_is_independent_per_element():
    x = ula_snapshots(np.zeros(100_000), 4, HALF_WAVE_M, FC_HZ, 10.0, noise_power=0.5,
                      rng=np.random.default_rng(4))
    r = x @ x.conj().T / x.shape[1]
    # 100000 samples: power within 2 %, cross terms about 0.5 / sqrt(1e5) = 0.0016
    assert np.allclose(np.diag(r).real, 0.5, rtol=0.02)
    assert np.max(np.abs(r - np.diag(np.diag(r)))) < 0.01


@pytest.mark.parametrize("bearing_deg", [-75.0, -30.0, 0.0, 12.5, 60.0])
def test_phase_bearing_reads_a_clean_wave_exactly(bearing_deg):
    iq = np.exp(2j * np.pi * np.random.default_rng(5).uniform(size=200))
    x = ula_snapshots(iq, 4, HALF_WAVE_M, FC_HZ, bearing_deg, noise_power=0.0)
    assert phase_bearing(x, HALF_WAVE_M, FC_HZ) == pytest.approx(bearing_deg, abs=1e-9)


def test_phase_bearing_uses_every_pair():
    # at high SNR the inner elements' noise cancels between the two pairs they are in,
    # so four elements read like an interferometer three spacings long: a third the error
    rng = np.random.default_rng(6)
    iq = np.exp(2j * np.pi * rng.uniform(size=200))
    err4, err2 = [], []
    for _ in range(300):
        x = ula_snapshots(iq, 4, HALF_WAVE_M, FC_HZ, 35.0, noise_power=0.01, rng=rng)
        err4.append(phase_bearing(x, HALF_WAVE_M, FC_HZ) - 35.0)
        err2.append(phase_bearing(x[:2], HALF_WAVE_M, FC_HZ) - 35.0)
    ratio = np.sqrt(np.mean(np.square(err2)) / np.mean(np.square(err4)))
    assert 2.6 < ratio < 3.4


def test_phase_bearing_error_shrinks_with_snr():
    rng = np.random.default_rng(7)
    iq = np.exp(2j * np.pi * rng.uniform(size=1000))

    def rms(noise_power):
        err = [phase_bearing(ula_snapshots(iq, 4, HALF_WAVE_M, FC_HZ, 20.0, noise_power, rng),
                             HALF_WAVE_M, FC_HZ) - 20.0 for _ in range(50)]
        return np.sqrt(np.mean(np.square(err)))

    low, high = rms(10.0), rms(0.1)
    # 20 dB more SNR: the step error falls about tenfold at high SNR
    assert high < 0.3
    assert high < low / 5


def test_wide_spacing_folds_the_bearing():
    iq = np.ones(10)
    x = ula_snapshots(iq, 2, 2 * HALF_WAVE_M, FC_HZ, 40.0, noise_power=0.0)
    alias_deg = np.degrees(np.arcsin(np.sin(np.radians(40.0)) - 1))
    assert phase_bearing(x, 2 * HALF_WAVE_M, FC_HZ) == pytest.approx(alias_deg, abs=1e-9)


def test_phase_bearing_needs_two_elements():
    with pytest.raises(ValueError):
        phase_bearing(np.ones((1, 10)), HALF_WAVE_M, FC_HZ)
