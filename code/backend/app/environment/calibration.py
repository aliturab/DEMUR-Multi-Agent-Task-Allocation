
from __future__ import annotations

import math
from functools import lru_cache

MAX_DECLARED = 4
_SIMPSON = 600
_SQRT2 = math.sqrt(2.0)
_G2 = 2.0 / math.sqrt(math.pi)


def _sf_h2(s: float) -> float:
    c = math.erfc(s / 2.0)
    return c * (2.0 - c)


def _g2(t: float) -> float:
    return _G2 * math.erf(t / 2.0) * math.exp(-t * t / 4.0)


def _simpson(f, s: float) -> float:
    if s <= 0.0:
        return 0.0
    h = s / _SIMPSON
    acc = f(0.0) + f(s)
    for i in range(1, _SIMPSON):
        acc += (4.0 if i % 2 else 2.0) * f(i * h)
    return acc * h / 3.0


def _sf_h(j: int, s: float) -> float:
    if j == 1:
        return math.erfc(s / _SQRT2)
    if j == 2:
        return _sf_h2(s)
    if j == 3:
        return _sf_h2(s) + _simpson(lambda t: _g2(t) * math.erfc((s - t) / _SQRT2), s)
    if j == 4:
        return _sf_h2(s) + _simpson(lambda t: _g2(t) * _sf_h2(s - t), s)
    raise ValueError(f"no closed form for {j} half-normal terms (at most {MAX_DECLARED})")


def null_sf(d: int, s: float) -> float:
    if not 1 <= d <= MAX_DECLARED:
        raise ValueError(f"declared required tags must be 1..{MAX_DECLARED}, got {d}")
    return sum(math.comb(d, j) * _sf_h(j, s) for j in range(1, d + 1)) / 2.0 ** d


def null_isf(d: int, p: float) -> float:
    if not 0.0 < p < 1.0 - 0.5 ** d:
        raise ValueError(f"tail probability {p} outside (0, P(S_{d} > 0))")
    lo, hi = 0.0, 1.0
    while null_sf(d, hi) > p:
        lo, hi = hi, 2.0 * hi
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if null_sf(d, mid) > p:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-12:
            break
    return 0.5 * (lo + hi)


def alpha_spent(n: int, alpha: float) -> float:
    return 6.0 * alpha / (math.pi ** 2 * n * n)


@lru_cache(maxsize=None)
def _std_threshold(d: int, n: int, alpha: float) -> float:
    return null_isf(d, alpha_spent(n, alpha))


def calibrated_threshold(sigma: float, n_required: int, n_declared: int, n: int, alpha: float) -> float:
    if sigma <= 0.0:
        raise ValueError("the calibrated rule needs the audit noise sigma > 0")
    if n < 1:
        raise ValueError(f"audit index starts at 1, got {n}")
    if n_declared == 0:
        return math.inf
    return sigma * _std_threshold(n_declared, n, alpha) / n_required


def count_null_max(sigma: float, tau: float, r_min: int, r_max: int) -> tuple[float, int, int]:
    if sigma <= 0.0:
        raise ValueError("the count rule needs the audit noise sigma > 0")
    if not 1 <= r_min <= r_max <= MAX_DECLARED:
        raise ValueError(f"required tags must satisfy 1 <= min <= max <= {MAX_DECLARED}")
    return max((null_sf(d, r * tau / sigma), r, d)
               for r in range(r_min, r_max + 1) for d in range(1, r + 1))


@lru_cache(maxsize=None)
def count_sprt_boundary(sigma: float, tau: float, alpha: float, q1: float,
                        r_min: int, r_max: int) -> tuple[float, float, float]:
    p0 = count_null_max(sigma, tau, r_min, r_max)[0]
    if not p0 < q1 < 1.0:
        raise ValueError(f"the count rule needs p0 = {p0:.6f} < q1 < 1, got q1 = {q1}")
    if not 0.0 < alpha < 1.0:
        raise ValueError(f"alpha must lie in (0, 1), got {alpha}")
    l1, l0 = math.log(q1 / p0), math.log((1.0 - p0) / (1.0 - q1))
    return p0, math.log(1.0 / alpha) / (l1 + l0), l0 / (l1 + l0)
