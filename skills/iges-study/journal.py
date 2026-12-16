"""Local student state. No network or plugin-directory writes."""
import sqlite3
from datetime import date, timedelta

STATES = ("todo", "doing", "done")
LABELS = dict(zip(STATES, ("К выполнению", "В работе", "Сдано")))


def database(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS homework (
            id INTEGER PRIMARY KEY, title TEXT NOT NULL, subject TEXT NOT NULL,
            due TEXT, state TEXT DEFAULT 'todo', variant INTEGER, source INTEGER
        );
        CREATE TABLE IF NOT EXISTS preferences (
            source INTEGER PRIMARY KEY, variant INTEGER NOT NULL
        );
    """)
    return db


def preference(db, source, value=None):
    if value is not None:
        db.execute("INSERT OR REPLACE INTO preferences VALUES (?,?)", (source, value))
    row = db.execute("SELECT variant FROM preferences WHERE source=?", (source,)).fetchone()
    return row[0] if row else None


def show(row):
    late = row["state"] != "done" and row["due"] and row["due"] < date.today().isoformat()
    details = [f"#{row['id']}", LABELS[row["state"]], row["subject"], row["title"],
               row["due"] or "без срока"]
    if late:
        details.append("ПРОСРОЧЕНО")
    if row["source"] is not None:
        details.append(f"материал {row['source']:03}")
    if row["variant"]:
        details.append(f"вариант {row['variant']}")
    return " · ".join(details)


def homework(db, a):
    if a.action == "list":
        query = "SELECT * FROM homework WHERE 1"
        params = []
        if a.state:
            query += " AND state=?"
            params.append(a.state)
        if a.week:
            query += " AND state!='done' AND (due IS NULL OR due<=?)"
            params.append((date.today() + timedelta(days=6)).isoformat())
        query += " ORDER BY state='done',due IS NULL,due,id"
        return [show(r) for r in db.execute(query, params)
                if not a.subject or a.subject.casefold() in r["subject"].casefold()]
    if a.action == "add":
        if not a.title.strip() or not a.subject.strip():
            raise ValueError("Укажите предмет и название")
        key = db.execute("INSERT INTO homework(title,subject,due,variant,source) VALUES(?,?,?,?,?)",
                         (a.title.strip(), a.subject.strip(), a.due, a.variant, a.source)).lastrowid
    else:
        key = a.id
        if a.state is None and a.due is None:
            raise ValueError("Укажите статус или срок")
        db.execute("UPDATE homework SET state=COALESCE(?,state), due=COALESCE(?,due) WHERE id=?",
                   (a.state, a.due, key))
    row = db.execute("SELECT * FROM homework WHERE id=?", (key,)).fetchone()
    if not row:
        raise ValueError("Задание не найдено")
    return [show(row)]
