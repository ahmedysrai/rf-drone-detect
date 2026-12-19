import numpy as np
import pytest

from rfdrone.noise import complex_noise
from rfdrone.spectro import bin_freqs, spectrogram, stft


@pytest.fixture
def rng():
    return np.random.default_rng(5)


def test_white_noise_bins_average_to_its_variance(rng):
    s2 = 0.3
    iq = complex_noise(256 * 400, s2, rng)
    P = spectrogram(iq, 256)
    # 102400 exponential samples: standard error of the mean is about 0.3 %
    assert P.mean() == pytest.approx(s2, rel=0.01)


def test_tone_lands_in_its_bin():
    fs_hz, nfft = 20e6, 256
    f_hz = 40 * fs_hz / nfft - fs_hz / 2  # exactly on column 40
    iq = np.exp(2j * np.pi * f_hz * np.arange(nfft * 4) / fs_hz)
    P = spectrogram(iq, nfft)
    assert np.all(P.argmax(axis=1) == 40)
    assert bin_freqs(nfft, fs_hz)[40] == pytest.approx(f_hz)


def test_hop_sets_frame_count():
    iq = np.zeros(1000, dtype=complex)
    assert spectrogram(iq, 256).shape == (3, 256)
    assert spectrogram(iq, 256, hop=128).shape == (6, 256)


def test_stft_cuts_every_channel_the_same_way(rng):
    x = complex_noise(2 * 3000, 1.0, rng).reshape(2, 3000)
    X = stft(x, 256, hop=200)
    assert X.shape == (2, 14, 256)
    assert np.allclose(X[1], stft(x[1], 256, hop=200))
    # a channel that is another turned by a fixed phase stays turned by it in every cell
    assert np.allclose(stft(1j * x[0], 256), 1j * stft(x[0], 256))


def test_spectrogram_is_the_stft_power(rng):
    iq = complex_noise(256 * 5, 1.0, rng)
    w2 = np.sum(np.hanning(256) ** 2)
    assert np.allclose(spectrogram(iq, 256), np.abs(stft(iq, 256)) ** 2 / w2)
