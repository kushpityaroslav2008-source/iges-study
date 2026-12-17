"""IGES Study 0.3.0. Offline library, variants and homework."""
import argparse
from importlib.util import find_spec
from collections import Counter
from contextlib import closing
from datetime import date
import json
import os
from pathlib import Path
import sys
import unicodedata

import journal
from reader import read, variants

DATA = Path(__file__).resolve().parent / "data"
ROWS = json.loads((DATA / "catalog.json").read_text(encoding="utf8"))
INDEX = json.loads((DATA / "variants.json").read_text(encoding="utf8"))
DB = Path(os.getenv("IGES_HOME", Path.home() / ".iges-study")) / "homework.sqlite3"


def norm(value):
    return unicodedata.normalize("NFC", value).casefold().replace("ё", "е")


def positive(s):
    n = int(s)
    if n < 1:
        raise argparse.ArgumentTypeError("Нужно положительное число")
    return n


def parse(args):
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="command", required=True)
    f = commands.add_parser("find")
    f.add_argument("query")
    f.add_argument("--subject", default="")
    s = commands.add_parser("search")
    s.add_argument("query", nargs="?", default="")
    s.add_argument("--subject", default="")
    s.add_argument("--local", type=Path)
    s.add_argument("--text", action="store_true")
    s.add_argument("--ocr", action="store_true")
    o = commands.add_parser("ocr")
    o.add_argument("path", type=Path)
    o.add_argument("--page", type=positive)
    v = commands.add_parser("variant")
    v.add_argument("source", help="ID или путь к файлу")
    v.add_argument("number", nargs="?", type=positive)
    v.add_argument("--remember", action="store_true")
    v.add_argument("--ocr", action="store_true")
    h = commands.add_parser("hw").add_subparsers(dest="action", required=True)
    add = h.add_parser("add")
    add.add_argument("subject")
    add.add_argument("title")
    add.add_argument("--source", type=int, choices=range(len(ROWS)))
    add.add_argument("--variant", type=positive)
    update = h.add_parser("update")
    update.add_argument("id", type=positive)
    listing = h.add_parser("list")
    listing.add_argument("--week", action="store_true")
    listing.add_argument("--subject")
    for cmd in (update, listing):
        cmd.add_argument("--state", choices=journal.STATES)
    for cmd in (add, update):
        cmd.add_argument("--due", type=lambda x: date.fromisoformat(x).isoformat())
    if not args or args[0] not in {"find","search","ocr","variant","hw","--help","-h"}:
        args = ["search", *args]
    return p.parse_args(args)


def search(a):
    rows = ROWS.copy()
    if a.local:
        if not a.local.is_dir():
            raise ValueError("Папка не найдена")
        for path in sorted(a.local.rglob("*")):
            if path.is_file() and path.suffix.lower() in {
                ".pdf",".docx",".ppt",".pptx",".txt",".zip",".png",".jpg",".jpeg",".tif",".tiff"
            }:
                rows.append(dict(subject=path.relative_to(a.local).parts[0],
                                 category=path.parent.name, title=path.stem, file=str(path.resolve())))
    if not a.query and not a.subject:
        for name, count in Counter(r["subject"] for r in rows).items():
            print(name, count)
        return
    words = norm(a.query).split()
    warned = False
    for row in rows:
        if norm(a.subject) not in norm(row["subject"]):
            continue
        label = " / ".join(row[k] for k in ("subject","category","title"))
        if "id" in row:
            label = f"{row['id']:03} · {label}"
        path = DATA / row["file"]
        missing = [w for w in words if w not in norm(label)]
        if not missing:
            print(label, "|", path)
        if not (words and (a.text or a.ocr)) or path.suffix.lower() in {
            ".docx",".ppt",".pptx",".zip"
        }:
            continue
        source = DATA / row.get("index", row["file"])
        if "fallback" in row and find_spec("pymupdf") is None:
            source = DATA / row["fallback"]
        try:
            for n, text in read(source, a.ocr):
                line = " ".join(text.split())
                value = norm(line)
                if all(w in value for w in missing) and any(w in value for w in words):
                    pos = min(value.index(w) for w in words if w in value)
                    print(label, "|", source, "#", n, line[max(0,pos-45):pos+125])
                    break
        except ImportError:
            if not warned:
                print("Установите PyMuPDF для PDF и OCR", file=sys.stderr)
                warned = True
        except (OSError, RuntimeError, ValueError) as error:
            print(path, error, file=sys.stderr)


def variant(a):
    if not a.source.isdecimal():
        if a.remember:
            raise ValueError("Запоминание доступно по ID материала")
        hits = [(v,n,t) for v,n,t in variants(read(Path(a.source), a.ocr))
                if a.number is None or v == a.number]
        if not hits:
            raise ValueError("Номер не найден. Для скана добавьте --ocr")
        print("Найденные номера:", sorted({v for v,_,_ in hits}))
        for v,n,t in hits:
            print(f"#{n} · {t}")
        return
    key = int(a.source)
    table = INDEX.get(str(key))
    if not table:
        raise ValueError("Нет таблицы. Доступны ID " + ", ".join(INDEX))
    if a.remember and not a.number:
        raise ValueError("Укажите подтверждённый номер")
    with closing(journal.database(DB)) as db, db:
        v = a.number or journal.preference(db, key)
        if not v:
            print("Доступны варианты", ", ".join(table))
            return
        entry = table.get(str(v))
        if not entry:
            raise ValueError("Такого варианта нет в источнике")
        if a.remember:
            journal.preference(db, key, v)
    row = ROWS[key]
    unit = "строка" if row["file"].endswith(".txt") else "страница"
    print(row["title"], f"· вариант {v} · {unit} {entry['page']}", DATA / row["file"])
    if entry["tasks"]:
        print("Задачи", ", ".join(map(str, entry["tasks"])))


def main(args):
    a = parse(args)
    if a.command == "search":
        search(a)
    elif a.command == "find":
        from retrieve import lookup
        lookup(DATA, ROWS, DB.parent, a.query, a.subject)
    elif a.command == "variant":
        variant(a)
    elif a.command == "ocr":
        for n,text in read(a.path, True, a.page):
            print(f"--- {n} ---\n{text}")
    else:
        with closing(journal.database(DB)) as db, db:
            if a.action == "add" and a.source is not None:
                a.variant = a.variant or journal.preference(db, a.source)
                table = INDEX.get(str(a.source))
                if table and a.variant and str(a.variant) not in table:
                    raise ValueError("Такого варианта нет в таблице")
            print("\n".join(journal.homework(db, a)) or "Нет заданий")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        main(sys.argv[1:])
    except (OSError, ValueError, RuntimeError, ImportError, journal.sqlite3.Error) as error:
        sys.exit(str(error))
