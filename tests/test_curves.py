"""The extra-sum-of-squares F test (stats.same_curve): one shared curve against one per line."""
import numpy as np
import pytest

from newt.stats import same_curve


def _line(slope, icpt, n=20, noise=0.2, seed=0):
    rng = np.random.default_rng(seed)
    x = np.linspace(0, 10, n)
    return x, icpt + slope * x + rng.normal(0, noise, n)


def test_same_line_is_not_different():
    r = same_curve("line", [_line(2, 1, seed=1), _line(2, 1, seed=2)])
    assert r.df == (2, 36)
    assert r.p > 0.05
    assert r.rss[0] >= r.rss[1]


def test_different_slopes_are_found():
    r = same_curve("line", [_line(2, 1, seed=1), _line(3, 1, seed=2)])
    assert r.p < 1e-6


def test_matches_the_formula():
    a, b = _line(2, 1, seed=3), _line(2.1, 1.5, seed=4)
    r = same_curve("line", [a, b])
    F = ((r.rss[0] - r.rss[1]) / 2) / (r.rss[1] / (40 - 4))
    assert r.F == pytest.approx(F)


def test_exponential_time_constants():
    x = np.linspace(0, 50, 40)
    rng = np.random.default_rng(5)
    fast = (x, 10 * np.exp(-x / 5) + rng.normal(0, 0.1, x.size))
    slow = (x, 10 * np.exp(-x / 12) + rng.normal(0, 0.1, x.size))
    assert same_curve("exp", [fast, slow]).p < 1e-6


def test_too_few_points_says_why():
    with pytest.raises(ValueError):
        same_curve("line", [([0, 1], [0, 1]), ([0, 1], [1, 2])])
