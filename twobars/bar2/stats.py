"""Agreement and judge-bias statistics, ported from judgeaudit to Python.

Source: judgeaudit (Rust CLI), files src/stats/agreement.rs, src/stats/bootstrap.rs,
src/stats/descriptive.rs, src/stats/correlation.rs, src/bias.rs, and src/gate.rs at commit
2af819bde9090492362f85899761fd302a044474. judgeaudit is dual-licensed MIT OR Apache-2.0,
Copyright (c) 2026 Nnaemeka Egbuhuzor; this port is used under the MIT terms. judgeaudit
is not public yet: the golden values in tests/test_stats.py were captured from its binary on
2026-12-08 and are fixed there, so the port is checked without it.

The port keeps judgeaudit's numerics so the two agree to the last bit on the same input:
- ChaCha20 random stream seeded like rand_core's `seed_from_u64` (PCG32 key fill), 64-bit
  draws from consecutive keystream words, Lemire's unbiased `below(n)`;
- one stream per statistic from `derive_seed(seed, label)` (FNV-1a 64 of the label, xor,
  SplitMix64 finalizer), labels such as "kappa/<criterion>/<judge>";
- percentile intervals with type-7 quantiles, undefined replicates dropped and counted;
- sequential left-to-right float sums (Python's built-in sum compensates, so it is not used).
An optional test runs the judgeaudit binary, when it is on PATH, and compares results.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

MASK64 = (1 << 64) - 1
MASK32 = 0xFFFFFFFF
CHACHA_CONST = np.array([0x61707865, 0x3320646E, 0x79622D32, 0x6B206574], dtype=np.uint32)
DEFAULT_RESAMPLES = 2000
DEFAULT_LEVEL = 0.95
EPSILON = 2.220446049250313e-16  # f64::EPSILON


class Undefined(Exception):  # noqa: N818 - mirrors judgeaudit's type name
    """A statistic with no value for this input, with the reason."""


# ---------------------------------------------------------------------------- sums


def fsum_seq(xs: Sequence[float]) -> float:
    t = 0.0
    for x in xs:
        t += x
    return t


def mean(xs: Sequence[float]) -> float:
    if len(xs) == 0:
        raise Undefined("no data")
    return _finite(fsum_seq(xs) / len(xs), "mean")


def sum_sq_dev(xs: Sequence[float]) -> float:
    if len(xs) == 0:
        return 0.0
    m = fsum_seq(xs) / len(xs)
    return fsum_seq([(x - m) * (x - m) for x in xs])


def sample_variance(xs: Sequence[float]) -> float:
    if len(xs) < 2:
        raise Undefined(f"needs at least 2 values, found {len(xs)}")
    return _finite(sum_sq_dev(xs) / (len(xs) - 1), "sample variance")


def quantile_sorted(sorted_xs: Sequence[float], p: float) -> float:
    if len(sorted_xs) == 0:
        raise Undefined("no data")
    p = min(max(p, 0.0), 1.0)
    h = (len(sorted_xs) - 1) * p
    lo = math.floor(h)
    hi = min(lo + 1, len(sorted_xs) - 1)
    frac = h - lo
    return _finite(sorted_xs[lo] + frac * (sorted_xs[hi] - sorted_xs[lo]), "quantile")


def _finite(x: float, what: str) -> float:
    if math.isfinite(x):
        return x
    raise Undefined(f"no variation: {what} is not finite for this input")


# ---------------------------------------------------------------------------- random


def derive_seed(seed: int, label: str) -> int:
    h = 0xCBF29CE484222325
    for b in label.encode("utf-8"):
        h ^= b
        h = (h * 0x100000001B3) & MASK64
    z = (seed ^ h) & MASK64
    z = (z + 0x9E3779B97F4A7C15) & MASK64
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
    return z ^ (z >> 31)


def pcg32_key(state: int) -> np.ndarray:
    """rand_core::SeedableRng::seed_from_u64: eight PCG32 outputs become the ChaCha key."""
    mul, inc = 6364136223846793005, 11634580027462260723
    words = []
    for _ in range(8):
        state = (state * mul + inc) & MASK64
        xorshifted = (((state >> 18) ^ state) >> 27) & MASK32
        rot = state >> 59
        words.append(((xorshifted >> rot) | (xorshifted << ((-rot) & 31))) & MASK32)
    return np.array(words, dtype=np.uint32)


def _rotl(v: np.ndarray, n: int) -> np.ndarray:
    return (v << np.uint32(n)) | (v >> np.uint32(32 - n))


def chacha20_blocks(key: np.ndarray, counter: int, n: int) -> np.ndarray:
    """n consecutive ChaCha20 blocks (stream 0) as a flat array of 16n u32 words."""
    ctr = np.arange(counter, counter + n, dtype=np.uint64)
    s = np.empty((16, n), dtype=np.uint32)
    s[0:4] = CHACHA_CONST[:, None]
    s[4:12] = key[:, None]
    s[12] = (ctr & np.uint64(MASK32)).astype(np.uint32)
    s[13] = (ctr >> np.uint64(32)).astype(np.uint32)
    s[14] = 0
    s[15] = 0
    x = [s[i].copy() for i in range(16)]

    def qr(a: int, b: int, c: int, d: int) -> None:
        x[a] = x[a] + x[b]
        x[d] = _rotl(x[d] ^ x[a], 16)
        x[c] = x[c] + x[d]
        x[b] = _rotl(x[b] ^ x[c], 12)
        x[a] = x[a] + x[b]
        x[d] = _rotl(x[d] ^ x[a], 8)
        x[c] = x[c] + x[d]
        x[b] = _rotl(x[b] ^ x[c], 7)

    for _ in range(10):
        qr(0, 4, 8, 12)
        qr(1, 5, 9, 13)
        qr(2, 6, 10, 14)
        qr(3, 7, 11, 15)
        qr(0, 5, 10, 15)
        qr(1, 6, 11, 12)
        qr(2, 7, 8, 13)
        qr(3, 4, 9, 14)
    out = np.stack(x) + s
    return out.T.reshape(-1)


class SeededRng:
    """judgeaudit's SeededRng: ChaCha20Rng::seed_from_u64(seed)."""

    BLOCKS_PER_REFILL = 64

    def __init__(self, seed: int, key: np.ndarray | None = None) -> None:
        self.key = pcg32_key(seed & MASK64) if key is None else key
        self.counter = 0
        self.buf: list[int] = []
        self.pos = 0

    @classmethod
    def derived(cls, seed: int, label: str) -> SeededRng:
        return cls(derive_seed(seed, label))

    def next_u32(self) -> int:
        if self.pos >= len(self.buf):
            words = chacha20_blocks(self.key, self.counter, self.BLOCKS_PER_REFILL)
            self.counter += self.BLOCKS_PER_REFILL
            self.buf = [int(w) for w in words]
            self.pos = 0
        w = self.buf[self.pos]
        self.pos += 1
        return w

    def next_u64(self) -> int:
        lo = self.next_u32()
        hi = self.next_u32()
        return (hi << 32) | lo

    def uniform(self) -> float:
        return (self.next_u64() >> 11) * (1.0 / (1 << 53))

    def below(self, n: int) -> int:
        if n <= 1:
            return 0
        product = self.next_u64() * n
        low = product & MASK64
        if low < n:
            threshold = ((1 << 64) - n) % n
            while low < threshold:
                product = self.next_u64() * n
                low = product & MASK64
        return product >> 64

    def resample_indices(self, n: int) -> list[int]:
        return [self.below(n) for _ in range(n)]


# ---------------------------------------------------------------------------- bootstrap


@dataclass(frozen=True)
class Interval:
    lower: float
    upper: float
    level: float
    replicates: int
    undefined_replicates: int

    def contains(self, x: float) -> bool:
        return self.lower <= x <= self.upper

    def within(self, lo: float, hi: float) -> bool:
        return lo <= self.lower and self.upper <= hi


@dataclass(frozen=True)
class Estimate:
    point: float | None
    ci: Interval | None
    point_undefined: str | None = None
    ci_undefined: str | None = None


def percentile_interval(values: list[float], level: float) -> tuple[float, float]:
    if not values:
        raise Undefined("no data")
    values.sort()
    tail = (1.0 - level) / 2.0
    return quantile_sorted(values, tail), quantile_sorted(values, 1.0 - tail)


def bootstrap(
    n_units: int,
    label: str,
    statistic: Callable[[list[int]], float],
    resamples: int = DEFAULT_RESAMPLES,
    seed: int = 1,
    level: float = DEFAULT_LEVEL,
) -> Interval:
    if n_units == 0:
        raise Undefined("no data")
    if resamples == 0:
        raise Undefined("invalid input: bootstrap needs at least one resample")
    if not 0.0 < level < 1.0:
        raise Undefined(f"invalid input: confidence level must be in (0, 1), got {level}")
    rng = SeededRng.derived(seed, label)
    values: list[float] = []
    undefined = 0
    for _ in range(resamples):
        idx = rng.resample_indices(n_units)
        try:
            v = statistic(idx)
        except Undefined:
            undefined += 1
            continue
        if math.isfinite(v):
            values.append(v)
        else:
            undefined += 1
    if not values:
        raise Undefined("no variation: the statistic was undefined in every bootstrap replicate")
    replicates = len(values)
    lo, hi = percentile_interval(values, level)
    return Interval(lo, hi, level, replicates, undefined)


def estimate(point: Callable[[], float], ci: Callable[[], Interval]) -> Estimate:
    p = pu = c = cu = None
    try:
        p = point()
    except Undefined as e:
        pu = str(e)
    try:
        c = ci()
    except Undefined as e:
        cu = str(e)
    return Estimate(p, c, pu, cu)


# ---------------------------------------------------------------------------- agreement


def disagreement(weighting: str, a: float, b: float) -> float:
    if weighting == "unweighted":
        return 0.0 if a == b else 1.0
    if weighting == "linear":
        return abs(a - b)
    if weighting == "quadratic":
        return (a - b) * (a - b)
    raise ValueError(weighting)


def cohen_kappa_table(table: list[list[float]], values: list[float], weighting: str) -> float:
    q = len(values)
    if len(table) != q or any(len(r) != q for r in table):
        raise Undefined(f"invalid input: contingency table must be {q} x {q}")
    n = fsum_seq([c for row in table for c in row])
    if n <= 0.0:
        raise Undefined("no data")
    rows = [fsum_seq(r) / n for r in table]
    cols = [fsum_seq([r[j] for r in table]) / n for j in range(q)]
    observed = 0.0
    expected = 0.0
    for i in range(q):
        for j in range(q):
            d = disagreement(weighting, values[i], values[j])
            observed += d * table[i][j] / n
            expected += d * rows[i] * cols[j]
    if expected <= EPSILON:
        raise Undefined(
            "no variation: expected disagreement is zero: both raters used a single, "
            "identical category"
        )
    return _finite(1.0 - observed / expected, "Cohen's kappa")


def cohen_kappa(pairs: Sequence[tuple[float, float]], weighting: str = "unweighted") -> float:
    if len(pairs) == 0:
        raise Undefined("no data")
    values = sorted({v for p in pairs for v in p})
    pos = {v: i for i, v in enumerate(values)}
    q = len(values)
    table = [[0.0] * q for _ in range(q)]
    for a, b in pairs:
        table[pos[a]][pos[b]] += 1.0
    return cohen_kappa_table(table, values, weighting)


def kappa_estimate(
    pairs: list[tuple[float, float]],
    criterion: str,
    judge_id: str,
    weighting: str = "quadratic",
    resamples: int = DEFAULT_RESAMPLES,
    seed: int = 1,
    level: float = DEFAULT_LEVEL,
) -> Estimate:
    """Judge versus human kappa with judgeaudit's gate interval ("kappa/<crit>/<judge>")."""
    return estimate(
        lambda: cohen_kappa(pairs, weighting),
        lambda: bootstrap(
            len(pairs),
            f"kappa/{criterion}/{judge_id}",
            lambda idx: cohen_kappa([pairs[i] for i in idx], weighting),
            resamples,
            seed,
            level,
        ),
    )


# ---------------------------------------------------------------------------- bias


def leniency(
    judge: Sequence[float],
    human: Sequence[float],
    criterion: str,
    judge_id: str,
    resamples: int = DEFAULT_RESAMPLES,
    seed: int = 1,
    level: float = DEFAULT_LEVEL,
) -> Estimate:
    diffs = [j - h for j, h in zip(judge, human, strict=True)]
    return estimate(
        lambda: mean(diffs),
        lambda: bootstrap(
            len(diffs),
            f"leniency/{criterion}/{judge_id}",
            lambda idx: mean([diffs[i] for i in idx]),
            resamples,
            seed,
            level,
        ),
    )


def _check_pair(x: Sequence[float], y: Sequence[float], needed: int) -> None:
    if len(x) != len(y):
        raise Undefined(f"invalid input: paired samples differ in length ({len(x)} vs {len(y)})")
    if not all(math.isfinite(v) for v in list(x) + list(y)):
        raise Undefined("invalid input: values must be finite numbers")
    if len(x) < needed:
        raise Undefined(f"needs at least {needed} paired observations, found {len(x)}")


def ols_slope(x: Sequence[float], y: Sequence[float]) -> float:
    _check_pair(x, y, 2)
    n = float(len(x))
    mx = fsum_seq(x) / n
    my = fsum_seq(y) / n
    sxx = sum_sq_dev(x)
    if sxx <= 0.0:
        raise Undefined("no variation: the predictor is constant")
    sxy = fsum_seq([(a - mx) * (b - my) for a, b in zip(x, y, strict=True)])
    return _finite(sxy / sxx, "OLS slope")


def average_ranks(x: Sequence[float]) -> list[float]:
    order = sorted(range(len(x)), key=lambda i: x[i])
    ranks = [0.0] * len(x)
    start = 0
    while start < len(order):
        end = start + 1
        while end < len(order) and x[order[end]] == x[order[start]]:
            end += 1
        avg = (start + 1 + end) / 2.0
        for idx in order[start:end]:
            ranks[idx] = avg
        start = end
    return ranks


def pearson(x: Sequence[float], y: Sequence[float]) -> float:
    _check_pair(x, y, 2)
    n = float(len(x))
    mx = fsum_seq(x) / n
    my = fsum_seq(y) / n
    sxy = fsum_seq([(a - mx) * (b - my) for a, b in zip(x, y, strict=True)])
    sxx, syy = sum_sq_dev(x), sum_sq_dev(y)
    if sxx <= 0.0 or syy <= 0.0:
        raise Undefined("no variation: one of the variables is constant")
    return _finite(min(max(sxy / math.sqrt(sxx * syy), -1.0), 1.0), "Pearson r")


def spearman(x: Sequence[float], y: Sequence[float]) -> float:
    _check_pair(x, y, 2)
    return pearson(average_ranks(x), average_ranks(y))


def verbosity(
    lengths: Sequence[float],
    judge: Sequence[float],
    human: Sequence[float],
    criterion: str,
    judge_id: str,
    resamples: int = DEFAULT_RESAMPLES,
    seed: int = 1,
    level: float = DEFAULT_LEVEL,
) -> Estimate:
    """Judge slope minus human slope on standardized length, with a bootstrap interval."""
    try:
        sd = math.sqrt(sample_variance(lengths))
        centre = mean(lengths)
    except Undefined as e:
        return Estimate(None, None, str(e), str(e))
    if sd <= 0.0:
        msg = "no variation: every response has the same length"
        return Estimate(None, None, msg, msg)
    z = [(v - centre) / sd for v in lengths]
    return estimate(
        lambda: ols_slope(z, judge) - ols_slope(z, human),
        lambda: bootstrap(
            len(z),
            f"verbosity/{criterion}/{judge_id}",
            lambda idx: (
                ols_slope([z[i] for i in idx], [judge[i] for i in idx])
                - ols_slope([z[i] for i in idx], [human[i] for i in idx])
            ),
            resamples,
            seed,
            level,
        ),
    )


def interval_check(e: Estimate, tolerance: float) -> str:
    """judgeaudit gate.rs `check_interval`: PASS, NARROW_MISS, FAIL, or NOT_EVALUATED."""
    if e.point is None or e.ci is None:
        return "NOT_EVALUATED"
    if e.ci.contains(0.0) or e.ci.within(-tolerance, tolerance):
        return "PASS"
    if abs(e.point) <= tolerance:
        return "NARROW_MISS"
    return "FAIL"
