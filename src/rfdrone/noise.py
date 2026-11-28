"""Receiver noise for simulated captures."""
import numpy as np


def complex_noise(n, power, rng):
    """n samples of circular complex white Gaussian noise with mean power `power`.

    Half the power goes to each of the real and imaginary parts. The power is absolute
    rather than set from an SNR against the signal, because the links here are bursty: a
    control link is on for a quarter of a capture, so its mean power over the capture says
    little about the SNR of a packet. Callers scale from the power they want per packet.
    """
    return np.sqrt(power / 2) * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
