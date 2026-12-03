"""Closed-form E[floor(N / k)] for N ~ Poisson(mu) against a brute-force sum."""

from __future__ import annotations

import math

import polars as pl
import pytest

from fpl_intel.models.player_points.poisson import expected_floor_div, residue_prob

MUS = [0.0, 0.05, 0.4, 1.0, 1.37, 2.5, 4.0, 7.3]


def pmf(n: int, mu: float) -> float:
    return math.exp(-mu + n * math.log(mu) - math.lgamma(n + 1)) if mu > 0 else float(n == 0)


def brute_floor(mu: float, k: int) -> float:
    return sum((n // k) * pmf(n, mu) for n in range(200))


def evaluate(expr: pl.Expr) -> list[float]:
    return pl.DataFrame({"mu": MUS}).select(expr.alias("v"))["v"].to_list()


@pytest.mark.parametrize("k", [1, 2, 3, 4])
def test_expected_floor_div_matches_brute_force(k: int) -> None:
    got = evaluate(expected_floor_div(pl.col("mu"), k))
    assert got == pytest.approx([brute_floor(mu, k) for mu in MUS], abs=1e-12)


def test_k2_closed_form_and_below_mu_over_k() -> None:
    got = evaluate(expected_floor_div(pl.col("mu"), 2))
    want = [(mu - (1 - math.exp(-2 * mu)) / 2) / 2 for mu in MUS]
    assert got == pytest.approx(want, abs=1e-12)
    assert all(g <= mu / 2 + 1e-15 for g, mu in zip(got, MUS, strict=True))
    assert got[0] == 0.0


@pytest.mark.parametrize("k", [2, 3])
def test_residue_probs_sum_to_one_and_match_pmf(k: int) -> None:
    for r in range(k):
        got = evaluate(residue_prob(pl.col("mu"), k, r))
        want = [sum(pmf(n, mu) for n in range(r, 200, k)) for mu in MUS]
        assert got == pytest.approx(want, abs=1e-12)
    total = evaluate(pl.sum_horizontal([residue_prob(pl.col("mu"), k, r) for r in range(k)]))
    assert total == pytest.approx([1.0] * len(MUS), abs=1e-12)


@pytest.mark.parametrize("k", [0, -1, 1.5, True])
def test_bad_k_raises(k) -> None:
    with pytest.raises(ValueError, match="k must be"):
        expected_floor_div(pl.col("mu"), k)


def test_bad_residue_raises() -> None:
    with pytest.raises(ValueError, match="0 <= r < k"):
        residue_prob(pl.col("mu"), 3, 3)
