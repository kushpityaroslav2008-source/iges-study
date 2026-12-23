"""IGES Study 1.0.0. Offline library, variants and homework."""

import argparse
import re
import json
import os
import sys
import unicodedata
from collections import Counter
from contextlib import closing, redirect_stderr, redirect_stdout
from datetime import date
from importlib.util import find_spec
from io import StringIO
from pathlib import Path

import journal
import profile_db
from reader import read, variants

DATA = Path(__file__).resolve().parent / "data"
ROWS = json.loads((DATA / "catalog.json").read_text(encoding="utf8"))
INDEX = json.loads((DATA / "variants.json").read_text(encoding="utf8"))
DB = Path(os.getenv("IGES_HOME", Path.home() / ".iges-study")) / "homework.sqlite3"


def catalog(rows):
    result = {}
    for row in rows:
        for key in ("index", "fallback", "file"):
            if key in row and (not re.fullmatch(r"[0-9]{3}\.(pdf|txt)",row[key]) or (DATA/row[key]).is_symlink()):
                raise ValueError("Недопустимый путь")
        if row["id"] in result:
            raise ValueError("Повтор ID")
        result[row["id"]] = row
    return result


BY_ID = catalog(ROWS)


def norm(value):
    return unicodedata.normalize("NFC", value).casefold().replace("ё", "е")


def positive(s):
    n = int(s)
    if n < 1:
        raise argparse.ArgumentTypeError("Нужно положительное число")
    return n


def parse(args):
    p = argparse.ArgumentParser(
        description=__doc__, epilog="Добавьте --json для машинного вывода."
    )
    commands = p.add_subparsers(dest="command", required=True)
    import review

    review.parser(commands)
    import solve_context, student, lab
    solve_context.configure(commands.add_parser('solve-context'))
    student.parser(commands, sorted({r['subject'] for r in ROWS}))
    lab.parser(commands)
    check = commands.add_parser('check')
    check.add_argument('mode', choices=['flight','spring','dilution','map','molarity'])
    check.add_argument('values', nargs='+')
    imp = commands.add_parser("import")
    imp.add_argument("action", choices=["folder", "telegram", "undo", "assign", "list", "audit"])
    imp.add_argument("path", type=Path, nargs="?")
    imp.add_argument("--subject")
    imp.add_argument("--category")
    imp.add_argument("--doc")
    imp.add_argument("--batch")
    imp.add_argument("--apply", action="store_true")
    commands.add_parser("doctor").add_argument("--deep", action="store_true")
    semester = commands.add_parser("semester")
    semester.add_argument("action", choices=["list", "add", "use"])
    semester.add_argument("name", nargs="?")
    backup = commands.add_parser("backup")
    backup.add_argument("action", choices=["create", "restore"])
    backup.add_argument("path", type=lambda x: Path(x).resolve())
    backup.add_argument("--dest", type=Path)
    commands.add_parser("index").add_argument(
        "action", choices=["build", "status", "rebuild"]
    )
    f = commands.add_parser("find")
    f.add_argument("query")
    f.add_argument("--limit", type=positive, default=5)
    f.add_argument("--category", default="")
    f.add_argument("--semester")
    f.add_argument("--year", default="")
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
    add.add_argument("--source", type=lambda x: int(x) if x.isdecimal() else x)
    add.add_argument("--variant", type=positive)
    update = h.add_parser("update")
    update.add_argument("id", type=positive)
    listing = h.add_parser("list")
    listing.add_argument("--week", action="store_true")
    listing.add_argument("--subject")
    export = h.add_parser("export")
    export.add_argument("--output", type=Path, required=True)
    export.add_argument("--week", action="store_true")
    export.add_argument("--subject")
    add.add_argument("--lab", action="store_true")
    add.add_argument("--repeat", action="store_true")
    update.add_argument("--step", choices=journal.LAB)
    for cmd in (update, listing, export):
        cmd.add_argument("--state", choices=journal.STATES)
    for cmd in (add, update):
        cmd.add_argument("--page", type=positive)
        cmd.add_argument("--note")
        dates = cmd.add_mutually_exclusive_group()
        if cmd is update:
            dates.add_argument("--clear-due", action="store_true")
        dates.add_argument("--due", type=lambda x: date.fromisoformat(x).isoformat())
    planner = commands.add_parser("plan")
    planner.add_argument("--days", type=positive, default=7)
    planner.add_argument("--limit", type=positive, default=10)
    planner.add_argument("--subject")
    commands.add_parser("resume")
    for action in ("part","tick","history"):
        sub = h.add_parser(action)
        sub.add_argument("id", type=positive)
        if action == "part":
            sub.add_argument("title")
        if action == "tick":
            sub.add_argument("number",type=positive)
            sub.add_argument("--reopen", action="store_true")
    for cmd in (add,update):
        cmd.add_argument("--priority",type=int,choices=(1,2,3))
    if not args or args[0] not in {
        "plan", "resume",
        "profile", "lab", "check", "solve-context",
        "review",
        "import",
        "index",
        "doctor",
        "semester",
        "backup",
        "find",
        "search",
        "ocr",
        "variant",
        "hw",
        "--help",
        "-h",
    }:
        args = ["search", *args]
    if args[0] == "lab":
        args = [v.replace(",", ".") if re.fullmatch(r"-\d+,\d+", v) else v for v in args]
    return p.parse_args(args)


def search(a):
    rows = library().copy()
    if a.local:
        if not a.local.is_dir():
            raise ValueError("Папка не найдена")
        for path in sorted(a.local.rglob("*")):
            if path.is_file() and path.suffix.lower() in {
                ".pdf",
                ".docx",
                ".ppt",
                ".pptx",
                ".txt",
                ".zip",
                ".png",
                ".jpg",
                ".jpeg",
                ".tif",
                ".tiff",
            }:
                rows.append(
                    dict(
                        subject=path.relative_to(a.local).parts[0],
                        category=path.parent.name,
                        title=path.stem,
                        file=str(path.resolve()),
                    )
                )
    if not a.query and not a.subject:
        for name, count in Counter(r["subject"] for r in rows).items():
            print(name, count)
        return
    words = norm(a.query).split()
    warned = False
    for row in rows:
        if norm(a.subject) not in norm(row["subject"]):
            continue
        label = " / ".join(row[k] for k in ("subject", "category", "title"))
        if "id" in row:
            label = f"{row['id']:03} · {label}"
        path = DATA / row["file"]
        missing = [w for w in words if w not in norm(label)]
        if not missing:
            print(label, "|", path)
        if not (words and (a.text or a.ocr)) or path.suffix.lower() in {
            ".docx",
            ".ppt",
            ".pptx",
            ".zip",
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
                    print(
                        label, "|", source, "#", n, line[max(0, pos - 45) : pos + 125]
                    )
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
        hits = [
            (v, n, t)
            for v, n, t in variants(read(Path(a.source), a.ocr))
            if a.number is None or v == a.number
        ]
        if not hits:
            raise ValueError("Номер не найден. Для скана добавьте --ocr")
        print("Найденные номера:", sorted({v for v, _, _ in hits}))
        for v, n, t in hits:
            print(f"#{n} · {t}")
        return
    key = int(a.source)
    table = INDEX.get(str(key))
    if not table:
        raise ValueError("Нет таблицы. Доступны ID " + ", ".join(INDEX))
    if a.remember and not a.number:
        raise ValueError("Укажите подтверждённый номер")
    with closing(profile_db.database(DB)) as db, db:
        v = a.number or journal.preference(db, key)
        if not v:
            print("Доступны варианты", ", ".join(table))
            return
        entry = table.get(str(v))
        if not entry:
            raise ValueError("Такого варианта нет в источнике")
        if a.remember:
            journal.preference(db, key, v)
    row = BY_ID[key]
    unit = "строка" if row["file"].endswith(".txt") else "страница"
    print(row["title"], f"· вариант {v} · {unit} {entry['page']}", DATA / row["file"])
    if entry["tasks"]:
        print("Задачи", ", ".join(map(str, entry["tasks"])))
        if find_spec("pymupdf"):
            import re

            texts = list(read(DATA / row["file"]))
            for task in entry["tasks"]:
                candidates = [
                    n for n, t in texts if re.search(rf"(?m)^\s*{task}[.)]\s+\S", t)
                ]
                print(
                    task,
                    "условие, стр.",
                    candidates[0] if len(candidates) == 1 else "уточнить по PDF",
                )


def library(semester=None):
    if not DB.exists() and not semester:
        return ROWS
    from intake import local_rows

    with closing(profile_db.database(DB)) as db:
        sem = semester or profile_db.active(db)
        if not db.execute("SELECT 1 FROM semesters WHERE name=?", (sem,)).fetchone():
            raise ValueError("Нет такого семестра")
        return ROWS + list(local_rows(db, sem))


def main(args):
    if "--json" not in args:
        return execute(args)
    output = StringIO()
    warnings = StringIO()
    with redirect_stdout(output), redirect_stderr(warnings):
        execute([v for v in args if v != "--json"])
    print(
        json.dumps(
            dict(
                version=1,
                data=output.getvalue().splitlines(),
                warnings=warnings.getvalue().splitlines(),
            ),
            ensure_ascii=False,
        )
    )


def execute(args):
    a = parse(args)
    if a.command=="import" and (a.action in ("folder","telegram") and not a.apply or a.action=="list") and not DB.exists():
        import tempfile
        import intake
        with tempfile.TemporaryDirectory() as folder, closing(profile_db.database(Path(folder)/"preview.db")) as db:
            if a.action!="list":
                intake.ingest(db,a)
        return
    if a.command == "backup" and a.action == "restore":
        profile_db.admin(None, a)
    elif a.command == "plan":
        if a.days > 365:
            raise ValueError("Период до 365 дней")
        with closing(profile_db.database(DB)) as db:
            journal.plan(db,a)
    elif a.command == "resume":
        import review
        with closing(profile_db.database(DB)) as db:
            if db.execute("SELECT 1 FROM queue WHERE semester=?",(profile_db.active(db),)).fetchone():
                review.run(db,parse(["review","start"]), DATA, BY_ID)
            else:
                journal.plan(db,parse(["plan","--limit","3"]))
                review.summary(db)
    elif a.command == "profile":
        import student
        with closing(profile_db.database(DB)) as db, db:
            student.run(db, a)
    elif a.command == "lab":
        import lab
        lab.run(a)
    elif a.command == "check":
        import checks
        checks.verify(a)
    elif a.command == "solve-context":
        import solve_context
        solve_context.run(a)
    elif a.command == "review":
        import review

        with closing(profile_db.database(DB)) as db, db:
            review.run(db, a, DATA, BY_ID)
    elif a.command == "import":
        import intake

        with closing(profile_db.database(DB)) as db, db:
            if a.action == "audit":
                intake.audit(db)
            elif a.action == "list":
                sem = profile_db.active(db)
                present = {r["id"] for r in intake.local_rows(db, sem)}
                for r in db.execute("SELECT * FROM links WHERE semester=?", (sem,)):
                    print(
                        r["doc"],
                        r["subject"],
                        r["batch"],
                        Path(r["path"]).name,
                        r["proposal"],
                        "" if r["doc"] in present else "Недоступен",
                    )
            else:
                intake.ingest(db, a)
    elif a.command in ("semester", "backup"):
        with closing(profile_db.database(DB)) as db, db:
            profile_db.admin(db, a)
    elif a.command == "doctor":
        import tempfile

        DB.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=DB.parent):
            print(
                "Python",
                sys.version.split()[0],
                "SQLite",
                profile_db.sqlite3.sqlite_version,
                "Профиль доступен",
            )
        with closing(profile_db.sqlite3.connect(":memory:")) as db:
            print(
                "FTS5",
                db.execute(
                    "select sqlite_compileoption_used('ENABLE_FTS5')"
                ).fetchone()[0],
            )
        from reader import MODELS

        print(
            "PDF",
            sum((DATA / r["file"]).is_file() for r in ROWS),
            "PyMuPDF",
            bool(find_spec("pymupdf")),
            "OCR",
            all(
                (MODELS / (lang + ".traineddata")).is_file() for lang in ("rus", "eng")
            ),
        )
        if a.deep:
            if DB.is_file():
                with closing(profile_db.sqlite3.connect(DB.resolve().as_uri()+'?mode=ro', uri=True)) as db:
                    profile_db.check(db)
                    version = db.execute("pragma user_version").fetchone()[0]
                    profile_db.validate(db,version)
                    print("Схема",version,"· целостность проверена")
            else:
                print("Журнал ещё не создан")
            for name in ("index.sqlite3","ocr.sqlite3"):
                cache = DB.parent/name
                if cache.is_file():
                    with closing(profile_db.sqlite3.connect(cache.resolve().as_uri()+'?mode=ro', uri=True)) as db:
                        profile_db.check(db)
                        print(name,"· целостность проверена")
            missing = [row[k] for row in ROWS for k in ("file","index","fallback") if k in row
                       and not (DATA/row[k]).is_file()]
            if missing:
                raise ValueError("Отсутствуют материалы: "+", ".join(missing))
    elif a.command == "search":
        search(a)
    elif a.command == "find":
        import page_index

        page_index.find(a, DATA, library(a.semester), DB.parent)
    elif a.command == "index":
        import page_index

        page_index.build(DB.parent, DATA, library(), a.action)
    elif a.command == "variant":
        variant(a)
    elif a.command == "ocr":
        for n, text in read(a.path, True, a.page, DB.parent):
            print(f"--- {n} ---\n{text}")
    else:
        with closing(profile_db.database(DB)) as db, db:
            a.tasks = ""
            if a.action == "add" and a.source is not None:
                if (
                    a.source not in BY_ID
                    and not db.execute(
                        "SELECT 1 FROM links WHERE semester=? AND doc=?",
                        (profile_db.active(db), a.source),
                    ).fetchone()
                ):
                    raise ValueError("Нет материала")
                a.variant = a.variant or journal.preference(db, a.source)
                table = INDEX.get(str(a.source))
                if table and a.variant and str(a.variant) not in table:
                    raise ValueError("Такого варианта нет в таблице")
                if table and a.variant:
                    entry = table[str(a.variant)]
                    a.tasks = ", ".join(map(str, entry["tasks"]))
                    a.page = a.page or entry["page"]
            print("\n".join(journal.homework(db, a)) or "Нет заданий")


if __name__ == "__main__":
    sys.modules["study"] = sys.modules[__name__]
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        main(sys.argv[1:])
    except (
        OverflowError,
        OSError,
        ValueError,
        RuntimeError,
        ImportError,
        profile_db.sqlite3.Error,
    ) as error:
        sys.exit(str(error))
