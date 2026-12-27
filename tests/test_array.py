import numpy as np
import pytest

from rfdrone.array import (
    C_M_S,
    cell_snapshots,
    count_sources,
    music_bearings,
    music_spectrum,
    phase_bearing,
    split_emitters,
    ula_snapshots,
    ula_steering,
)
from rfdrone.links import fhss_control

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


def test_steering_for_several_bearings_has_a_column_each():
    a = ula_steering(4, HALF_WAVE_M, FC_HZ, np.array([-20.0, 0.0, 30.0]))
    assert a.shape == (4, 3)
    assert np.allclose(a[:, 2], ula_steering(4, HALF_WAVE_M, FC_HZ, 30.0))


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


def _tone_on_array(snr_db, n_elements, bearing_deg, rng, n=256 * 200, bin_=150):
    """A tone on one spectrogram column, SNR per element over the whole band."""
    fs_hz, nfft = 20e6, 256
    f_hz = (bin_ - nfft // 2) * fs_hz / nfft
    iq = np.sqrt(10 ** (snr_db / 10)) * np.exp(2j * np.pi * f_hz * np.arange(n) / fs_hz)
    return ula_snapshots(iq, n_elements, HALF_WAVE_M, FC_HZ, bearing_deg, noise_power=1.0,
                         rng=rng)


def test_cell_snapshots_of_a_clean_wave_keep_its_bearing():
    iq = np.exp(2j * np.pi * np.random.default_rng(6).uniform(size=256 * 20))
    x = ula_snapshots(iq, 4, HALF_WAVE_M, FC_HZ, -35.0, noise_power=0.0)
    cells, keep = cell_snapshots(x)
    assert cells.shape == (4, keep.sum())
    assert phase_bearing(cells, HALF_WAVE_M, FC_HZ) == pytest.approx(-35.0, abs=1e-9)


def test_cell_snapshots_keep_the_tone_and_drop_the_noise():
    x = _tone_on_array(-10.0, 4, 20.0, np.random.default_rng(7))
    _, keep = cell_snapshots(x)
    # -10 dB over 256 bins is +12 dB in the tone's bin, per element, after the Hann
    # window's 1.8 dB; the window spreads an on-bin tone into the two bins beside it
    cols = np.nonzero(keep.any(axis=0))[0]
    assert set(cols) <= {149, 150, 151}
    assert keep[:, 150].all()


def test_cell_snapshots_of_noise_keep_almost_nothing():
    x = ula_snapshots(np.zeros(256 * 400), 4, HALF_WAVE_M, FC_HZ, 0.0, noise_power=1.0,
                      rng=np.random.default_rng(8))
    _, keep = cell_snapshots(x)
    # 102400 cells; for four elements a 16 frame average of noise almost never clears
    # 3 dB, so the strongest cell is all that is left
    assert 1 <= keep.sum() <= 3


def test_cells_beat_the_whole_capture_on_a_narrow_emitter():
    rng = np.random.default_rng(9)
    whole, cells = [], []
    for _ in range(40):
        bearing_deg = rng.uniform(-60, 60)
        x = _tone_on_array(-20.0, 4, bearing_deg, rng)
        whole.append(phase_bearing(x, HALF_WAVE_M, FC_HZ) - bearing_deg)
        cells.append(phase_bearing(cell_snapshots(x)[0], HALF_WAVE_M, FC_HZ) - bearing_deg)
    # +2.3 dB per cell in the tone's bin: single cells often fall short of the level, the
    # 16 frame average over four elements clears it, and the bins kept carry a few 256ths
    # of the noise (seed 9: 4.5 deg RMS for the whole capture, 0.7 for the cells)
    assert np.sqrt(np.mean(np.square(cells))) < np.sqrt(np.mean(np.square(whole))) / 4


def test_overlapped_frames_use_more_of_the_signal():
    rng = np.random.default_rng(10)
    apart, overlapped = [], []
    for _ in range(100):
        bearing_deg = rng.uniform(-60, 60)
        x = _tone_on_array(10.0, 4, bearing_deg, rng, n=256 * 100)
        cells = cell_snapshots(x, hop=256, smooth=16)[0]
        apart.append(phase_bearing(cells, HALF_WAVE_M, FC_HZ) - bearing_deg)
        overlapped.append(phase_bearing(cell_snapshots(x)[0], HALF_WAVE_M, FC_HZ) - bearing_deg)
    # Hann frames end to end weight the middle of each frame and nearly drop its edges; a
    # quarter frame apart every sample counts the same. Seeds 10 to 15 gave 0.60 to 0.74
    # of the error of frames end to end
    assert np.sqrt(np.mean(np.square(overlapped))) < 0.85 * np.sqrt(np.mean(np.square(apart)))


def test_cell_snapshots_need_a_two_dimensional_array():
    with pytest.raises(ValueError):
        cell_snapshots(np.zeros(1024))


def _two_emitters(bearings_deg, noise_power, rng, n=2000):
    """Two independent unit power emitters on a 4 element array."""
    x = 0
    for b in bearings_deg:
        iq = np.exp(2j * np.pi * rng.uniform(size=n))
        x = x + ula_snapshots(iq, 4, HALF_WAVE_M, FC_HZ, b, noise_power=0.0)
    return x + ula_snapshots(np.zeros(n), 4, HALF_WAVE_M, FC_HZ, 0.0, noise_power, rng)


@pytest.mark.parametrize("bearing_deg", [-71.03, -0.2, 12.345, 58.9])
def test_music_reads_a_clean_wave_between_grid_points(bearing_deg):
    iq = np.exp(2j * np.pi * np.random.default_rng(11).uniform(size=200))
    x = ula_snapshots(iq, 4, HALF_WAVE_M, FC_HZ, bearing_deg, noise_power=0.0)
    # 0.5 deg grid narrowed three times by 20: within 0.5 / 8000 deg
    assert music_bearings(x, HALF_WAVE_M, FC_HZ) == pytest.approx([bearing_deg], abs=1e-4)


def test_music_spectrum_peaks_at_the_emitter():
    x = _two_emitters([-25.0], 0.1, np.random.default_rng(12))
    grid, p = music_spectrum(x, HALF_WAVE_M, FC_HZ)
    assert p.max() == 1.0
    assert grid[np.argmax(p)] == pytest.approx(-25.0, abs=0.5)


def test_music_separates_two_emitters_that_fool_the_interferometer():
    x = _two_emitters([-10.0, 15.0], 0.1, np.random.default_rng(13))
    assert music_bearings(x, HALF_WAVE_M, FC_HZ, n_sources=2) == pytest.approx(
        [-10.0, 15.0], abs=0.5)
    # the phase step of two equal emitters reads somewhere between them, near neither
    b = phase_bearing(x, HALF_WAVE_M, FC_HZ)
    assert -5.0 < b < 10.0


def test_music_needs_more_elements_than_sources():
    x = np.ones((3, 10), dtype=complex)
    with pytest.raises(ValueError):
        music_spectrum(x, HALF_WAVE_M, FC_HZ, n_sources=3)
    with pytest.raises(ValueError):
        music_bearings(x, HALF_WAVE_M, FC_HZ, n_sources=0)


def test_two_element_music_is_the_interferometer():
    # with two elements and one source, the noise eigenvector is at right angles to the
    # principal one, whose phase step is the angle of the cross term x[1] x[0]^H: the
    # same number phase_bearing takes
    rng = np.random.default_rng(15)
    for _ in range(20):
        bearing_deg = rng.uniform(-60, 60)
        iq = np.exp(2j * np.pi * rng.uniform(size=300))
        x = ula_snapshots(iq, 2, HALF_WAVE_M, FC_HZ, bearing_deg, noise_power=1.0, rng=rng)
        assert music_bearings(x, HALF_WAVE_M, FC_HZ)[0] == pytest.approx(
            phase_bearing(x, HALF_WAVE_M, FC_HZ), abs=1e-3)


def test_music_finds_two_hopping_links_through_the_strong_cells():
    fs_hz = 20e6
    link = {"channels_hz": np.arange(-8, 9) * 1e6, "dwell_s": 2e-3, "packet_s": 0.5e-3,
            "sym_rate_hz": 250e3, "dev_hz": 50e3}
    a, _ = fhss_control(fs_hz, 10e-3, rng=16, **link)
    b, _ = fhss_control(fs_hz, 10e-3, rng=17, **link)
    x = ula_snapshots(a, 4, HALF_WAVE_M, FC_HZ, -30.0, noise_power=1.0, rng=18)
    x += ula_snapshots(b, 4, HALF_WAVE_M, FC_HZ, 10.0, noise_power=0.0)
    cells, _ = cell_snapshots(x)
    assert music_bearings(cells, HALF_WAVE_M, FC_HZ, n_sources=2) == pytest.approx(
        [-30.0, 10.0], abs=0.5)


def test_music_told_one_source_too_many_keeps_the_real_ones():
    x = _two_emitters([-10.0, 15.0], 0.1, np.random.default_rng(19))
    found = music_bearings(x, HALF_WAVE_M, FC_HZ, n_sources=3)
    # one noise vector is left; both steering vectors are still at right angles to it
    for b in (-10.0, 15.0):
        assert np.min(np.abs(found - b)) < 0.5


@pytest.mark.parametrize("bearings_deg", [[], [20.0], [-10.0, 15.0], [-40.0, 0.0, 35.0]])
def test_count_sources_on_independent_snapshots(bearings_deg):
    rng = np.random.default_rng(20)
    counts = [count_sources(_two_emitters(bearings_deg, 1.0, rng)) for _ in range(20)]
    assert counts == [len(bearings_deg)] * 20


def test_count_sources_needs_the_overlap_of_repeated_snapshots():
    # the same snapshot four times over leaves the covariance as it was and adds nothing
    # to tell noise from an emitter by
    rng = np.random.default_rng(21)
    raw, corrected = [], []
    for _ in range(100):
        x = _two_emitters([], 1.0, rng, n=100)
        repeated = np.repeat(x, 4, axis=1)
        assert count_sources(repeated, overlap=4) == count_sources(x)
        raw.append(count_sources(repeated) > 0)
        corrected.append(count_sources(repeated, overlap=4) > 0)
    # seed 21: emitters seen in noise alone in 30 of 100 without the overlap
    assert np.mean(raw) > 0.15
    assert np.mean(corrected) <= 0.02


def test_count_sources_through_the_strong_cells():
    fs_hz = 20e6
    link = {"channels_hz": np.arange(-8, 9) * 1e6, "dwell_s": 2e-3, "packet_s": 0.5e-3,
            "sym_rate_hz": 250e3, "dev_hz": 50e3}
    a, _ = fhss_control(fs_hz, 10e-3, rng=22, **link)
    b, _ = fhss_control(fs_hz, 10e-3, rng=23, **link)
    amp = 10 ** (-10 / 20)
    x = ula_snapshots(amp * a, 4, HALF_WAVE_M, FC_HZ, -5.0, noise_power=1.0, rng=24)
    assert count_sources(cell_snapshots(x)[0], overlap=4) == 1
    x += ula_snapshots(amp * b, 4, HALF_WAVE_M, FC_HZ, 5.0, noise_power=0.0)
    assert count_sources(cell_snapshots(x)[0], overlap=4) == 2


def test_count_sources_of_a_noiseless_wave_is_one():
    iq = np.exp(2j * np.pi * np.random.default_rng(25).uniform(size=200))
    x = ula_snapshots(iq, 4, HALF_WAVE_M, FC_HZ, 30.0, noise_power=0.0)
    assert count_sources(x) == 1


def test_count_sources_refuses_too_few_snapshots():
    x = np.ones((4, 12), dtype=complex)
    with pytest.raises(ValueError):
        count_sources(x, overlap=4)


def test_split_gives_each_emitter_back_without_the_other():
    rng = np.random.default_rng(26)
    a, b = np.exp(2j * np.pi * rng.uniform(size=(2, 300)))
    x = ula_snapshots(a, 4, HALF_WAVE_M, FC_HZ, -10.0, noise_power=0.0)
    x += ula_snapshots(3 * b, 4, HALF_WAVE_M, FC_HZ, 5.0, noise_power=0.0)
    out = split_emitters(x, HALF_WAVE_M, FC_HZ, [-10.0, 5.0])
    assert np.allclose(out, [a, 3 * b])


def test_split_of_one_emitter_divides_the_noise_by_the_elements():
    n = 20_000
    x = ula_snapshots(np.zeros(n), 4, HALF_WAVE_M, FC_HZ, 0.0, noise_power=1.0, rng=27)
    out = split_emitters(x, HALF_WAVE_M, FC_HZ, [25.0])
    # mean of n exponential powers: standard error 1/4 / sqrt(n), 0.7 %
    assert np.mean(np.abs(out) ** 2) == pytest.approx(0.25, rel=0.03)


def test_split_refuses_more_emitters_than_elements():
    with pytest.raises(ValueError):
        split_emitters(np.ones((2, 100)), HALF_WAVE_M, FC_HZ, [-20.0, 0.0, 20.0])
