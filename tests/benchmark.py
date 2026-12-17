import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

cases = """15 2 правильный шестиугольник выразить векторы
15 4 в параллелограмме ABCD
16 1 функции нескольких переменных
16 2 Вариант 3 1. Найти область определения функции
17 4 Указать масштаб карты и определить его точность
17 7 Среднее сближение меридианов западное
17 8 провести ось линейного сооружения
17 10 названия пронумерованных на схеме
18 1 Professional communication публичное выступление
18 2 Переход от одной мысли к другой
19 1 presentation will take about 30 minutes
19 2 Useful phrases and vocabulary 79
23 1 Сущность и функции исторического знания
23 2 Культурное взаимодействие в области архитектуры
29 4 варяги собирательное название в древнерусских летописях
31 6 Земским собором принято Соборное уложение
51 1 многообразие российских регионов
51 2 власть и легитимность в конституционном преломлении
51 4 Вышитая карта России
52 5 история восточнославянских племен
54 1 домашнее задание по механике
58 1 домашнее задание по теме «Колебания»
61 1 Время полета под углом к горизонту высота
59 1 Бегущая волна Стоячая волна
102 30 Сколько воды необходимо добавить к 8 кг этого раствора
102 8 Массовая доля растворенного вещества
104 2 Растворы солей могут иметь характер среды
108 1 основы электрохимии""".splitlines()


def run():
    home = Path(os.environ["IGES_HOME"])
    rows = json.loads(
        Path("skills/iges-study/data/catalog.json").read_text(encoding="utf8")
    )
    times = []
    hit = subject = 0
    for j, line in enumerate(cases[:1] + cases + cases[:2]):
        i, n, q = line.split(" ", 2)
        t = time.perf_counter()
        s = subprocess.check_output(
            [sys.executable, "skills/iges-study/study.py", "find", q], encoding="utf8"
        )
        times.append(time.perf_counter() - t)
        if 1 <= j <= 28:
            found = re.findall(r"^(\d+) · .*? · (\d+) · ", s, re.M)[:3]
            subject += rows[int(i)]["subject"] in s.splitlines()[0]
            if (i.zfill(3), n) in found:
                hit += 1
            else:
                print(i, n, found)
    print(
        times[0],
        sorted(times[1:])[28],
        hit,
        subject,
        [(f.name, f.stat().st_size) for f in home.glob("*.sqlite3")],
    )


if __name__ == "__main__":
    run()
