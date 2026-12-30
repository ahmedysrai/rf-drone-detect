import numpy as np
import pytest

from rfdrone import scan
from rfdrone.classify import BLUETOOTH, LINK
from rfdrone.detect import tile_bank_statistic
from rfdrone.links import BT_BR, BT_CHANNELS_HZ, bluetooth_br, fhss_control
from rfdrone.noise import complex_noise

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
