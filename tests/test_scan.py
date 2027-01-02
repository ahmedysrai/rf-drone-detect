import numpy as np
import pytest

from rfdrone import scan
from rfdrone.classify import BLUETOOTH, LINK
from rfdrone.detect import tile_bank_statistic
from rfdrone.links import BT_BR, BT_CHANNELS_HZ, bluetooth_br, fhss_control
from rfdrone.noise import complex_noise
from rfdrone.spectro import spectrogram

N = scan.BLOCK


@pytest.fixture
def rng():
    return np.random.default_rng(6)


def _link(rng, power=0.1):
    iq, hops = fhss_control(scan.FS_HZ, 10e-3, np.arange(-8, 9) * 1e6, dwell_s=2e-3,
                            packet_s=0.5e-3, sym_rate_hz=250e3, dev_hz=50e3, rng=rng)
    return np.sqrt(power) * iq + complex_noise(N, 1.0, rng), hops


def _write(path, iq, dtype, scale):
    np.round(scale * iq.astype(np.complex64).view(np.float32)).astype(dtype).tofile(path)


def test_scan_block_puts_the_link_on_one_of_its_packets(rng):
    for _ in range(5):
        iq, hops = _link(rng)
        start_s, freq_hz, label = scan.scan_block(iq)
        assert label == LINK
        near = (np.abs(hops[:, 0] / scan.FS_HZ - start_s) < 0.5e-3) \
            & (np.abs(hops[:, 1] - freq_hz) < 0.2e6)
        assert near.any()


def test_scan_block_finds_a_link_beside_the_receiver_dc_spike(rng):
    # the spike is 13 dB over the packet, so without the mean taken off it is the only tile
    iq, _ = _link(rng)
    assert scan.scan_block(iq + 1.4)[2] == LINK


def test_scan_block_gives_none_for_a_dropout(rng):
    iq = _link(rng)[0]
    assert scan.scan_block(iq) is not None
    iq[N // 2 + 1000:] = 0
    assert scan.scan_block(iq) is None


def _roll_off(iq, order=3, cutoff_hz=7.5e6):
    f = np.fft.fftfreq(len(iq), 1 / scan.FS_HZ)
    return np.fft.ifft(np.fft.fft(iq) / np.sqrt(1 + (f / cutoff_hz) ** (2 * order)))


def test_flatten_levels_noise_behind_a_receiver_filter(rng):
    noise = [_roll_off(complex_noise(N + 2 * scan.MARGIN, 1.0, rng)) for _ in range(12)]
    shape = scan.noise_shape(noise[:6])
    level = np.mean([spectrogram(scan.flatten(x, shape), 256).mean(axis=0) for x in noise[6:]],
                    axis=0)
    # the filter takes 8 dB off at the band edge
    assert np.ptp(10 * np.log10(level)) < 1.0


def test_flatten_keeps_each_sample_in_its_place(rng):
    x = complex_noise(4 * scan.MARGIN, 1.0, rng)
    np.testing.assert_allclose(scan.flatten(x, np.full(256, 4.0)),
                               x[scan.MARGIN:-scan.MARGIN] / 2)


def test_noise_shape_leaves_out_a_carrier_and_short_bursts(rng):
    n = N + 2 * scan.MARGIN
    x = complex_noise(n, 1.0, rng) + np.exp(2j * np.pi * 0.2 * np.arange(n))
    # a wideband burst over the middle 8 MHz, on for half the time
    x[:n // 2] += _roll_off(complex_noise(n // 2, 10.0, rng), order=20, cutoff_hz=4e6)
    assert np.ptp(10 * np.log10(scan.noise_shape([x]))) < 2.0


def test_scan_finds_a_link_behind_a_receiver_filter(tmp_path, capsys, rng):
    iq = _roll_off(np.concatenate([_link(rng, 0.03)[0] for _ in range(6)]))
    path = tmp_path / "capture.cs8"
    _write(path, iq, np.int8, 12)
    scan.main([str(path)])
    assert "6 link" in capsys.readouterr().out.splitlines()[-1]


def test_scan_says_which_blocks_it_did_not_search(tmp_path, capsys, rng):
    iq = np.concatenate([_link(rng)[0] for _ in range(3)])
    iq[N + 5000:N + 9000] = 0
    path = tmp_path / "capture.cs8"
    _write(path, iq, np.int8, 12)
    scan.main([str(path)])
    total, skipped = capsys.readouterr().out.splitlines()[-2:]
    assert "2 link" in total
    assert skipped.startswith("1 of them not searched")


def _slow_wide_link(rng, n_blocks):
    """A link as wide as Bluetooth that starts two or three packets in a block."""
    iq, _ = fhss_control(scan.FS_HZ, n_blocks * 10e-3, np.arange(-8, 9) * 1e6, dwell_s=4e-3,
                         packet_s=1e-3, sym_rate_hz=500e3, dev_hz=100e3, rng=rng)
    return iq + complex_noise(n_blocks * N, 1.0, rng)


def test_scan_labels_a_slow_wide_link_from_the_blocks_around(tmp_path, capsys, rng):
    iq = _slow_wide_link(rng, 8)
    alone = [scan.scan_block(iq[i * N:(i + 1) * N])[2] for i in range(8)]
    assert alone.count(BLUETOOTH) >= 4
    path = tmp_path / "capture.cs8"
    _write(path, iq, np.int8, 12)
    scan.main([str(path)])
    assert "8 link" in capsys.readouterr().out.splitlines()[-1]


def test_scan_blocks_takes_no_context_from_a_block_with_a_dropout(monkeypatch):
    sizes = []
    monkeypatch.setattr(scan, "scan_block", lambda iq, context: sizes.append(len(context) // N))
    blocks = [np.ones(N + 2 * scan.MARGIN, dtype=complex) for _ in range(6)]
    blocks[3][5000:9000] = 0
    searched = [s for s, _ in scan.scan_blocks(blocks, np.ones(256))]
    assert searched == [True, True, True, False, True, True]
    assert sizes == [2, 3, 2, 2, 2]


def test_stored_thresholds_hold_the_false_alarm_rate(rng):
    # the mask flags nothing in noise alone, so the plain statistics do
    hits = [(tile_bank_statistic(complex_noise(N, 1.0, rng)) > scan.THRESHOLDS_DB).any()
            for _ in range(200)]
    assert np.sum(hits) <= 7


@pytest.mark.parametrize("fmt, dtype, scale", [("cs8", np.int8, 12), ("cs16", np.int16, 3000)])
def test_scan_reads_integer_files(tmp_path, capsys, rng, fmt, dtype, scale):
    # noise, then the link, then Bluetooth, then a tail shorter than a block
    bt, _ = bluetooth_br(scan.FS_HZ, 10e-3, BT_CHANNELS_HZ - 2441e6, slot_use=1.0,
                         rng=np.random.default_rng(1), **BT_BR)
    blocks = [complex_noise(N, 1.0, rng), _link(rng)[0], bt + complex_noise(N, 1.0, rng),
              complex_noise(1000, 1.0, rng)]
    path = tmp_path / f"capture.{fmt}"
    _write(path, np.concatenate(blocks), dtype, scale)
    scan.main([str(path), "--fc-mhz", "2441"])
    *found, total = capsys.readouterr().out.splitlines()
    assert total.startswith("3 blocks")
    times = [float(line.split()[0]) for line in found]
    assert [line.split()[-1] for line in found] == [LINK, BLUETOOTH]
    assert 0.01 <= times[0] < 0.02 <= times[1] < 0.03
    assert all(2431 < float(line.split()[2]) < 2451 for line in found)


def test_scan_asks_for_the_format_of_an_unknown_extension(tmp_path, capsys):
    with pytest.raises(SystemExit):
        scan.main([str(tmp_path / "capture.iq")])
    assert "--format" in capsys.readouterr().err
