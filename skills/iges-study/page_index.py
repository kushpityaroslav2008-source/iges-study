"""Disposable, resumable page index."""

import os
import tempfile
from pathlib import Path
import hashlib
import re
import sqlite3
import sys
from contextlib import closing
from importlib.util import find_spec

from retrieve import classify, clean, pages, tokens

ALIASES = {
    "вышмат": "матем",
    "орг": "государственности",
    "ир": "история",
    "лаба": "лаборатор",
    "дз": "домашние",
}


def key(s):
    return ALIASES.get(clean(s), clean(s))


def open_index(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=30)
    db.executescript("""CREATE TABLE IF NOT EXISTS docs(id PRIMARY KEY,stamp);
    CREATE TABLE IF NOT EXISTS hashes(id PRIMARY KEY,sha);
    CREATE TABLE IF NOT EXISTS body(doc,num,raw,words);
    CREATE INDEX IF NOT EXISTS by_doc ON body(doc);""")
    try:
        if os.getenv("IGES_NO_FTS"):
            return db, False
        db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS ft USING fts5(words)")
    except sqlite3.OperationalError:
        return db, False
    return db, True


def sync(db, fts, data, rows, verbose=False):
    from reader import read

    has_pdf=bool(find_spec("pymupdf"))
    count = 0
    known = dict(db.execute("SELECT id,stamp FROM docs"))
    errors = []
    for r in rows:
        k = r["id"]
        try:
            files = [data / r[x] for x in ("file", "index", "fallback") if x in r]
            stamp = str(
                (
                    10,
                    fts,
                    has_pdf,
                    [
                        (p.name, stat.st_size, stat.st_mtime_ns)
                        for p in files for stat in [p.stat()]
                    ],
                )
            )
            if known.get(k) == stamp:
                continue
            h = hashlib.sha256()
            for f in files:
                with f.open("rb") as stream:
                    for part in iter(lambda: stream.read(2**20), b""):
                        h.update(part)
            if "local" in r:
                items = r["local"]()
            elif "index" in r or not find_spec("pymupdf"):
                items = pages(data, r)
                if "index" in r and find_spec("pymupdf"):
                    import pymupdf

                    with pymupdf.open(files[0]) as doc:
                        size = len(doc)
                    numbered = dict(items)
                    if any(n is None or not 1 <= n <= size for n in numbered):
                        raise ValueError("Неверная привязка OCR")
                    items = ((n, numbered.get(n, "")) for n in range(1, size + 1))
            else:
                items = read(files[0])
            with db:
                if fts:
                    db.execute(
                        "DELETE FROM ft WHERE rowid IN (SELECT rowid FROM body WHERE doc=?)",
                        (k,),
                    )
                db.execute("DELETE FROM body WHERE doc=?", (k,))
                for n, t in items:
                    t=clean(t)
                    words = " ".join(tokens(t))
                    rowid = db.execute(
                        "INSERT INTO body VALUES(?,?,?,?)", (k, n, t, words)
                    ).lastrowid
                    if fts:
                        db.execute(
                            "INSERT INTO ft(rowid,words) VALUES(?,?)", (rowid, words)
                        )
                db.execute(
                    "INSERT OR REPLACE INTO hashes VALUES(?,?)", (k, h.hexdigest())
                )
                db.execute("INSERT OR REPLACE INTO docs VALUES(?,?)", (k, stamp))
            count += 1
            if verbose and count % 20 == 0:
                print("Обработано", count, file=sys.stderr)
        except (RuntimeError, ValueError, OSError, ImportError) as e:
            errors.append(k)
            print(k, e, file=sys.stderr)
    return count, errors


def build(home, data, rows, action):
    path = home / "index.sqlite3"
    home.mkdir(parents=True, exist_ok=True)
    target = path
    if action == "rebuild":
        with tempfile.NamedTemporaryFile(
            dir=home, prefix="index-", suffix=".next", delete=False
        ) as fresh:
            target = Path(fresh.name)
    with closing(open_index(target)[0]) as db:
        fts = bool(
            db.execute("SELECT 1 FROM sqlite_master WHERE name='ft'").fetchone()
        ) and not os.getenv("IGES_NO_FTS")
        if action != "status":
            count, errors = sync(db, fts, data, rows, True)
            print("Обновлено", count, "Ошибки", len(errors))
            if errors:
                raise ValueError("Индекс неполный")
        print(
            "FTS5",
            fts,
            "Документов",
            db.execute("SELECT count(*) FROM docs").fetchone()[0],
            "Страниц",
            db.execute("SELECT count(*) FROM body").fetchone()[0],
        )
    if action == "rebuild":
        with closing(sqlite3.connect(target)) as verified:
            if verified.execute("pragma integrity_check").fetchone()[0] != "ok":
                raise ValueError("Индекс повреждён")
        target.replace(path)


def find(a, data, rows, home, synced_errors=None):
    from reader import HEADER

    q = clean(a.query)
    phrase = q.startswith('"') and q.endswith('"')
    q = q.strip('" ')
    if not q:
        raise ValueError("Введите запрос")
    from intake import TOPICS as subjects

    guess = classify(a.query)
    print(
        "Предмет:",
        subjects.get(guess, "уточнить по совпадениям"),
        "| Варианты:",
        ", ".join(HEADER.findall(a.query)) or "—",
    )
    filtered = {}
    for r in rows:
        if key(a.subject) not in clean(r["subject"]) or key(a.category) not in clean(
            r["category"]
        ):
            continue
        if a.year and a.year.replace("-", "/") not in r["title"].replace("-", "/"):
            continue
        filtered[r["id"]] = r
    results = []

    def label(r):
        return f"{str(r['id']).zfill(3)} · {r['subject']} · {r['title']}"

    parts = [key(w) for w in q.split()]
    for k, r in filtered.items():
        name = clean(r["title"] + " " + r["category"] + " " + r["subject"]).replace(
            "-", "/"
        )
        if (
            (q == str(k) or q.isdecimal() and k == int(q))
            or (
                len(parts) > 1
                and not phrase
                and all((w[:5] if w.isalpha() else w) in name for w in parts)
            )
            or q in clean(r["title"])
            and len(q) > 3
        ):
            results.append((999, k, label(r) + " · каталог"))
    results.sort(
        key=lambda hit: (clean(filtered[hit[1]]["title"]) != q, str(hit[1]).zfill(3))
    )
    terms = list(dict.fromkeys(tokens(q)))[:48]
    # Prefer matches of adjacent words and signed coordinates over scattered stems.
    sequence = re.findall(r"[a-zа-я]{2,}", q)[:32]
    pairs = set(zip(sequence,sequence[1:]))
    triples = set(zip(sequence,sequence[1:],sequence[2:]))
    def coordinates(value):
        return {re.sub(r"\s+", "", t) for t in re.findall(
            r"\(\s*[+-]?\d+(?:\s*[,;]\s*[+-]?\d+){1,3}\s*\)",
            value.replace("−","-").replace("\uf02d","-"))}
    points = coordinates(q)
    if terms and not q.isdecimal():
        db, fts = open_index(home / "index.sqlite3")
        with closing(db):
            if synced_errors is None:
                _, synced_errors = sync(db, fts, data, rows)
            bad = synced_errors
            if fts:
                match = " OR ".join('"' + w + '"' for w in terms)
                hits = db.execute(
                    "SELECT b.doc,b.num,b.raw,b.words FROM ft JOIN body b ON b.rowid=ft.rowid WHERE ft MATCH ? ORDER BY rank",
                    (match,),
                )
            else:
                hits = db.execute("SELECT doc,num,raw,words FROM body")
            seen = 0
            for k, n, raw, words in hits:
                if k not in filtered or k in bad:
                    continue
                common = set(words.split()).intersection(terms)
                if not common:
                    continue
                body = raw
                exact = q in body
                if phrase and not exact:
                    continue
                pos = (
                    body.find(q)
                    if exact
                    else min((body.find(t) for t in common if t in body), default=0)
                )
                context = body[max(0, pos - 300) : pos + 700]
                kind = (
                    3
                    if exact
                    and len(q) >= 16
                    and (len(terms) >= 4 or any(c.isdigit() for c in q))
                    else 2
                    if re.search(r"решение\b|пример решения|ответ:", context)
                    else 1
                    if re.search(
                        "метод|формул|порядок|алгоритм|правило|вычисля|пример", context
                    )
                    else 0
                )
                score = (
                    100 * len(common) / len(terms)
                    + 60 * exact
                    + kind * 3
                    + 12 * (subjects.get(guess) == filtered[k]["subject"])
                    + 10 / (1 + seen)
                )
                if not exact and len(common) >= max(1,len(terms)*0.6):
                    if pairs:
                        sequence = re.findall(r"[a-zа-я]{2,}",body)
                        score += 15*len(pairs.intersection(zip(sequence,sequence[1:])))/len(pairs)
                        if triples:
                            shared = triples.intersection(zip(sequence, sequence[1:], sequence[2:]))
                            score += 12 * len(shared) / len(triples)
                    if points:
                        score += 24*len(points & coordinates(body))/len(points)
                if exact and pos < 120:
                    score += 9
                r = filtered[k]
                if exact and q in clean(r["title"]):
                    score+=14
                if exact and n and n<=2:
                    score+=2
                snippet = body[max(0, pos - 60) : pos + 200]
                tag = ("текст", "методика?", "разбор?", "дословно")[kind]
                ref = str(n or "TXT")
                results.append(
                    (
                        score,
                        k,
                        f"{label(r)} · {ref} · {tag}\n{snippet}\n{data / r['file']}"
                        + (" · OCR" if "index" in r else ""),
                    )
                )
                seen += 1
                if fts and seen >= 300 and not phrase:
                    break
    counts = {}
    for _, k, line in sorted(results, key=lambda x: -x[0]):
        if counts.get(k, 0) >= 2:
            continue
        print(line)
        counts[k] = counts.get(k, 0) + 1
        if sum(counts.values()) == a.limit:
            break
    if not counts:
        print(
            "Совпадений нет"
            if terms or q.isdecimal()
            else "Нужно условие или ключевые слова темы"
        )
    return synced_errors
