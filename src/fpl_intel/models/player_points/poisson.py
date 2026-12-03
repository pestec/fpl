"""Expected FPL "per N events" points under a Poisson count, in closed form.

FPL scores some events per block (1 point per 3 saves, -1 per 2 goals conceded), so the expected
points are ``E[floor(N / k)]`` for ``N ~ Poisson(mu)``, which is less than ``mu / k``. Using

    floor(N / k) = (N - (N mod k)) / k

and the roots-of-unity filter for ``P(N = r mod k)`` with ``theta_j = 2 pi j / k``::

    P(N = r mod k) = (1/k) * sum_{j=0}^{k-1} exp(mu (cos theta_j - 1))
                             * cos(mu sin theta_j - r theta_j)
    E[floor(N/k)]  = (mu - sum_{r=1}^{k-1} r P(N = r mod k)) / k

This is exact (no truncation) and a plain Polars expression. ``k = 2`` reduces to
``(mu - (1 - exp(-2 mu)) / 2) / 2``.
"""

from __future__ import annotations

import math

import polars as pl


def residue_prob(mu: pl.Expr, k: int, r: int) -> pl.Expr:
    """P(N = r mod k) for N ~ Poisson(mu)."""
    if k < 1 or not 0 <= r < k:
        raise ValueError(f"need k >= 1 and 0 <= r < k, got k={k}, r={r}")
    terms = []
    for j in range(k):
        theta = 2.0 * math.pi * j / k
        terms.append(
            (mu * (math.cos(theta) - 1.0)).exp() * (mu * math.sin(theta) - r * theta).cos()
        )
    return pl.sum_horizontal(terms) / k


def expected_floor_div(mu: pl.Expr, k: int) -> pl.Expr:
    """E[floor(N / k)] for N ~ Poisson(mu), mu >= 0 (exact)."""
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise ValueError(f"k must be an int >= 1, got {k!r}")
    if k == 1:
        return mu
    remainder = pl.sum_horizontal([r * residue_prob(mu, k, r) for r in range(1, k)])
    return ((mu - remainder) / k).clip(lower_bound=0.0)
