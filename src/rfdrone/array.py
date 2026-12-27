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
    For an array of bearings the result is (n_elements, *bearing shape), one column each.
    """
    if n_elements < 1:
        raise ValueError(f"need at least one element, got {n_elements}")
    wavelength_m = C_M_S / fc_hz
    k = np.arange(n_elements)
    phase = 2 * np.pi * spacing_m * np.multiply.outer(k, np.sin(np.radians(bearing_deg)))
    phase /= wavelength_m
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


def music_spectrum(x, spacing_m, fc_hz, n_sources=1, bearings_deg=None):
    """MUSIC pseudo-spectrum of the snapshots x over bearings_deg (default -90 to 90 by 0.5).

    x is (n_elements, n_snapshots). The spatial covariance x x^H / n_snapshots has
    n_sources eigenvectors that span the emitters' steering vectors, and the rest, the
    noise subspace, are at right angles to every one of them when the noise is white and
    the same on every element. The pseudo-spectrum is 1 over the squared length of the
    steering vector at each bearing projected on the noise subspace, so it peaks where a
    steering vector lies in the signal subspace. Unlike phase_bearing, two emitters on at
    the same time each get their own peak, as long as n_sources is right, there are more
    elements than emitters and their signals are not coherent (a reflection of the same
    signal fills one dimension, not two).
    Returns (bearings_deg, spectrum), the spectrum scaled to a peak of 1.
    """
    x = np.asarray(x)
    if x.ndim != 2:
        raise ValueError(f"need (n_elements, n_snapshots) snapshots, got shape {x.shape}")
    if not 1 <= n_sources < x.shape[0]:
        raise ValueError(f"need 1 <= n_sources < n_elements ({x.shape[0]}), got {n_sources}")
    if bearings_deg is None:
        bearings_deg = np.arange(-90.0, 90.25, 0.5)
    bearings_deg = np.asarray(bearings_deg, dtype=float)
    p = 1 / _noise_projection(_noise_subspace(x, n_sources), x.shape[0], spacing_m, fc_hz,
                              bearings_deg)
    return bearings_deg, p / p.max()


def music_bearings(x, spacing_m, fc_hz, n_sources=1, step_deg=0.5):
    """Bearings of the n_sources strongest peaks of the MUSIC pseudo-spectrum, ascending.

    The spectrum is scanned every step_deg from -90 to 90, then each peak is narrowed by
    scanning 2 x step_deg around it at a twentieth of the step, three times, so the result
    sits within step_deg / 8000 of the true maximum. A peak too weak to stand out between
    its neighbours on the first grid is missed, which is why the first grid should be finer
    than the peaks are wide (a 4 element array half a wavelength apart has peaks a few
    degrees wide at 0 dB, narrower as SNR rises). Fewer than n_sources bearings come back
    when the spectrum has fewer peaks.
    """
    x = np.asarray(x)
    grid, p = music_spectrum(x, spacing_m, fc_hz, n_sources,
                             np.arange(-90.0, 90.0 + step_deg / 2, step_deg))
    left = np.concatenate([[-np.inf], p[:-1]])
    right = np.concatenate([p[1:], [-np.inf]])
    peaks = np.nonzero((p >= left) & (p > right))[0]
    peaks = peaks[np.argsort(p[peaks])[::-1][:n_sources]]

    en = _noise_subspace(x, n_sources)
    found = []
    for b in grid[peaks]:
        width = step_deg
        for _ in range(3):
            fine = np.clip(np.linspace(b - width, b + width, 41), -90.0, 90.0)
            b = fine[np.argmin(_noise_projection(en, x.shape[0], spacing_m, fc_hz, fine))]
            width /= 20
        found.append(float(b))
    return np.sort(found)


def count_sources(x, overlap=1):
    """Number of emitters in the snapshots x, 0 to n_elements - 1, by minimum description length.

    x is (n_elements, n_snapshots). With k emitters and white noise the smallest
    n_elements - k eigenvalues of the spatial covariance are equal but for sampling error.
    For each k the criterion of Wax and Kailath (1985) adds the misfit of that equality,
    n log(arithmetic mean / geometric mean) of those eigenvalues for each of them, to a
    price for the free parameters, k (2 n_elements - k) log(n) / 2. The k with the least
    total wins, so how far an eigenvalue must stand out falls as snapshots are added.

    n is the number of independent snapshots. Spectrogram frames hop samples apart share
    most of their noise, and counting every cell makes the noise eigenvalues look too
    uneven for chance, so one emitter reads as two now and then. overlap divides the
    count: nfft / hop, 4 for the defaults of cell_snapshots.

    An emitter too close to another for its eigenvalue to clear the noise is not counted,
    and neither is a second path of the same signal. Fewer independent snapshots than
    elements raises: that is what cell_snapshots leaves of a capture with no strong cell.
    """
    x = np.asarray(x)
    if x.ndim != 2:
        raise ValueError(f"need (n_elements, n_snapshots) snapshots, got shape {x.shape}")
    m = x.shape[0]
    n = x.shape[1] / overlap
    if n < m:
        raise ValueError(f"need at least {m} independent snapshots, got {n:g}")
    lam = np.linalg.eigvalsh(x @ x.conj().T / x.shape[1])  # ascending
    lam = np.maximum(lam, lam[-1] * 1e-12)  # a noiseless capture has zeros, some below 0
    mdl = []
    for k in range(m):
        noise = lam[: m - k]
        misfit = n * (m - k) * (np.log(np.mean(noise)) - np.mean(np.log(noise)))
        mdl.append(misfit + 0.5 * k * (2 * m - k) * np.log(n))
    return int(np.argmin(mdl))


def split_emitters(x, spacing_m, fc_hz, bearings_deg):
    """One capture per emitter, each with the other emitters nulled.

    x is (n_elements, n_samples) and the result (n_bearings, n_samples). With A the
    steering vectors of the bearings as columns, the array receives x = A s + noise, and
    the least squares estimate of the emitters' own signals s is pinv(A) x: a beam at each
    bearing with a null at every other one. A lone emitter keeps its level and loses
    n_elements times in noise. Two emitters close together cost noise instead, as the beam
    has to put a null next to its own peak: at 10 deg apart near broadside, 4 elements half
    a wavelength apart give output noise 0.77 times that of one element, at 20 deg 0.30.
    A null is only as good as its bearing, and an emitter whose bearing is not in the list
    leaks into every output.
    """
    bearings_deg = np.atleast_1d(np.asarray(bearings_deg, dtype=float))
    x = np.asarray(x)
    if x.ndim != 2 or bearings_deg.size > x.shape[0]:
        raise ValueError(f"cannot split snapshots of shape {x.shape} into "
                         f"{bearings_deg.size} emitters")
    return np.linalg.pinv(ula_steering(x.shape[0], spacing_m, fc_hz, bearings_deg)) @ x


def _noise_subspace(x, n_sources):
    """Eigenvectors of the spatial covariance of x past the n_sources largest."""
    r = x @ x.conj().T / x.shape[1]
    _, vecs = np.linalg.eigh(r)  # eigenvalues ascending
    return vecs[:, : x.shape[0] - n_sources]


def _noise_projection(en, n_elements, spacing_m, fc_hz, bearings_deg):
    """Squared length of each bearing's steering vector projected on the columns of en."""
    a = ula_steering(n_elements, spacing_m, fc_hz, bearings_deg)
    return np.sum(np.abs(en.conj().T @ a) ** 2, axis=0)
