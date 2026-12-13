"""Simulated drone link waveforms at complex baseband."""
import numpy as np


def fhss_control(fs_hz, duration_s, channels_hz, dwell_s, packet_s, sym_rate_hz, dev_hz, rng=None):
    """Frequency hopping control link: one binary CPFSK packet at the start of each dwell.

    channels_hz are offsets from the capture centre. Each dwell picks a channel at random,
    never the one used in the previous dwell. The packet has unit power and the rest of the
    dwell is silent. There is no Gaussian pulse shaping, so the spectrum has wider skirts
    than a real GFSK radio.

    Returns (iq, hops): iq is complex, length round(duration_s * fs_hz); hops is an
    (n_hops, 2) array of [start_sample, channel_hz].
    """
    channels_hz = np.asarray(channels_hz, dtype=float)
    edge_hz = fs_hz / 2 - dev_hz - sym_rate_hz
    if np.any(np.abs(channels_hz) > edge_hz):
        raise ValueError(f"channels must lie within +/-{edge_hz:g} Hz for fs {fs_hz:g} Hz")
    if packet_s > dwell_s:
        raise ValueError(f"packet {packet_s:g} s longer than dwell {dwell_s:g} s")

    rng = np.random.default_rng(rng)
    n = round(duration_s * fs_hz)
    n_dwell = round(dwell_s * fs_hz)
    n_pkt = round(packet_s * fs_hz)
    iq = np.zeros(n, dtype=complex)
    hops = []
    prev = None
    for start in range(0, n, n_dwell):
        choices = channels_hz if prev is None or len(channels_hz) == 1 else \
            channels_hz[channels_hz != prev]
        ch = rng.choice(choices)
        m = min(n_pkt, n - start)
        k = np.arange(m)
        sym_idx = (k * sym_rate_hz / fs_hz).astype(int)
        bits = rng.integers(0, 2, size=sym_idx[-1] + 1) * 2 - 1
        f_inst = ch + dev_hz * bits[sym_idx]
        # phase is the running integral of frequency, so it stays continuous across symbols
        phase = 2 * np.pi * np.cumsum(f_inst) / fs_hz + rng.uniform(0, 2 * np.pi)
        iq[start:start + m] = np.exp(1j * phase)
        hops.append((start, ch))
        prev = ch
    return iq, np.array(hops)


# 802.11a/g 20 MHz channel: 64-point FFT at 20 MHz (312.5 kHz spacing), 52 used subcarriers
# (-26..26 without DC), 0.8 us guard interval, 4 us per symbol. From the Keysight 89600B help,
# "802.11 OFDM Overview", 802.11a timing parameters table.
WIFI_20MHZ = {"subcarrier_hz": 312.5e3, "n_used": 52, "cp_s": 0.8e-6}


def ofdm_bursts(fs_hz, duration_s, fc_hz, subcarrier_hz, n_used, cp_s, burst_s, gap_s, rng=None):
    """Bursts of OFDM symbols with random QPSK on every used subcarrier.

    The n_used subcarriers sit symmetrically around fc_hz with the DC one left empty, as in
    802.11a. fs_hz / subcarrier_hz must be a whole FFT size. Each burst holds as many whole
    symbols as fit in burst_s, and the idle time before each burst is exponential with mean
    gap_s (an assumption standing in for CSMA traffic). There is no preamble and no pilot
    pattern. Power is 1 averaged over a burst and 0 between bursts.

    fc_hz may put part of the channel outside the capture, as when the capture is tuned
    between two Wi-Fi channels. Subcarriers at or beyond fs_hz / 2 are left out, as an ideal
    front-end filter would do, and the rest keep their power, so a burst then has power
    n_kept / n_used. At least one subcarrier must fall inside.

    Returns (iq, bursts): iq is complex, length round(duration_s * fs_hz); bursts is an
    (n_bursts, 2) array of [start_sample, stop_sample).
    """
    n_fft = fs_hz / subcarrier_hz
    if abs(n_fft - round(n_fft)) > 1e-9:
        raise ValueError(f"fs {fs_hz:g} Hz is not a whole number of {subcarrier_hz:g} Hz bins")
    n_fft = round(n_fft)
    if n_used % 2 or n_used + 1 > n_fft:
        raise ValueError(f"n_used must be even and below the FFT size {n_fft}")
    half = n_used // 2
    k = np.r_[-half:0, 1:half + 1]
    k = k[np.abs(fc_hz + k * subcarrier_hz) < fs_hz / 2]
    if not len(k):
        raise ValueError(f"no subcarrier at fc {fc_hz:g} Hz falls inside fs {fs_hz:g} Hz")
    n_cp = round(cp_s * fs_hz)
    n_sym = n_fft + n_cp
    sym_per_burst = int(burst_s * fs_hz) // n_sym
    if sym_per_burst < 1:
        raise ValueError(f"burst {burst_s:g} s is shorter than one symbol")

    rng = np.random.default_rng(rng)
    n = round(duration_s * fs_hz)
    used = k % n_fft
    iq = np.zeros(n, dtype=complex)
    bursts = []
    start = round(rng.exponential(gap_s) * fs_hz)
    while start < n:
        qpsk = (rng.integers(0, 2, (sym_per_burst, len(k))) * 2 - 1
                + 1j * (rng.integers(0, 2, (sym_per_burst, len(k))) * 2 - 1)) / np.sqrt(2)
        grid = np.zeros((sym_per_burst, n_fft), dtype=complex)
        grid[:, used] = qpsk
        # ifft divides by n_fft, so each subcarrier gets power 1 / n_used over the useful part
        body = np.fft.ifft(grid, axis=1) * n_fft / np.sqrt(n_used)
        syms = np.concatenate([body[:, -n_cp:], body], axis=1) if n_cp else body
        burst = syms.ravel()
        stop = min(start + len(burst), n)
        t = np.arange(start, stop) / fs_hz
        iq[start:stop] = burst[:stop - start] * np.exp(2j * np.pi * fc_hz * t)
        bursts.append((start, stop))
        start = stop + round(rng.exponential(gap_s) * fs_hz)
    return iq, np.array(bursts, dtype=int).reshape(-1, 2)


# Bluetooth BR/EDR basic rate: 79 channels 1 MHz apart from 2402 to 2480 MHz, GFSK at
# 1 Msym/s with BT = 0.5 and modulation index 0.28 to 0.35, 625 us slots, and a one-slot
# packet of at most 366 us. Channel plan from bluetooth.com "Bluetooth Technology Overview";
# GFSK, slot and packet numbers from sharetechnote "Bluetooth Frame Structure".
BT_CHANNELS_HZ = 2402e6 + 1e6 * np.arange(79)
BT_BR = {"sym_rate_hz": 1e6, "mod_index": 0.32, "bt": 0.5, "slot_s": 625e-6,
         "packet_s": 366e-6}
# Longest basic rate packet for each number of slots it may take: DH1, DH3 and DH5 at full
# payload. Same sharetechnote page; the slot counts are in the Bluetooth Core Specification,
# Vol 2 Part B, section 6.5.4. bluetooth_br only makes one-slot packets.
BT_MAX_PACKET_S = {1: 366e-6, 3: 1622e-6, 5: 2870e-6}


def _gaussian_pulse(fs_hz, sym_rate_hz, bt):
    """Gaussian filter taps for GFSK, summing to 1, over two symbols each side.

    The 3 dB bandwidth is bt * sym_rate_hz, so the impulse response has standard deviation
    sqrt(ln 2) / (2 pi B) seconds.
    """
    sigma = np.sqrt(np.log(2)) / (2 * np.pi * bt * sym_rate_hz) * fs_hz
    half = int(np.ceil(2 * fs_hz / sym_rate_hz))
    g = np.exp(-0.5 * (np.arange(-half, half + 1) / sigma) ** 2)
    return g / g.sum()


def bluetooth_br(fs_hz, duration_s, channels_hz, slot_use, sym_rate_hz, mod_index, bt,
                 slot_s, packet_s, rng=None):
    """Bluetooth basic rate traffic as seen by a capture narrower than the 79 MHz band.

    channels_hz are the channel centres as offsets from the capture centre, normally
    BT_CHANNELS_HZ minus the capture's tuning. Every slot picks a channel uniformly from
    all of them (a stand-in for the hop selection kernel, so a channel can repeat and no
    adaptive hopping leaves Wi-Fi alone) and holds a packet with probability slot_use.
    A packet whose 1 MHz channel does not lie wholly inside the capture is left out, as an
    ideal front-end filter would do. Packets are GFSK with random bits and unit power,
    starting at the slot boundary.

    Returns (iq, hops) like fhss_control: hops is [start_sample, channel_hz] for every
    packet inside the capture.
    """
    channels_hz = np.asarray(channels_hz, dtype=float)
    if packet_s > slot_s:
        raise ValueError(f"packet {packet_s:g} s longer than slot {slot_s:g} s")
    if not 0 <= slot_use <= 1:
        raise ValueError(f"slot_use {slot_use:g} is not a probability")

    rng = np.random.default_rng(rng)
    n = round(duration_s * fs_hz)
    n_slot = round(slot_s * fs_hz)
    n_pkt = round(packet_s * fs_hz)
    dev_hz = mod_index * sym_rate_hz / 2
    g = _gaussian_pulse(fs_hz, sym_rate_hz, bt)
    iq = np.zeros(n, dtype=complex)
    hops = []
    for start in range(0, n, n_slot):
        ch = rng.choice(channels_hz)
        if rng.random() >= slot_use or abs(ch) + 0.5e6 > fs_hz / 2:
            continue
        m = min(n_pkt, n - start)
        k = np.arange(m)
        sym_idx = (k * sym_rate_hz / fs_hz).astype(int)
        bits = rng.integers(0, 2, size=sym_idx[-1] + 1) * 2 - 1
        # Gaussian-filtered NRZ frequency; "same" keeps the packet's length, so the first
        # and last symbols ramp in from zero deviation
        f_inst = ch + dev_hz * np.convolve(bits[sym_idx], g, mode="same")
        phase = 2 * np.pi * np.cumsum(f_inst) / fs_hz + rng.uniform(0, 2 * np.pi)
        iq[start:start + m] = np.exp(1j * phase)
        hops.append((start, ch))
    return iq, np.array(hops).reshape(-1, 2)
