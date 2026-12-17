"""Local page retrieval. Scores describe evidence, never correctness."""
from collections import Counter
from contextlib import closing
from importlib.util import find_spec
import math
import re
import sqlite3
import unicodedata

from reader import HEADER, read

# Subject ID is the first catalog entry in each discipline.
TOPICS = {
    0: ("производн дифференц интеграл предел экстремум", "матриц определител гаусс крамер",
        "вектор скалярн гипербол эллипс плоскост", "sin cos lim sqrt"),
    17: ("геодез нивелир рейк превышен отметк", "дирекцион румб азимут теодолит масштаб горизонтал"),
    18: ("перевед перевод английск translate grammar tense sentence verb passive construction build",),
    23: ("истори летопис княз руси крещен ордын смут реформ революц войн император петру петр",),
    36: ("государственност цивилизац мировоззрен идентичност федерализм конституц суверенитет ценност",),
    53: ("кинематик скорост ускорен движен брош горизонт полет паден",
         "механик импульс трени инерци динамик ньютон", "магнит электростат заряд ток напряжен ома",
         "колебан маятник волн частот", "погрешност измерен"),
    100: ("хим моляр раствор концентраци электролит гидролиз кислот соль солей щелоч",
          "овр окислен восстановител корроз реакци металл nacl hcl"),
}
ALIASES = {"полет": "брос", "брош": "брос", "кинут": "брос", "дифференцирован": "производн",
           "дериватив": "производн", "погрешност": "погреш", "ошибк": "погреш",
           "перевед": "translate", "перевод": "translate", "руси": "русь"}
STOP = set("реши решить задача задание вариант дано найти найдите определить определите какую как что это для при если под над или его она они эту чему равна равен тело".split())
MARK = re.compile(r'^\[Страница (\d+)\]\s*$', re.M)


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
        scores[i] = sum(any(w.startswith(k) for w in words)
                        for group in groups for k in group.split())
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


def cached(db, data, row):
    files = [data / row[k] for k in ("file", "index", "fallback") if k in row]
    stamp = str([(p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in files])
    stamp += str(find_spec("pymupdf") is not None)
    key = row["id"]
    sql = "SELECT page,body,terms FROM pages WHERE doc=? AND stamp=?"
    found = db.execute(sql, (key, stamp)).fetchall()
    if not found:
        for n, body in pages(data, row):
            body = clean(body)
            found.append((n, body, " ".join(sorted(set(tokens(body))))))
        with db:
            db.execute("DELETE FROM pages WHERE doc=?", (key,))
            db.executemany("INSERT INTO pages VALUES(?,?,?,?,?)",
                           ((key, stamp, *item) for item in found))
    return found


def lookup(data, rows, home, query, subject=""):
    q = clean(query)
    terms = set(tokens(q))
    guess = classify(query)
    print("Предмет:", rows[guess]["subject"] if guess is not None else "уточнить по совпадениям",
          "| Варианты:", ", ".join(HEADER.findall(query)) or "—")
    if not terms and guess is not None:
        print("Добавьте название операции или темы к формуле")
        return
    if not terms:
        print("Нужно условие или ключевые слова темы")
        return
    hits, freq = [], Counter()
    titles = []
    home.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(home / "pages-v1.sqlite3", timeout=60)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS pages(doc,stamp,page,body,terms)")
        db.execute("CREATE INDEX IF NOT EXISTS by_doc ON pages(doc)")
        for r in rows:
            if clean(subject) not in clean(r["subject"]):
                continue
            title = clean(r["title"])
            if len(terms) >= 2 and terms.issubset(tokens(title)):
                titles.append(r)
            for n, body, words in cached(db, data, r):
                common = terms.intersection(words.split())
                if common:
                    freq.update(common)
                    hits.append((r, n, body, common))
    weights = {t: 1 + math.log((1+len(hits))/(1+freq[t])) for t in terms}
    ranked = []
    for r, n, body, common in hits:
        score = sum(weights[t] for t in common) / sum(weights.values())
        if guess is not None and r["subject"] == rows[guess]["subject"]:
            score *= 1.15
        exact = len(q) >= 16 and q in body and (len(terms) >= 4 or any(c.isdigit() for c in q))
        pos = body.find(q) if exact else body.find(min(common, key=lambda t: (freq[t], t)))
        pos = max(0, pos)
        context = body[max(0,pos-300):pos+700]
        if exact:
            kind = 3
        elif re.search(r"решение\b|пример решения|ответ:", context):
            kind = 2
        elif re.search(r"метод|формул|порядок|алгоритм|правило|вычисля|пример", context):
            kind = 1
        else:
            kind = 0
        ranked.append((score, kind, r, n, body[max(0,pos-90):pos+230]))
    for r in titles[:3]:
        print(f"{r['id']:03} · каталог · {r['title']}")
    if not ranked and titles:
        return
    if not ranked:
        print("Совпадений нет")
        return
    threshold = max(x[0] for x in ranked) * .65
    ranked.sort(key=lambda x: (x[1]==3, x[0]>=threshold, x[1] if x[0]>=threshold else 0, x[0]), reverse=True)
    counts = Counter()
    for score, kind, r, n, snippet in ranked:
        if counts[r["id"]] >= 2 or (score < threshold and kind != 3):
            continue
        counts[r["id"]] += 1
        label = ("текст", "методика?", "разбор?", "дословно")[kind]
        print(f"{r['id']:03} · {r['subject']} · {r['title']} · {n or 'TXT'} · {label}\n{snippet}")
        if sum(counts.values()) == 5:
            break
