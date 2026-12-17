"""Transactional local state and non-destructive backups."""

import sqlite3
import time
from contextlib import closing
from pathlib import Path

SCHEMA = """
CREATE TABLE semesters(name TEXT PRIMARY KEY);
INSERT INTO semesters VALUES ('Исходный');
CREATE TABLE config(active TEXT REFERENCES semesters);
INSERT INTO config VALUES ('Исходный');
CREATE TABLE IF NOT EXISTS homework(id INTEGER PRIMARY KEY,title TEXT NOT NULL,subject TEXT NOT NULL,due TEXT,state TEXT DEFAULT 'todo',variant INTEGER,source INTEGER);
ALTER TABLE homework ADD COLUMN semester TEXT DEFAULT 'Исходный';
ALTER TABLE homework ADD COLUMN note TEXT DEFAULT '';
ALTER TABLE homework ADD COLUMN page INTEGER;
ALTER TABLE homework ADD COLUMN tasks TEXT DEFAULT '';
ALTER TABLE homework ADD COLUMN checklist INTEGER DEFAULT 0;
CREATE TABLE IF NOT EXISTS preferences(source INTEGER PRIMARY KEY,variant INTEGER NOT NULL);
CREATE TABLE choices(semester TEXT,source INTEGER,variant INTEGER,PRIMARY KEY(semester,source));
INSERT INTO choices SELECT 'Исходный',source,variant FROM preferences;
DROP TABLE preferences;
CREATE TABLE materials(id TEXT PRIMARY KEY,sha TEXT UNIQUE);
CREATE TABLE links(semester TEXT,path TEXT,doc TEXT,subject TEXT,category TEXT,batch TEXT,message TEXT,proposal TEXT,manual INTEGER DEFAULT 0,PRIMARY KEY(semester,path,doc,message));
CREATE TABLE cards(id INTEGER PRIMARY KEY,semester TEXT,source TEXT,page INTEGER,question TEXT,answer TEXT,stamp TEXT,due TEXT,UNIQUE(semester,source,page,question));
CREATE TABLE attempts(id INTEGER PRIMARY KEY,card INTEGER,reply TEXT,grade INTEGER,day TEXT);
CREATE TABLE queue(semester TEXT,card INTEGER PRIMARY KEY);
"""


def active(db):
    return db.execute("SELECT active FROM config").fetchone()[0]


def check(db):
    if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise ValueError("Нарушена целостность базы")


def backup(db, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb"):
        pass
    with closing(sqlite3.connect(path)) as target:
        db.backup(target)
        check(target)
    return path


def database(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.exists() and path.stat().st_size
    db = sqlite3.connect(path, timeout=1)
    db.row_factory = sqlite3.Row
    try:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > 5:
            raise ValueError("Схема новее плагина")
        if version == 5:
            return db
        db.execute("BEGIN IMMEDIATE")
        if db.execute("PRAGMA user_version").fetchone()[0] != version:
            raise ValueError("База обновлена другим процессом. Повторите команду")
        snapshot = None
        old = {}
        if existing:
            with closing(sqlite3.connect(path)) as reader:
                check(reader)
                for table in ("homework", "preferences"):
                    old[table] = set(reader.execute("SELECT * FROM " + table))
                snapshot = backup(
                    reader, path.with_name(f"before-v5-{time.time_ns()}.sqlite3")
                )
        try:
            for statement in SCHEMA.split(";"):
                if statement.strip():
                    db.execute(statement)
            for table, query in [
                (
                    "homework",
                    "SELECT id,title,subject,due,state,variant,source FROM homework",
                ),
                ("preferences", "SELECT source,variant FROM choices"),
            ]:
                if table in old and old[table] != set(map(tuple, db.execute(query))):
                    raise ValueError("Данные изменились")
            check(db)
            db.execute("PRAGMA user_version=5")
            db.commit()
        except Exception as exc:
            raise ValueError(f"Ошибка миграции. Снимок {snapshot}. {exc}") from exc
        return db
    except BaseException:
        db.close()
        raise


def admin(db, a):
    if a.command == "backup":
        if a.action == "create":
            print(backup(db, a.path))
        else:
            if not a.path.is_file() or a.dest is None:
                raise ValueError("Нужны файл снимка и --dest НОВАЯ_ПАПКА")
            with closing(
                sqlite3.connect(a.path.as_uri() + "?mode=ro", uri=True)
            ) as src:
                check(src)
                src.execute("SELECT id FROM homework LIMIT 1")
                if src.execute("pragma user_version").fetchone()[0] > 5:
                    raise ValueError("Новая схема")
                a.dest.mkdir(parents=True, exist_ok=False)
                print(backup(src, a.dest / "homework.sqlite3"))
        print("Оригиналы по внешним путям хранятся отдельно")
        return
    if a.action != "list":
        if not a.name or not a.name.strip():
            raise ValueError("Введите название")
        if a.action == "add":
            db.execute("INSERT INTO semesters VALUES (?)", (a.name,))
        if not db.execute("SELECT 1 FROM semesters WHERE name=?", (a.name,)).fetchone():
            raise ValueError("Нет такого семестра")
        db.execute("UPDATE config SET active=?", (a.name,))
    for row in db.execute("SELECT name FROM semesters"):
        print("*" if row[0] == active(db) else "-", row[0])
