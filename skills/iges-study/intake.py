"""Preview local imports. Never move originals."""

import hashlib
import stat
import json
import re
import uuid
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta
from pathlib import Path, PureWindowsPath

from profile_db import active
from reader import read
from retrieve import classify

TOPICS = {
    0: "Высшая математика",
    17: "Инженерная геодезия",
    18: "Иностранный язык",
    23: "История России",
    36: "Основы российской государственности",
    53: "Физика",
    100: "Химия",
}
EXT = {".pdf", ".txt", ".docx", ".pptx", ".ppt", ".zip", ".doc", ".xlsx", ".xls", ".png", ".jpg", ".jpeg", ".tif", ".tiff"}
EXCLUDE = re.compile(
    r"инж(?:енерная[ _])?граф|инженерная графика|конкурс|профсоюз|материальная помощь|организационные документы|миниатюры|расписание и календарь",
    re.I,
)


def linked(p):
    info=p.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info,"st_file_attributes",0)&1024)


def safe(root, rel):
    if (
        not rel
        or PureWindowsPath(rel).drive
        or Path(rel).is_absolute()
        or ".." in PureWindowsPath(rel).parts
        or ":" in rel
        or rel.startswith(("\\", "/"))
    ):
        raise ValueError("Недопустимый путь")
    p = root
    for part in Path(rel).parts:
        p = p / part
        if linked(p):
            raise ValueError("Ссылка")
    if not p.resolve().is_relative_to(root) or not p.is_file():
        raise ValueError("Файл недоступен")
    return p


def digest(path):
    if path.stat().st_size > 350_000_000:
        raise ValueError("Лимит файла")
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1048576), b""):
            h.update(chunk)
    return h.hexdigest()


def content(p):
    ext = p.suffix.lower()
    if ext == ".zip":
        yield from zip_text(p)
    elif ext in (".png",".jpg",".jpeg",".tif",".tiff"):
        yield from read(p,True)
    elif ext in (".pdf", ".txt"):
        if ext == ".txt" and p.stat().st_size > 16000000:
            raise ValueError("Лимит TXT")
        yield from read(p)
    elif ext in (".pptx", ".docx"):
        with zipfile.ZipFile(p) as z:
            if (
                len(z.infolist()) > 5000
                or sum(i.file_size for i in z.infolist()) > 64_000_000
            ):
                raise ValueError("Лимит Office")
            names = sorted(
                n
                for n in z.namelist()
                if re.fullmatch(r"word/document.xml|ppt/slides/slide\d+\.xml", n)
            )
            if not names:
                raise ValueError("Нет текста Office")
            for n in names:
                raw = z.read(n)
                if b"<!" in raw.replace(b"\0", b""):
                    raise ValueError("Недопустимый XML")
                tree = ET.fromstring(raw)
                yield (
                    (int(re.search(r"\d+", n)[0]) if n.startswith("ppt") else None),
                    " ".join(t.text or "" for t in tree.findall(".//{*}t")),
                )
    else:
        yield None, p.stem


def deadline(text, when):
    if not isinstance(when,str) or not when:
        return ""
    start = datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone().date()
    if "до пятницы" in text.lower():
        return str(start + timedelta(days=(4 - start.weekday()) % 7 or 7))
    m = re.search(r"до (\d{4}-\d\d-\d\d)", text)
    return datetime.fromisoformat(m[1]).date().isoformat() if m else ""


def entries(a):
    if str(a.path).startswith(("\\\\", "//")) or a.path.is_symlink():
        raise ValueError("Нужен локальный путь")
    if any(linked(item) for item in (a.path, *a.path.parents)):
        raise ValueError("Папка через ссылку")
    root = a.path.resolve()
    if a.action == "folder":
        if not root.is_dir():
            raise ValueError("Нет папки")
        for p in sorted(root.rglob("*")):
            if p.suffix.lower() in EXT:
                yield root, p.relative_to(root).as_posix(), "", "", "", ""
        return
    if root.stat().st_size > 50000000:
        raise ValueError("Лимит JSON")
    payload = json.loads(root.read_text(encoding="utf-8-sig"))
    if (
        not isinstance(payload, dict)
        or not isinstance(payload.get("messages"), list)
        or not all(
            isinstance(m, dict) and isinstance(m.get("id"), (str, int))
            for m in payload["messages"]
        )
    ):
        raise ValueError("Нужен экспорт одного чата Telegram")
    messages = payload["messages"]
    by_id = {m["id"]: m for m in messages}
    for m in messages:
        rel = m.get("file")
        if not isinstance(rel, str) or rel.startswith("("):
            continue
        parent = m
        for _ in range(32):
            if "title" in parent or parent.get("reply_to_message_id") not in by_id:
                break
            parent = by_id[parent["reply_to_message_id"]]
        key = hashlib.sha256(
            str((payload.get("id", root.name), m["id"])).encode()
        ).hexdigest()
        yield (
            root.parent,
            rel,
            key,
            str(parent.get("title", "")),
            str(m.get("text", "")),
            m.get("date", ""),
        )


def ingest(db, a):
    sem = active(db)
    if a.action == "undo":
        if not a.batch:
            raise ValueError("Укажите --batch")
        print(
            "Убрано связей",
            db.execute(
                """DELETE FROM links WHERE semester=? AND batch=? AND manual=0
            AND doc NOT IN (SELECT source FROM homework WHERE semester=? AND source IS NOT NULL UNION SELECT source FROM cards WHERE semester=? AND source IS NOT NULL)""",
                (sem, a.batch, sem, sem),
            ).rowcount,
        )
        return
    if a.action == "assign":
        if not a.doc or not (a.subject or a.category):
            raise ValueError("Нужны --doc и --subject")
        print(
            "Изменено",
            db.execute(
                "UPDATE links SET subject=coalesce(?,subject),category=coalesce(?,category),manual=1 WHERE semester=? AND doc=?",
                (a.subject,a.category, sem, a.doc),
            ).rowcount,
        )
        return
    if not a.path:
        raise ValueError("Нужен путь")
    batch = uuid.uuid4().hex
    print("Сеанс " + batch if a.apply else "Предпросмотр")
    seen = set()
    for root, rel, msg, topic, caption, when in entries(a):
        if (
            EXCLUDE.search(topic + " " + rel + " " + caption)
            or Path(rel).suffix.lower() not in EXT
        ):
            print("Исключено")
            continue
        try:
            path = safe(root, rel)
            sha = digest(path)
            if path.suffix.lower() in (".png",".jpg",".jpeg",".tif",".tiff"):
                snippet = path.stem
            elif path.suffix.lower() in (".docx", ".pptx", ".zip"):
                snippet = " ".join(t[:1500] for _, t in content(path))[:1500]
            else:
                snippet = next(content(path), (0, ""))[1][:1500]
            try:
                proposal = deadline(caption, when)
            except ValueError:
                proposal=""
        except (
            OSError,
            ValueError,
            RuntimeError,
            ImportError,
            zipfile.BadZipFile,
            ET.ParseError,
        ) as e:
            print("Пропуск", type(e).__name__)
            continue
        aliases = {
            "физика": 53,
            "геодезия": 17,
            "орг": 36,
            "ир": 23,
            "история россии": 23,
            "химия": 100,
            "вышмат": 0,
            "ин яз": 18,
        }
        guessed = (
            {TOPICS[aliases[topic.casefold()]]}
            if topic.casefold() in aliases
            else set()
        )
        guessed |= {
            TOPICS[v]
            for part in [topic, caption, path.stem, snippet]
            if (v := classify(part)) in TOPICS
        }
        parts = Path(rel).parts
        folder = parts[0] if a.action == "folder" and len(parts) > 1 else ""
        if folder:
            guessed.add(TOPICS.get(aliases.get(folder.casefold()),folder))
        subject = a.subject or (
            next(iter(guessed)) if len(guessed) == 1 else "На разбор"
        )
        category = a.category or (parts[-2] if len(parts) > 2 else "Материалы")
        old = db.execute("SELECT id FROM materials WHERE sha=?", (sha,)).fetchone()
        doc = old[0] if old else "local-" + uuid.uuid4().hex
        labels = db.execute("SELECT path FROM links WHERE semester=?", (sem,))
        revised = any(Path(r[0]).name == path.name for r in labels)
        state = "Повтор" if old or sha in seen else "Редакция" if revised else "Новый"
        seen.add(sha)
        print(
            state,
            path.name,
            subject,
            doc if a.apply else "",
            ("предложение " + proposal) if proposal else "",
        )
        if a.apply:
            if digest(safe(root, rel)) != sha:
                raise ValueError("Файл изменился")
            db.execute("INSERT OR IGNORE INTO materials VALUES(?,?)", (doc, sha))
            db.execute(
                "INSERT OR IGNORE INTO links VALUES(?,?,?,?,?,?,?,?,0)",
                (sem, str(path), doc, subject, category, batch, msg, proposal),
            )


def local_rows(db, sem):
    seen = set()
    for row in db.execute(
        "SELECT * FROM links JOIN materials ON materials.id=links.doc WHERE semester=? ORDER BY manual DESC",
        (sem,),
    ):
        p = Path(row["path"])
        if row["doc"] in seen:
            continue
        try:
            if (
                any(linked(part) for part in (*reversed(p.parents), p))
                or not p.is_file()
                or digest(p) != row["sha"]
            ):
                continue
        except (ValueError, OSError):
            continue
        seen.add(row["doc"])
        yield dict(
            id=row["doc"],
            file=str(p),
            subject=row["subject"],
            category=row["category"],
            title=p.stem,
            local=lambda p=p: content(p),
            proposal=row["proposal"],
        )


def audit(db):
    """Report links by path, including stale revisions masked by an intact duplicate."""
    from collections import defaultdict
    paths, names, subjects = (defaultdict(set) for _ in range(3))
    rows = db.execute("""SELECT path,doc,subject,sha FROM links JOIN materials ON materials.id=doc
                         WHERE semester=? ORDER BY path,doc""", (active(db),))
    for raw, doc, subject, sha in rows:
        path = Path(raw)
        paths[doc].add(path)
        names[path.name.casefold()].add(doc)
        subjects[doc].add(subject)
        try:
            if any(linked(p) for p in (*reversed(path.parents),path)) or not path.is_file():
                raise ValueError
            if digest(path) != sha:
                print('Изменён',path.name,doc,'· проверьте новую редакцию')
        except (OSError,ValueError):
            print('Недоступен',path.name,doc)
    for doc, files in paths.items():
        if len(files)>1:
            print('Дубликат',doc,len(files),'копий')
        if len(subjects[doc])>1 or 'На разбор' in subjects[doc]:
            print('Проверьте предмет',doc,', '.join(sorted(subjects[doc])))
    for name,ids in names.items():
        if len(ids)>1:
            print('Редакции или одноимённые документы',name,*sorted(ids))
    print('Уникальных материалов',len(paths))


def zip_text(path):
    """Read bounded plain text inside an archive in memory. Never unpack files."""
    try:
        with zipfile.ZipFile(path) as archive:
            items = archive.infolist()
            if len(items)>500 or sum(i.file_size for i in items)>16_000_000:
                raise ValueError('Лимит ZIP')
            for info in items:
                name = PureWindowsPath(info.filename)
                if (name.drive or name.root or '..' in name.parts or ':' in info.filename
                        or stat.S_ISLNK(info.external_attr >> 16) or info.flag_bits & 1):
                    raise ValueError('Недопустимый элемент ZIP')
            for info in items:
                if not info.is_dir() and info.filename.lower().endswith('.txt'):
                    yield None, info.filename+' '+archive.read(info).decode('utf-8-sig')
    except (zipfile.BadZipFile,RuntimeError) as error:
        raise ValueError('Ошибка чтения ZIP') from error
