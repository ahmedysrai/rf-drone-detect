"""A uniform linear antenna array receiving one emitter, and bearing estimates from it.

Bearing is measured from broadside, in degrees, positive towards the end of the array with
the higher element numbers. Element 0 is the phase reference.
"""
import numpy as np

from rfdrone.detect import _moving_mean
from rfdrone.noise import complex_noise
from rfdrone.spectro import stft

C_M_S = 299_792_458.0


def ula_steering(n_elements, spacing_m, fc_hz, bearing_deg):
    """Phase of a plane wave from bearing_deg at each element, relative to element 0.

    A wave from a positive bearing reaches element k earlier than element 0 by
    k * spacing_m * sin(bearing) / c, so element k leads by 2 pi k d sin(bearing) / lambda.
    """
    if n_elements < 1:
        raise ValueError(f"need at least one element, got {n_elements}")
    wavelength_m = C_M_S / fc_hz
    k = np.arange(n_elements)
    phase = 2 * np.pi * k * spacing_m * np.sin(np.radians(bearing_deg)) / wavelength_m
    return np.exp(1j * phase)


def ula_snapshots(iq, n_elements, spacing_m, fc_hz, bearing_deg, noise_power, rng=None):
    """Capture of one emitter on every element: an (n_elements, len(iq)) complex array.

    Narrowband model: every element sees the same baseband iq, only turned in phase by the
    steering vector at fc_hz. That holds while the delay across the array is small next to
    1 / bandwidth (at most 0.6 ns for 4 elements half a wavelength apart, against 1 us for a
    1 MHz wide emitter) and the emitter's offset from fc_hz is small next to fc_hz: a
    channel 8 MHz off at 2.44 GHz changes the phase step by 0.3 %. Each element adds its
    own receiver noise of noise_power, independent of the others; mutual coupling and
    gain or phase errors between the channels are not modelled.
    """
    rng = np.random.default_rng(rng)
    iq = np.asarray(iq)
    a = ula_steering(n_elements, spacing_m, fc_hz, bearing_deg)
    noise = complex_noise(n_elements * iq.size, noise_power, rng).reshape(n_elements, iq.size)
    return a[:, None] * iq[None, :] + noise


def phase_bearing(x, spacing_m, fc_hz):
    """Bearing from the phase step between neighbouring elements: the interferometer baseline.

    x is (n_elements, n_samples). The phase step is the angle of the sum of x[k + 1] times
    the conjugate of x[k] over every neighbouring pair and every sample, so one emitter
    with noise independent per element gives 2 pi d sin(bearing) / lambda plus an error
    that shrinks with samples and SNR. An inner element's noise enters the two pairs it
    belongs to with opposite phase error and cancels to first order, so at high SNR n
    elements err like an interferometer between the two end elements, (n - 1) spacings
    long, but without its folding: four elements have about a third the error of two.
    Spacing over half a wavelength folds bearings: only
    |sin(bearing)| up to lambda / (2 d) can be told apart (lambda at 2 x spacing), and a
    bearing beyond that reads as another one. Noise can push the step past what the spacing
    allows; the sine is then clipped to +/-1. Two or more emitters at once give a weighted
    mix of their steps, which is where subspace methods such as MUSIC come in.
    """
    x = np.asarray(x)
    if x.ndim != 2 or x.shape[0] < 2:
        raise ValueError(f"need (n_elements >= 2, n_samples) snapshots, got shape {x.shape}")
    step = np.angle(np.sum(x[1:] * np.conj(x[:-1])))
    sin_b = step * (C_M_S / fc_hz) / (2 * np.pi * spacing_m)
    return float(np.degrees(np.arcsin(np.clip(sin_b, -1.0, 1.0))))


def cell_snapshots(x, nfft=256, hop=64, smooth=64, keep_db=3.0):
    """Spectrogram cells where an emitter stands out, as snapshots for a bearing estimate.

    x is (n_elements, n_samples). Every element goes through the same STFT (stft), frames
    hop samples apart. The power of each cell is summed over the elements and averaged
    over smooth frames centred on it, in the same bin; cells where that is more than
    keep_db above its median are kept. Returns the kept cells of every element,
    (n_elements, n_cells), and the (n_frames, nfft) boolean map of which cells they are.

    A narrowband emitter's steering phase holds in each of its cells, so the result goes
    straight into phase_bearing, but without the noise of the bins and frames it does not
    occupy: a packet in 2 to 3 of 256 bins, on for a quarter of the time, leaves out more
    than 99 % of the noise. Frames overlap by three quarters because Hann frames laid end
    to end use only 0.375 of the signal energy and weight the middle of each frame most;
    at a quarter frame apart the windows add up to a constant, so every sample counts the
    same. A single cell of a weak packet sits near the noise, which is why the level is
    set on the average along time: 64 frames 64 samples apart (205 us at 20 MHz) is
    shorter than a Bluetooth one-slot packet and much shorter than the control link's
    packet. The median is the noise floor as long as emitters fill well under half the
    cells. On noise alone, 3 dB kept none of 4.8e6 cells for 2 or 4 elements, and 2 dB
    about 5e-5 for 2 elements. If no cell clears the level, the single strongest one is
    kept, so a capture with nothing in it still gives a bearing, a random one.
    """
    x = np.asarray(x)
    if x.ndim != 2:
        raise ValueError(f"need (n_elements, n_samples) snapshots, got shape {x.shape}")
    X = stft(x, nfft, hop)
    p = _moving_mean(np.sum(np.abs(X) ** 2, axis=0), smooth)
    keep = p > np.median(p) * 10 ** (keep_db / 10)
    if not keep.any():
        keep = p == p.max()
    return X[:, keep], keep
