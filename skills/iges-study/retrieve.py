"""Local page retrieval. Scores describe evidence, never correctness."""

import re
import unicodedata
from collections import Counter

from reader import read

# Subject ID is the first catalog entry in each discipline.
TOPICS = {
    0: (
        "производн дифференц интеграл предел экстремум",
        "матриц определител гаусс крамер",
        "вектор скалярн гипербол эллипс плоскост трапец каноническ касательн арксинус arcsin",
        "sin cos lim sqrt",
    ),
    17: (
        "геодез нивелир рейк превышен отметк",
        "дирекцион румб азимут теодолит масштаб горизонтал юстиров лимб нивелирн разбивочн топограф полигонометр",
    ),
    18: (
        "перевед перевод английск translate grammar tense sentence verb passive gerund infinitive participle construction build",
    ),
    23: (
        "истори летопис княз руси крещен ордын смут реформ революц войн император петру петр летоп берестян средневек русскокняж",
    ),
    36: (
        "государственност цивилизац мировоззрен идентичност федерализм конституц суверенитет ценност гражданств федеративн этнополит",
    ),
    53: (
        "кинематик скорост ускорен движен брош горизонт полет паден",
        "механик импульс трени инерци динамик ньютон",
        "магнит электростат заряд ток напряжен ома",
        "колебан маятник волн частот пружин амплитуд кинетическ упругост индукц электромагн",
        "погрешност измерен",
    ),
    100: (
        "хим моляр раствор концентраци электролит гидролиз осмос осмотическ титр кислот соль солей щелоч",
        "овр окислен восстановител корроз реакци металл nacl hcl",
    ),
}
ALIASES = {
    "полет": "брос",
    "брош": "брос",
    "кинут": "брос",
    "дифференцирован": "производн",
    "дериватив": "производн",
    "погрешност": "погреш",
    "ошибк": "погреш",
    "перевед": "translate",
    "перевод": "translate",
    "руси": "русь",
}
STOP = set(
    "реши решить задача задание вариант дано найти найдите определить определите какую как что это для при если под над или его она они эту чему равна равен тело".split()
)
MARK = re.compile(r"^\[Страница (\d+)\]\s*$", re.M)


def clean(text):
    text = unicodedata.normalize("NFC", text).casefold().replace("ё", "е")
    return " ".join(re.sub(r"(?<=\w)-\s*\n(?=\w)", "", text).split())


def tokens(text):
    for w in re.findall(r"[a-zа-я]{3,}", text):
        if w not in STOP:
            yield next((v for k, v in ALIASES.items() if w.startswith(k)), w[:5])


def classify(query):
    words = re.findall(r"[a-zа-я]+", clean(query))
    scores = Counter()
    for i, groups in TOPICS.items():
        scores[i] = sum(
            any(w.startswith(k) for w in words)
            for group in groups
            for k in group.split()
        )
    if "орг" in words:
        scores[36] += 2
    if re.search(r"∫|∑|\blim\b|[fy]['′]|\bdx\b", query):
        scores[0] += 2
    if re.search(r"м/с|мкф|кулон", clean(query)):
        scores[53] += 2
    if re.search(r"[A-Z][a-z]?[₂₃₄0-9][A-Z]|→.*[A-Z]|моль", query):
        scores[100] += 2
    if len(re.findall(r"\b[a-z]{2,}\b", clean(query))) >= 5:
        scores[18] += 2
    for i, pattern in [
        (17, "топограф|сближение меридиан|линейного сооружения|теодолит"),
        (18, "публичное выступление|переход от одной мысли|presentation|vocabulary"),
        (0, "шестиугольник|параллелограмм|функци|вектор"),
        (36, "регионов|легитимност|административное деление"),
        (23, "уложение|варяги|восточнославян|архитектур|историческ"),
        (53, "волна|полет|колебания|механике"),
        (100, "электрохими|раствор"),
    ]:
        if re.search(pattern, clean(query)):
            scores[i] += 2
    first, second = scores.most_common(2)
    return first[0] if first[1] > second[1] else None


def pages(data, row):
    # Only explicit page boundaries are citable. Office fragments can reflow.
    txt = row.get("index") or row.get("fallback")
    if txt:
        raw = (data / txt).read_text(encoding="utf-8-sig")
        parts = MARK.split(raw)
        if len(parts) > 1:
            yield from ((int(n), t) for n, t in zip(parts[1::2], parts[2::2]))
            return
    try:
        yield from read(data / row["file"])
    except ImportError:
        if txt:
            yield None, raw
