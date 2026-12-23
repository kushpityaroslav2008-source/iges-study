"""Repeated direct measurements, sample SD and type A standard uncertainty."""
from math import isfinite, sqrt
from statistics import mean, stdev
from pathlib import Path


def parser(commands):
    p = commands.add_parser('lab')
    p.add_argument('values', nargs='+')
    p.add_argument('--unit', required=True)
    p.add_argument('--output', type=Path)
    p.add_argument('--plot', type=Path)


def run(a):
    values = [float(v.replace(',', '.')) for v in a.values]
    unit = a.unit.strip()
    if len(values) < 2 or not all(map(isfinite, values)) or not unit:
        raise ValueError('Нужны единица и не менее двух конечных измерений')
    avg = mean(values)
    sd = stdev(values)
    uncertainty = sd / sqrt(len(values))
    summary = [f'Среднее = {avg:.8g} {unit}', f'Выборочное СКО = {sd:.8g} {unit}',
               f'Стандартная неопределённость среднего (тип A) = {uncertainty:.8g} {unit}',
               'Приборная погрешность и доверительный интервал не учтены.']
    if a.plot and a.output and a.plot.resolve() == a.output.resolve():
        raise ValueError("Для отчёта и графика нужны разные пути")
    for path in (a.output, a.plot):
        if path and path.exists():
            raise FileExistsError(path)
    if a.plot:
        plot(values, avg, unit, a.plot)
    if a.output:
        lines = ['# Повторные прямые измерения', '', f'Единица измерения — {unit}', '',
                 '| № | Значение | Отклонение |', '|---:|---:|---:|']
        lines.extend(f'| {i} | {x} | {x-avg:.8g} |' for i,x in enumerate(values,1))
        lines.extend(['', 'Для независимых наблюдений uₐ = s / √n.', '', *summary])
        with a.output.open('x',encoding='utf8') as file:
            file.write('\n'.join(lines)+'\n')
    print('\n'.join(summary))


def plot(values, avg, unit, path):
    from html import escape
    low, high = min(values), max(values)
    span = high - low
    if not isfinite(span):
        raise ValueError('Слишком большой диапазон значений')
    def y(v):
        return 150 if not span else 260 - (v-low)/span*220
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 320">',
             '<rect width="640" height="320" fill="white"/>',
             f'<text x="12" y="20">Измерение, {escape(unit)} · среднее {avg:.6g}</text>',
             '<path d="M92 32V270H615" fill="none" stroke="#394857"/>',
             f'<path d="M92 {y(avg)}H615" stroke="#b65624" stroke-dasharray="6 4"/>']
    for tick in sorted({low,high}):
        parts.append(f'<text x="6" y="{y(tick)+4}" font-size="12">{tick:.5g}</text>')
    for i, v in enumerate(values):
        x = 106 + i*495/(len(values)-1)
        parts.append(f'<circle cx="{x}" cy="{y(v)}" r="4" fill="#115986"/>')
        if i % max(1,len(values)//10) == 0:
            parts.append(f'<text x="{x}" y="286" text-anchor="middle">{i+1}</text>')
    parts.append('<text x="270" y="310">Номер опыта</text></svg>')
    with path.open('x',encoding='utf8') as file:
        file.write('\n'.join(parts))
