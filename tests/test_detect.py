import numpy as np
import pytest

from rfdrone.detect import (
    HANN_VAR_FACTOR,
    TILE_BANK,
    _box_mean,
    _hold,
    _spectrogram_and_floor,
    bank_detect,
    bank_thresholds,
    burst_frames,
    edge_level,
    energy_statistic,
    local_level,
    occupied_bins,
    quiet_level,
    side_tile_db,
    tile_bank_statistic,
    tile_statistic,
    wideband_cells,
)
from rfdrone.links import WIFI_20MHZ, ofdm_bursts
from rfdrone.noise import complex_noise
from rfdrone.spectro import spectrogram


@pytest.fixture
def rng():
    return np.random.default_rng(5)


def test_energy_statistic_rises_with_a_burst(rng):
    n = 256 * 200
    noise = complex_noise(n, 1.0, rng)
    burst = np.zeros(n, dtype=complex)
    burst[256 * 50:256 * 60] = 1.0
    assert energy_statistic(noise + burst) > energy_statistic(noise) + 2.0


def test_box_mean_matches_a_direct_sum(rng):
    P = rng.random((12, 10))
    t = _box_mean(P, 3, 4)
    assert t.shape == (10, 7)
    assert t[2, 5] == pytest.approx(P[2:5, 5:9].mean())
    assert t[-1, -1] == pytest.approx(P[-3:, -4:].mean())


def test_tile_statistic_finds_a_narrow_burst_the_energy_detector_misses(rng):
    fs_hz, nfft = 20e6, 256
    n = nfft * 200
    noise = complex_noise(n, 1.0, rng)
    # tone 5 dB below the noise power in the whole band, on for 10 of 200 frames
    k = np.arange(nfft * 10)
    burst = np.zeros(n, dtype=complex)
    burst[nfft * 50:nfft * 60] = np.sqrt(0.3) * np.exp(2j * np.pi * 1e6 * k / fs_hz)
    clean = tile_statistic(noise, 10, 4)
    assert tile_statistic(noise + burst, 10, 4) > clean + 5
    assert energy_statistic(noise + burst) < energy_statistic(noise) + 2


def test_on_bin_tone_occupies_the_hann_main_lobe():
    # an on-bin tone through a Hann window lands in its bin and the two either side at
    # -6 dB; every other bin is a null, far more than 20 dB down
    fs_hz, nfft = 20e6, 256
    f_hz = 40 * fs_hz / nfft - fs_hz / 2
    iq = np.exp(2j * np.pi * f_hz * np.arange(nfft * 100) / fs_hz)
    iq += 1e-3 * np.random.default_rng(1).standard_normal(len(iq))
    assert occupied_bins(iq, 39, 2) == 3


def test_ofdm_burst_occupies_its_subcarriers_and_a_tone_does_not(rng):
    fs_hz = 20e6
    burst, _ = ofdm_bursts(fs_hz, 2e-3, 0.0, burst_s=2e-3, gap_s=1e-9, rng=rng, **WIFI_20MHZ)
    # one burst in 10 ms, so most cells are still noise and the median floor holds
    wifi = np.concatenate([np.zeros(100_000, dtype=complex), burst, np.zeros(60_000)])
    n = len(wifi)
    noise = complex_noise(n, 0.02, rng)
    # 52 x 312.5 kHz = 16.25 MHz is 208 bins of 78.1 kHz. The symbols have no edge
    # windowing, so their sinc skirts add a few dozen more bins within 20 dB.
    assert occupied_bins(wifi + noise, 39, 2) >= 200
    tone = np.exp(2j * np.pi * 1.3e6 * np.arange(n) / fs_hz)
    assert occupied_bins(tone + noise, 39, 2) <= 4


def test_noise_alone_occupies_only_the_peak_tile(rng):
    n = 256 * 781
    counts = [occupied_bins(complex_noise(n, 2.0, rng), 39, 2)
              for _ in range(20)]
    # the max tile is the noisiest pair of bins, so they usually pass; little else should
    assert max(counts) <= 6


def test_only_the_frames_of_the_peak_tile_are_counted(rng):
    fs_hz, nfft = 20e6, 256
    n = nfft * 781
    k = np.arange(nfft * 39)
    x = complex_noise(n, 0.02, rng)
    x[:len(k)] += np.exp(2j * np.pi * 1.3e6 * k / fs_hz)
    # a weaker Wi-Fi burst well after the tone, in frames the peak tile does not cover
    burst, _ = ofdm_bursts(fs_hz, 2e-3, 0.0, burst_s=2e-3, gap_s=1e-9, rng=rng, **WIFI_20MHZ)
    x[nfft * 400:nfft * 400 + len(burst)] += burst
    assert occupied_bins(x, 39, 2) <= 4


def _wifi_in_noise(rng, start, n, power, fc_hz=0.0):
    fs_hz = 20e6
    burst, _ = ofdm_bursts(fs_hz, 2e-3, fc_hz, burst_s=2e-3, gap_s=1e-9, rng=rng, **WIFI_20MHZ)
    x = complex_noise(n, 1.0, rng)
    x[start:start + len(burst)] += np.sqrt(power) * burst
    return x


def test_wideband_cells_flags_a_wifi_burst_and_little_else(rng):
    nfft = 256
    x = _wifi_in_noise(rng, nfft * 300, nfft * 781, 1.0)
    busy = wideband_cells(spectrogram(x, nfft))
    # the 2 ms burst covers frames 300 to 455 and bins 24 to 231 (+/-8.1 MHz); flags grow
    # by 16 frames and one sub-band each way, which covers the edges the averaging blurs
    assert busy[300:456, 24:232].all()
    assert np.count_nonzero(busy[:270]) + np.count_nonzero(busy[490:]) == 0


def test_a_narrow_burst_is_not_masked(rng):
    fs_hz, nfft = 20e6, 256
    n = nfft * 781
    x = complex_noise(n, 1.0, rng)
    k = np.arange(nfft * 39)
    x[nfft * 300:nfft * 339] += np.exp(2j * np.pi * 1.3e6 * k / fs_hz)
    assert not wideband_cells(spectrogram(x, nfft)).any()


def test_a_strong_narrow_burst_keeps_its_peak_bins(rng):
    # 40 dB over the noise in the whole band: the Hann leakage lifts its own sub-band, which
    # is flagged, but the bins of the tone stand far above that level and stay
    fs_hz, nfft = 20e6, 256
    n = nfft * 781
    x = complex_noise(n, 1.0, rng)
    k = np.arange(nfft * 39)
    x[nfft * 300:nfft * 339] += 100 * np.exp(2j * np.pi * 1.3e6 * k / fs_hz)
    P = spectrogram(x, nfft)
    peak = P[300:339].mean(axis=0).argmax()
    assert not wideband_cells(P)[300:339, peak - 1:peak + 2].any()


def test_masking_moves_the_peak_tile_off_the_wifi_frames(rng):
    # a weak tone through the whole capture, Wi-Fi on top of it for 2 ms: the tone plus
    # Wi-Fi frames hold the strongest tile until they are masked
    fs_hz, nfft = 20e6, 256
    n = nfft * 781
    x = _wifi_in_noise(rng, nfft * 300, n, 1.0)
    x += 0.5 * np.exp(2j * np.pi * 1.3e6 * np.arange(n) / fs_hz)
    assert occupied_bins(x, 39, 2) >= 100
    assert occupied_bins(x, 39, 2, mask_wideband=True) <= 6


def test_masking_drops_the_tile_statistic_of_wifi_alone(rng):
    # noise alone gives about 3.7 to 4.1 dB on a capture this size; the detection curves
    # threshold is 4.3 dB
    x = _wifi_in_noise(rng, 256 * 300, 256 * 781, 1.0)
    assert tile_statistic(x, 39, 2) > 6
    assert tile_statistic(x, 39, 2, mask_wideband=True) < 4.2


def test_local_level_of_noise_is_a_little_over_its_mean(rng):
    # the larger of two 8-frame medians sits a few percent over the mean
    level = local_level(spectrogram(complex_noise(256 * 400, 2.0, rng), 256))
    assert 2.0 < level.mean() < 2.3


def test_local_level_keeps_the_high_side_at_a_step():
    P = np.ones((100, 32))
    P[50:] = 4.0
    assert local_level(P)[50] == pytest.approx(np.full(32, 4.0))
    assert local_level(P[::-1])[49] == pytest.approx(np.full(32, 4.0))
    assert local_level(P)[40] == pytest.approx(np.ones(32))


def test_local_level_leaves_out_a_narrow_burst():
    P = np.ones((100, 32))
    P[:, 30:] = 100.0
    P[:, :2] = 100.0
    # four bins either side of the band edge are on: the median of nine wraps round and
    # still holds five quiet bins
    assert local_level(P) == pytest.approx(np.ones((100, 32)))


def test_local_level_follows_a_ripple_in_busy_bins():
    # every fourth bin twice as strong, as the OFDM subcarrier grid shows in the spectrogram
    P = np.ones((200, 32))
    P[:, ::4] = 2.0
    assert local_level(P)[:, ::4] == pytest.approx(np.ones((200, 8)))
    busy = np.ones(P.shape, dtype=bool)
    assert local_level(P, busy=busy) == pytest.approx(P)
    # too few busy frames to measure the ripple
    busy[20:] = False
    assert local_level(P, busy=busy)[:, ::4] == pytest.approx(np.ones((200, 8)))


def test_local_level_needs_an_odd_number_of_bins():
    with pytest.raises(ValueError, match="odd"):
        local_level(np.ones((10, 16)), n_bins=8)


def test_a_packet_over_wifi_keeps_its_margin_through_the_mask(rng):
    # per cell the tone is about 4 dB over the Wi-Fi and noise around it, inside the mask's
    # 15 dB keep limit, so its cells are flagged with the burst; blanking them to the noise
    # mean left about 3.5 dB, under the 4.3 dB threshold
    x = _wifi_in_noise(rng, 256 * 300, 256 * 781, 1.0) \
        + np.sqrt(0.05) * _tone_bursts(781, [(340, 39)])
    assert wideband_cells(spectrogram(x, 256))[340:379, 144:146].all()
    assert tile_statistic(x, 39, 2, mask_wideband=True) > 5.5


def test_wideband_cells_flags_wifi_on_most_of_the_capture(rng):
    # three 2 ms bursts cover about 60 % of the frames, so the median frame is a Wi-Fi frame.
    # Flags reach past a burst by the averaging, the growth and a few frames of hold
    nfft = 256
    x = _wifi_in_noise(rng, nfft * 100, nfft * 781, 1.0)
    for start in (260, 420):
        burst, _ = ofdm_bursts(20e6, 2e-3, 0.0, burst_s=2e-3, gap_s=1e-9, rng=rng,
                               **WIFI_20MHZ)
        x[nfft * start:nfft * start + len(burst)] += burst
    busy = wideband_cells(spectrogram(x, nfft))[:, 32:224]
    assert busy[100:256].all() and busy[260:416].all() and busy[420:576].all()
    assert np.count_nonzero(busy[:70]) + np.count_nonzero(busy[612:]) == 0


def test_local_floor_drops_the_bins_of_weak_wifi(rng):
    # a -13 dB burst left unmasked, as the mask leaves part of a burst this weak. A weak
    # tone in the same frames holds the peak tile, and against the capture's floor the
    # lifted Wi-Fi bins near the threshold count
    fs_hz, nfft = 20e6, 256
    k = np.arange(nfft * 39)
    plain, local = [], []
    for _ in range(10):
        x = _wifi_in_noise(rng, nfft * 300, nfft * 781, 0.05)
        x[nfft * 320:nfft * 359] += np.sqrt(0.1) * np.exp(2j * np.pi * 1.3e6 * k / fs_hz)
        plain.append(occupied_bins(x, 39, 2))
        local.append(occupied_bins(x, 39, 2, local_floor=True))
    assert np.mean(local) <= 6
    assert np.mean(local) < 0.8 * np.mean(plain)


def test_wideband_cells_flags_wifi_on_part_of_the_band(rng):
    # a channel 15 MHz off centre covers only bins 211 to 255 (6.9 MHz up), too little of
    # the band to move a whole-band median; the top 32 and 64-bin sub-bands are flagged and
    # grown by one sub-band, round the band edge too
    nfft = 256
    x = _wifi_in_noise(rng, nfft * 300, nfft * 781, 1.0, fc_hz=15e6)
    busy = wideband_cells(spectrogram(x, nfft))
    assert busy[300:456, 211:].all()
    assert not busy[:, 64:128].any()


def test_hold_keeps_runs_that_cross_the_rise_or_last_long():
    low = np.zeros((20, 3), dtype=bool)
    high = np.zeros_like(low)
    low[2:6, 0] = True
    high[4, 0] = True  # short run with a crossing: kept
    low[9:12, 0] = True  # short run, no crossing: dropped
    low[0:8, 1] = True  # long run, no crossing: kept
    low[3:7, 2] = low[12:16, 2] = True
    high[13, 2] = True  # only the second run of column 2 crosses
    out = _hold(high, low, min_run=8)
    want = np.zeros_like(low)
    want[2:6, 0] = want[0:8, 1] = want[12:16, 2] = True
    assert (out == want).all()


def test_wideband_cells_holds_a_weak_channel_off_centre(rng):
    # -5 dB over the noise, 15 MHz off centre: the top 32-bin sub-band rises by about 1.4
    # inside the burst, around the 1.45 it needs, so without the hold only patches of the
    # burst were flagged (NOTES.md, 2026-12-01)
    nfft = 256
    covered = []
    for _ in range(20):
        x = _wifi_in_noise(rng, nfft * 300, nfft * 781, 10 ** -0.5, fc_hz=15e6)
        covered.append(wideband_cells(spectrogram(x, nfft))[316:440, 224:].mean())
    assert min(covered) > 0.95


def test_a_masked_wifi_channel_off_centre_does_not_widen_a_tone(rng):
    # a weak tone inside the channel through the whole capture; tone plus Wi-Fi holds the
    # peak tile, and the burst adds its 45 bins to the count unless it is masked
    fs_hz, nfft = 20e6, 256
    n = nfft * 781
    x = _wifi_in_noise(rng, nfft * 300, n, 1.0, fc_hz=15e6)
    x += 0.5 * np.exp(2j * np.pi * 8.1e6 * np.arange(n) / fs_hz)
    assert occupied_bins(x, 39, 2) >= 30
    assert occupied_bins(x, 39, 2, mask_wideband=True, local_floor=True) <= 6


def test_wide_sub_bands_flag_a_weak_burst_that_fills_them(rng):
    # at -7 dB a 32-bin sub-band rises about 1.2, under its 1.45; wider ones catch it
    nfft = 256
    x = _wifi_in_noise(rng, nfft * 300, nfft * 781, 10 ** -0.7)
    busy = wideband_cells(spectrogram(x, nfft))
    assert busy[300:456, 24:232].mean() > 0.99


def test_strong_wifi_bins_in_a_grazed_sub_band_are_masked(rng):
    # at +10 dB the channel edge puts 8 strong bins (24 to 31) into a 32-bin sub-band whose
    # lower quartile stays at the noise, so a cap from that sub-band's own level keeps them
    nfft = 256
    x = _wifi_in_noise(rng, nfft * 300, nfft * 781, 10.0)
    busy = wideband_cells(spectrogram(x, nfft), sub_bands=((32, 1.45),))
    assert busy[300:456, 24:32].mean() > 0.99
    assert busy[300:456, 224:232].mean() > 0.99


def test_masking_covers_leakage_round_the_band_edge(rng):
    # a +10 dB channel just under +fs/2 leaks into the first bins, which the DFT puts next
    # to bin 255; left in, they form a two-bin tile above the 4.27 dB threshold
    stats = [tile_statistic(_wifi_in_noise(rng, 256 * 300, 256 * 781, 10.0, fc_hz=15e6),
                            39, 2, mask_wideband=True) for _ in range(6)]
    assert max(stats) < 4.27


def _tone_bursts(n_frames_total, bursts, f_hz=1.3e6, fs_hz=20e6, nfft=256):
    """Unit tone switched on for each (first_frame, n_frames) in bursts."""
    iq = np.zeros(nfft * n_frames_total, dtype=complex)
    for f0, length in bursts:
        k = np.arange(nfft * f0, nfft * (f0 + length))
        iq[k] = np.exp(2j * np.pi * f_hz * k / fs_hz)
    return iq


@pytest.mark.parametrize("length", [39, 120])
def test_burst_frames_measures_a_tone_burst(rng, length):
    # tone about 30 dB over the noise in its own bins, so the length is close to exact
    iq = _tone_bursts(781, [(300, length)]) + complex_noise(256 * 781, 0.1, rng)
    assert burst_frames(iq, 39, 2) == pytest.approx(length, abs=2)


def test_burst_frames_of_a_continuous_tone_is_the_window(rng):
    iq = _tone_bursts(781, [(0, 781)]) + complex_noise(256 * 781, 0.1, rng)
    assert burst_frames(iq, 39, 2, window=256) == pytest.approx(256, rel=0.03)
    assert burst_frames(iq, 39, 2, window=128) == pytest.approx(128, rel=0.03)


def test_burst_frames_reads_a_long_burst_short_at_low_snr(rng):
    # about 13 dB over the noise in its bins: the peak tile is the luckiest of hundreds
    # along the tone, so the level it gives is high and the length comes out low
    iq = _tone_bursts(781, [(0, 781)]) + complex_noise(256 * 781, 10.0, rng)
    assert 0.75 * 256 < burst_frames(iq, 39, 2) < 0.97 * 256


def test_burst_frames_counts_only_the_part_inside_the_capture(rng):
    # the burst starts before the capture does: only its last 50 frames were recorded
    iq = _tone_bursts(781, [(0, 50)]) + complex_noise(256 * 781, 10.0, rng)
    assert burst_frames(iq, 39, 2) == pytest.approx(50, abs=4)


def test_burst_frames_leaves_out_a_packet_outside_the_window(rng):
    # the next packet in the same bins starts 200 frames later, past the 128 frames the
    # window reaches after the tile centre
    iq = _tone_bursts(781, [(300, 39), (500, 39)]) + complex_noise(256 * 781, 10.0, rng)
    assert burst_frames(iq, 39, 2) == pytest.approx(39, abs=4)


def test_tile_bank_gives_the_tile_statistic_of_each_tile(rng):
    wifi, _ = ofdm_bursts(20e6, 4e-3, fc_hz=0.0, burst_s=1e-3, gap_s=1e-3, rng=rng,
                          **WIFI_20MHZ)
    iq = wifi[:256 * 312] + 0.2 * _tone_bursts(312, [(100, 39)]) + complex_noise(256 * 312, 1.0, rng)
    tiles = [(10, 1), (39, 2), (156, 4)]
    for mask in (False, True):
        got = tile_bank_statistic(iq, tiles, mask_wideband=mask)
        want = [tile_statistic(iq, f, b, mask_wideband=mask) for f, b in tiles]
        assert got == pytest.approx(want)


def test_bank_thresholds_of_identical_tiles_is_one_quantile(rng):
    x = rng.standard_normal(1000)
    thr = bank_thresholds(np.column_stack([x, x, x]), 0.01)
    assert thr == pytest.approx([np.quantile(x, 0.99)] * 3)


def test_bank_thresholds_hold_the_rate_over_independent_tiles(rng):
    stats = rng.standard_normal((4000, 8))
    thr = bank_thresholds(stats, 0.02)
    assert 0.02 - 5 / 4000 <= np.mean((stats > thr).any(axis=1)) <= 0.02
    # each tile alone is held well under 0.02, close to 0.02 / 8
    assert np.all(thr > np.quantile(stats, 0.995, axis=0))


def test_bank_thresholds_need_enough_noise_captures(rng):
    with pytest.raises(ValueError):
        bank_thresholds(rng.standard_normal((50, 4)), 0.01)


@pytest.fixture(scope="module")
def bank_thr():
    # 200 frame captures, enough for the 156 frame tiles
    noise_rng = np.random.default_rng(11)
    h0 = [tile_bank_statistic(complex_noise(256 * 200, 1.0, noise_rng)) for _ in range(200)]
    return bank_thresholds(h0, 0.05)


@pytest.mark.parametrize("length", [10, 156])
def test_bank_picks_a_tile_as_long_as_the_burst(rng, bank_thr, length):
    iq = np.sqrt(0.1) * _tone_bursts(200, [(20, length)]) + complex_noise(256 * 200, 1.0, rng)
    margin = tile_bank_statistic(iq) - bank_thr
    assert TILE_BANK[margin.argmax()][0] == length


def test_bank_detects_a_long_weak_burst_the_packet_tile_misses(rng, bank_thr):
    # 2 ms on one channel, a few dB over the noise in each of its cells: the 39 frame tile
    # averages too few frames to lift it past its threshold as often
    i = TILE_BANK.index((39, 2))
    margins = np.array([
        tile_bank_statistic(np.sqrt(0.003) * _tone_bursts(200, [(20, 156)])
                            + complex_noise(256 * 200, 1.0, rng)) - bank_thr
        for _ in range(40)])
    assert np.mean(margins.max(axis=1) > 0) >= 0.6
    assert np.mean(margins[:, i] > 0) <= 0.35


def test_quiet_level_of_a_continuous_tone_is_near_one(rng):
    iq = _tone_bursts(781, [(0, 781)]) + complex_noise(256 * 781, 0.1, rng)
    assert quiet_level(iq, 156, 1) > 0.9


def test_quiet_level_of_a_dwell_long_burst_that_comes_back_is_near_zero(rng):
    # on the channel in dwells 1, 3 and 5 of a 2 ms dwell link: summed over the capture it
    # reads 468 frames, and every side of every burst holds another, but a dwell of noise
    # lies between them
    iq = _tone_bursts(781, [(0, 156), (312, 156), (624, 156)]) \
        + complex_noise(256 * 781, 0.1, rng)
    assert burst_frames(iq, 156, 1, window=781) == pytest.approx(468, rel=0.05)
    assert abs(quiet_level(iq, 156, 1)) < 0.05


def test_quiet_level_finds_the_gap_before_the_tile(rng):
    # the only noise stretch long enough lies before the tile
    iq = _tone_bursts(781, [(250, 531)]) + complex_noise(256 * 781, 0.1, rng)
    assert abs(quiet_level(iq, 156, 1)) < 0.05


def test_quiet_level_needs_a_stretch_outside_the_tile(rng):
    # 156 frames of tile and 39 of guard each side leave nothing of 200 frames
    iq = complex_noise(256 * 200, 1.0, rng)
    with pytest.raises(ValueError, match="no stretch"):
        quiet_level(iq, 156, 1)


@pytest.fixture(scope="module")
def bank_thr_400():
    # 400 frame captures, room for the quiet test round a 156 frame tile. The mask flags
    # nothing in noise alone, so unmasked noise statistics give the masked thresholds
    noise_rng = np.random.default_rng(12)
    h0 = [tile_bank_statistic(complex_noise(256 * 400, 1.0, noise_rng)) for _ in range(100)]
    return bank_thresholds(h0, 0.05)


def test_bank_detect_finds_packets_that_hop(rng, bank_thr_400):
    iq = np.sqrt(0.1) * (_tone_bursts(400, [(50, 39)]) + _tone_bursts(400, [(250, 39)], 4.1e6)) \
        + complex_noise(256 * 400, 1.0, rng)
    assert bank_detect(iq, bank_thr_400, max_bins=16, quiet_max=0.0) == (39, 1)


def test_bank_detect_rejects_a_carrier_the_bank_alone_detects(rng, bank_thr_400):
    iq = np.sqrt(0.01) * _tone_bursts(400, [(0, 400)]) + complex_noise(256 * 400, 1.0, rng)
    assert (tile_bank_statistic(iq, mask_wideband=True) > bank_thr_400).any()
    assert bank_detect(iq, bank_thr_400, max_bins=16, quiet_max=0.0) is None


def test_bank_detect_rejects_wifi(rng, bank_thr_400):
    iq = _wifi_in_noise(rng, 100, 256 * 400, 1.0)
    assert bank_detect(iq, bank_thr_400, max_bins=16, quiet_max=0.0) is None


def test_width_limit_rejects_the_edge_of_a_wifi_channel(rng, bank_thr_400):
    # 1.5 MHz of the channel inside the capture, too little of it for the mask to flag
    xs = [_wifi_in_noise(rng, 256 * 100, 256 * 400, 1.0, fc_hz=16.8e6) for _ in range(12)]
    passed = {m: sum(bank_detect(x, bank_thr_400, max_bins=m, quiet_max=0.0, edge_max=np.inf)
                     is not None for x in xs) for m in (16, 40)}
    assert passed[40] >= 6
    assert passed[16] <= passed[40] / 2


def test_edge_level_of_a_tone_is_near_zero_up_to_half_a_megahertz_from_the_edge(rng):
    for f_hz in (-9.5e6, 1.3e6, 9.5e6):
        x = _tone_bursts(200, [(50, 39)], f_hz) + complex_noise(256 * 200, 1.0, rng)
        assert abs(edge_level(x, 39, 2)) < 0.05


@pytest.mark.parametrize("fc_hz", [-17e6, 17e6])
def test_edge_level_of_a_cut_wifi_channel_is_high(rng, fc_hz):
    # 1.3 MHz of the channel inside, 16 bins, whichever edge cuts it
    for _ in range(5):
        x = _wifi_in_noise(rng, 256 * 100, 256 * 400, 10.0, fc_hz)
        assert edge_level(x, 39, 2) > 0.2


def test_edge_level_is_one_for_a_tile_against_the_edge(rng):
    x = _tone_bursts(200, [(50, 39)], 9.95e6) + complex_noise(256 * 200, 1.0, rng)
    assert edge_level(x, 39, 1) == 1.0


def test_edge_level_sees_the_gap_before_a_strip_at_the_edge(rng):
    # a tone 8.7 MHz from the edge, on in the same frames as a strip about 7 dB weaker per bin
    x = _wifi_in_noise(rng, 0, 256 * 200, 1.0, 17e6) \
        + np.sqrt(0.05) * _tone_bursts(200, [(50, 39)], 1.3e6)
    assert edge_level(x, 39, 2) < 0.05


def test_bank_detect_rejects_a_strip_of_wifi_at_the_band_edge(rng, bank_thr_400):
    # 1.1 MHz of the channel inside, within the width limit
    xs = [_wifi_in_noise(rng, 256 * 100, 256 * 781, 1.0, fc_hz=17.2e6) for _ in range(12)]
    passed = {e: sum(bank_detect(x, bank_thr_400, max_bins=16, quiet_max=0.0, edge_max=e)
                     is not None for x in xs) for e in (0.2, np.inf)}
    assert passed[np.inf] >= 10
    assert passed[0.2] <= 1


def test_hann_var_factor_matches_noise_side_bins(rng):
    # means of 16 adjacent bins over 39 frames, as side_tile_db takes them
    P = spectrogram(complex_noise(256 * 780, 1.0, rng), 256)
    m = P.reshape(20, 39, 16, 16).mean(axis=(1, 3))
    assert m.std() == pytest.approx(np.sqrt(HANN_VAR_FACTOR / (16 * 39)), rel=0.1)


def test_side_tile_db_is_the_tile_statistic_in_most_noise(rng):
    d = np.array([tile_statistic(x, 39, 2) - side_tile_db(x, 39, 2)
                  for x in (complex_noise(256 * 400, 1.0, rng) for _ in range(100))])
    assert np.mean(d < 1e-9) >= 0.9
    assert d.max() < 0.8


def _continuous_wifi(rng, n_frames, power, fc_hz):
    wifi, _ = ofdm_bursts(20e6, n_frames * 256 / 20e6 + 2e-3, fc_hz, burst_s=2e-3,
                          gap_s=1e-9, rng=rng, **WIFI_20MHZ)
    return np.sqrt(power) * wifi[:256 * n_frames] + complex_noise(256 * n_frames, 1.0, rng)


def test_side_tile_db_drops_a_long_tile_on_weak_wifi(rng):
    # about 40 bins of the channel inside the capture at -9 dB per cell, on all the time, so
    # the mask has no quiet frames to compare with
    for _ in range(6):
        x = _continuous_wifi(rng, 400, 0.1, 15e6)
        assert side_tile_db(x, 156, 4, mask_wideband=True) \
            < tile_statistic(x, 156, 4, mask_wideband=True) - 0.2


def test_side_tile_db_does_not_wrap_round_the_band_edge(rng):
    # a tone in the lowest bins has no side below it; the Wi-Fi in the top bins is not one
    x = _continuous_wifi(rng, 400, 0.4, 15e6) + np.sqrt(0.05) * _tone_bursts(
        400, [(100, 39)], f_hz=-9.95e6)
    assert side_tile_db(x, 39, 1, mask_wideband=True) \
        == pytest.approx(tile_statistic(x, 39, 1, mask_wideband=True))


def test_side_tile_db_needs_room_for_the_sides(rng):
    with pytest.raises(ValueError, match="no room"):
        side_tile_db(complex_noise(256 * 100, 1.0, rng), 39, 2, nfft=32)


def test_bank_detect_rejects_weak_wifi_off_centre(rng, bank_thr_400):
    # the bank sees these 2 ms bursts, too weak for the mask, in about half the captures
    xs = [_wifi_in_noise(rng, 256 * 100, 256 * 400, 0.15, fc_hz=15e6) for _ in range(20)]
    seen = sum((tile_bank_statistic(x, mask_wideband=True) > bank_thr_400).any() for x in xs)
    assert seen >= 8
    assert sum(bank_detect(x, bank_thr_400, max_bins=16, quiet_max=0.0) is not None
               for x in xs) <= 2


def _comb(n_frames_total, first_frame, length, first_bin=90, n_tones=6):
    """Unit tones three bins apart from first_bin bins above the centre, all switched on
    together: a narrowband emitter about 18 bins wide."""
    return sum(_tone_bursts(n_frames_total, [(first_frame, length)],
                            f_hz=(first_bin + 3 * k) * 20e6 / 256) for k in range(n_tones))


def test_span_leaves_out_an_emitter_away_from_the_tile(rng):
    # the comb sits about 70 bins above the tone and is on in the same frames
    iq = np.sqrt(0.1) * _tone_bursts(400, [(50, 39)]) + np.sqrt(0.02) * _comb(400, 50, 39) \
        + complex_noise(256 * 400, 1.0, rng)
    assert occupied_bins(iq, 39, 1) >= 18
    assert occupied_bins(iq, 39, 1, span=16) <= 4


def test_span_still_counts_wifi_under_the_tile(rng):
    x = _wifi_in_noise(rng, 256 * 300, 256 * 781, 1.0)
    assert occupied_bins(x, 39, 2, span=16) >= 30


def test_bank_detect_keeps_a_packet_beside_another_emitter(rng, bank_thr_400):
    iq = np.sqrt(0.1) * (_tone_bursts(400, [(50, 39)]) + _tone_bursts(400, [(250, 39)], 4.1e6)) \
        + np.sqrt(0.02) * _comb(400, 50, 39) + complex_noise(256 * 400, 1.0, rng)
    assert bank_detect(iq, bank_thr_400, max_bins=16, quiet_max=0.0) == (39, 1)


def test_spectrogram_cache_follows_the_capture_not_the_array(rng):
    x = _wifi_in_noise(rng, 256 * 100, 256 * 400, 1.0)
    P, _ = _spectrogram_and_floor(x, 256, True)
    P[:] = 0
    assert _spectrogram_and_floor(x, 256, True)[0].min() > 0
    assert np.array_equal(_spectrogram_and_floor(x, 256, False)[0], spectrogram(x, 256))
    x *= 2
    assert np.allclose(_spectrogram_and_floor(x, 256, False)[0], 4 * spectrogram(x / 2, 256))
