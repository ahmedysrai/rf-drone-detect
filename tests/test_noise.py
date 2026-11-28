import numpy as np
import pytest

from rfdrone.noise import complex_noise


@pytest.mark.parametrize("power", [0.02, 1.0, 10.0])
def test_power_splits_evenly_between_real_and_imaginary(power):
    x = complex_noise(200_000, power, np.random.default_rng(1))
    # 200000 samples: standard error of each power estimate is well under 1 %
    assert np.mean(np.abs(x) ** 2) == pytest.approx(power, rel=0.02)
    assert np.var(x.real) == pytest.approx(power / 2, rel=0.02)
    assert np.var(x.imag) == pytest.approx(power / 2, rel=0.02)
    assert abs(np.mean(x.real * x.imag)) < 0.01 * power
