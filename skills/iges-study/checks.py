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


def verify(a):
    from math import isclose
    x = [float(v.replace(',', '.')) for v in a.values]
    expected = 4 if a.mode in ("dilution","molarity") else 3
    if len(x) != expected:
        raise ValueError(f'Ожидается чисел — {expected}')
    positive(*x)
    if a.mode == 'map':
        denominator, mm, metres = x
        residual = abs(metres*1000/denominator-mm)
        scale, unit = mm, 'мм на карте'
    elif a.mode == 'molarity':
        fraction, density, molar_mass, molarity = x
        if fraction > 1:
            raise ValueError('Массовая доля должна быть не больше единицы')
        residual = abs(molarity*molar_mass-density*1000*fraction)
        scale, unit = density*1000*fraction, 'г/л'
    elif a.mode == 'spring':
        energy, amplitude, stiffness = x
        residual = abs(energy - stiffness * amplitude**2 / 2)
        scale, unit = energy, 'Дж'
    elif a.mode == 'flight':
        residual = flight_error(*x)
        scale, unit = x[0], 'с'
    else:
        residual = dilution_error(*x)
        scale, unit = x[0] * x[1], 'ед. массы'
    if not isfinite(residual):
        raise ValueError('Проверьте диапазон величин')
    status = 'совпадает' if isclose(residual, 0, abs_tol=scale*1e-8) else 'расхождение'
    print(f'{status} · невязка {residual:.8g} {unit} · проверка до округления')
