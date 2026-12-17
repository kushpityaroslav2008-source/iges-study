"""Independent residual checks for 061 §1.34 and 102 task 3."""
from math import isfinite


def positive(*values):
    if any(v is None or not isfinite(v) or v <= 0 for v in values):
        raise ValueError("Нужны положительные конечные исходные данные")


def flight_error(seconds, gravity, height):
    """Same launch and landing level, no drag. Return time discrepancy in s."""
    positive(seconds, gravity, height)
    return abs(2 * (2 * height / gravity) ** .5 - seconds)


def dilution_error(mass, initial, target, water):
    """Mass fractions, pure water. Return solute imbalance in input mass units."""
    positive(mass, initial, target, water)
    if not target < initial <= 1:
        raise ValueError("Для разбавления нужны доли 0 < конечная < начальная ≤ 1")
    return abs(mass * initial - (mass + water) * target)
