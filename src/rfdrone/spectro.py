"""Short-time spectra of complex captures."""
import numpy as np


def stft(iq, nfft, hop=None):
    """Complex short-time spectra with a Hann window along the last axis of iq.

    Shape (..., n_frames, nfft), fftshifted like spectrogram. iq may hold several
    channels, e.g. the (n_elements, n_samples) snapshots of an array: every channel is cut
    into the same frames with the same window, so a phase difference between channels at
    one frequency survives into each cell unchanged. hop defaults to nfft (no overlap).
    """
    iq = np.asarray(iq)
    hop = nfft if hop is None else hop
    n_frames = (iq.shape[-1] - nfft) // hop + 1
    if n_frames < 1:
        raise ValueError(f"capture of {iq.shape[-1]} samples shorter than nfft {nfft}")
    idx = np.arange(nfft) + hop * np.arange(n_frames)[:, None]
    return np.fft.fftshift(np.fft.fft(iq[..., idx] * np.hanning(nfft), axis=-1), axes=-1)


def spectrogram(iq, nfft, hop=None):
    """Power spectrogram with a Hann window, shape (n_frames, nfft).

    Columns are fftshifted, so column 0 is -fs/2 and column nfft // 2 is DC. The window
    power is divided out: for white noise of variance s2 every bin has mean s2. Frames
    that would run past the end of iq are dropped. hop defaults to nfft (no overlap).
    """
    return np.abs(stft(iq, nfft, hop)) ** 2 / np.sum(np.hanning(nfft) ** 2)


def bin_freqs(nfft, fs_hz):
    """Centre frequency in Hz of each spectrogram column."""
    return np.fft.fftshift(np.fft.fftfreq(nfft, 1 / fs_hz))
