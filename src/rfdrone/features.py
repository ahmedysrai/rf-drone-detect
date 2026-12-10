"""Features of a detected region, for telling one kind of emitter from another."""
import numpy as np

from rfdrone.detect import _peak_tile, _spectrogram_and_floor


def core_fraction(iq, n_frames, n_bins, core=1, half=8, nfft=256, mask_wideband=True):
    """Share of the detected emitter's power that sits within core bins of its peak bin.

    The spectrogram is averaged over the frames of the strongest n_frames x n_bins tile,
    as in occupied_bins, and its median bin is taken off as the floor (occupied_bins'
    local_floor). The peak bin is the strongest bin inside the tile. The excess power in
    the 2 * core + 1 bins around it is divided by the excess in the 2 * half + 1 bins
    around it, wrapping at the band edges as the DFT does.

    A narrow emitter keeps most of its power in the core: a tone on a bin centre puts all
    of it in the main lobe of the Hann window, three bins wide. A wider one spreads it
    over the half-window, so the share falls. The window is centred on the peak bin, not on
    the emitter's centre: for an emitter with a flat top 17 bins wide the share comes out
    anywhere from 3/17 to 3/9, depending on which bin of the top is highest. With 78.1 kHz bins the default half-window
    is 1.33 MHz across, wider than a 1 MHz Bluetooth channel. It is a ratio of sums rather
    than a width read off at some level under the peak, so it uses every bin's power and
    holds up closer to the detection threshold, where a level crossing lands on the noise.
    Noise alone can push it above 1 or below 0, as the excess of a bin can be negative.
    mask_wideband is as in occupied_bins, and on by default because the classifier works
    on what bank_detect found, which uses the mask.
    """
    if not 0 <= core < half or 2 * half + 1 > nfft:
        raise ValueError(f"need 0 <= core < half and 2 * half + 1 <= {nfft} bins")
    P, _ = _spectrogram_and_floor(iq, nfft, mask_wideband)
    f0, b0 = _peak_tile(P, n_frames, n_bins)
    s = P[f0:f0 + n_frames].mean(axis=0)
    s = s - np.median(s)
    peak = b0 + int(s[b0:b0 + n_bins].argmax())
    inner = s[(peak + np.arange(-core, core + 1)) % nfft].sum()
    outer = s[(peak + np.arange(-half, half + 1)) % nfft].sum()
    return float(inner / outer)
