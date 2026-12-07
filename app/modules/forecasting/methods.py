"""Pure Decimal statistical forecasting methods: SMA, Exponential Smoothing, and bands."""

from decimal import Decimal
from math import sqrt

from app.core.constants import MONEY_QUANTIZE

_ZERO = Decimal("0.00")


def _q(val: Decimal) -> Decimal:
    return val.quantize(MONEY_QUANTIZE)


def simple_moving_average(values: list[Decimal], window: int = 3) -> Decimal:
    """Compute arithmetic mean over the trailing `window` Decimal observations."""
    if not values:
        return _ZERO
    sample = values[-window:] if len(values) > window else values
    return _q(sum(sample, _ZERO) / Decimal(len(sample)))


def exponential_smoothing(
    values: list[Decimal],
    alpha: Decimal = Decimal("0.40"),
) -> Decimal:
    """Single exponential smoothing over chronological observations (0 < alpha <= 1)."""
    if not values:
        return _ZERO
    level = Decimal(values[0])
    one_minus_alpha = Decimal("1.00") - alpha
    for obs in values[1:]:
        level = (alpha * Decimal(obs)) + (one_minus_alpha * level)
    return _q(level)


def sample_stddev(values: list[Decimal]) -> Decimal:
    """Compute population standard deviation across observations for uncertainty bands."""
    if len(values) < 2:
        return _ZERO
    mean = sum(values, _ZERO) / Decimal(len(values))
    variance = sum(float(v - mean) ** 2 for v in values) / len(values)
    return _q(Decimal(str(sqrt(variance))))


def confidence_band(
    *,
    point_estimate: Decimal,
    historical_values: list[Decimal],
    step_ahead: int = 1,
) -> tuple[Decimal, Decimal]:
    """Return conservative (lower, upper) uncertainty bounds widening slightly over horizon."""
    spread = sample_stddev(historical_values)
    min_spread = _q(abs(point_estimate) * Decimal("0.10"))
    margin = max(spread, min_spread) * Decimal(str(1.0 + 0.10 * max(0, step_ahead - 1)))
    lower = max(_ZERO, _q(point_estimate - margin))
    upper = _q(point_estimate + margin)
    return lower, upper
