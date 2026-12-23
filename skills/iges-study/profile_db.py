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


PROFILE = """CREATE TABLE student_notes(
    semester TEXT NOT NULL, subject TEXT NOT NULL, kind TEXT NOT NULL,
    value TEXT NOT NULL, PRIMARY KEY(semester, subject, kind, value))"""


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


V10 = (
    "ALTER TABLE homework ADD COLUMN priority INTEGER NOT NULL DEFAULT 2 CHECK(priority BETWEEN 1 AND 3)",
    "CREATE TABLE parts(work INTEGER, number INTEGER, title TEXT NOT NULL, done INTEGER DEFAULT 0, PRIMARY KEY(work,number))",
    "CREATE TABLE events(work INTEGER, stamp TEXT NOT NULL, detail TEXT NOT NULL)",
    "CREATE INDEX events_work ON events(work)",
    "CREATE INDEX homework_plan ON homework(semester,state,due)",
    "CREATE INDEX attempts_card ON attempts(card,id)",
)


def validate(db, version):
    """Reject unrelated SQLite files before restoring or modifying the profile."""
    tables = {'homework': 'id subject title state due source variant'}
    if version == 0:
        tables['preferences'] = 'source variant'
    elif version in (5, 8, 10):
        tables.update(semesters='name', config='active', choices='semester source variant',
                      materials='id sha', links='semester path doc subject category batch message proposal manual', cards='id semester source page question answer stamp due',
                      attempts='id card reply grade day', queue='semester card')
        tables['homework'] += ' semester page tasks note checklist'
        if version >= 8:
            tables['student_notes'] = 'semester subject kind value'
        if version == 10:
            tables.update(parts='work number title done', events='work stamp detail')
            tables['homework'] += ' priority'
    else:
        raise ValueError('Неизвестная версия профиля')
    real = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table, fields in tables.items():
        if table not in real or not set(fields.split()) <= {r[1] for r in db.execute(f'PRAGMA table_info({table})')}:
            raise ValueError(f'Некорректный профиль, проверьте таблицу {table}')
    if version and db.execute('SELECT count(*) FROM config JOIN semesters ON active=name').fetchone()[0] != 1:
        raise ValueError('Не найден активный семестр')


def database(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=3)
    db.row_factory = sqlite3.Row
    try:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 10:
            validate(db,version)
            return db
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 10:
            db.commit()
            return db
        if version not in (0,5,8):
            raise ValueError('Неизвестная версия профиля')
        snapshot = None
        if version or db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
            check(db)
            validate(db, version)
            target = {0:5,5:8,8:10}[version]
            with closing(sqlite3.connect(path)) as reader:
                snapshot = backup(reader, path.with_name(f"before-v{target}-{time.time_ns()}.sqlite3"))
        try:
            if version == 0:
                old = {}
                if snapshot:
                    for table in ('homework','preferences'):
                        old[table] = set(map(tuple,db.execute('SELECT * FROM '+table)))
                for statement in SCHEMA.split(';'):
                    if statement.strip():
                        db.execute(statement)
                for table, query in [
                    ('homework','SELECT id,title,subject,due,state,variant,source FROM homework'),
                    ('preferences','SELECT source,variant FROM choices'),
                ]:
                    if table in old and old[table] != set(map(tuple, db.execute(query))):
                        raise ValueError('Изменились старые записи')
            if version < 8:
                db.execute(PROFILE)
            for sql in V10:
                db.execute(sql)
            validate(db, 10)
            check(db)
            db.execute("PRAGMA user_version=10")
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
                validate(src, src.execute("PRAGMA user_version").fetchone()[0])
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
