"""Local student state. No network or plugin-directory writes."""

from datetime import date, timedelta

STATES = ("todo", "doing", "done")
LABELS = dict(zip(STATES, ("К выполнению", "В работе", "Сдано")))


from profile_db import active


def preference(db, source, value=None):
    key = (active(db), source)
    if value is not None:
        db.execute("INSERT OR REPLACE INTO choices VALUES (?,?,?)", (*key, value))
    row = db.execute(
        "SELECT variant FROM choices WHERE semester=? AND source=?", key
    ).fetchone()
    return row[0] if row else None


def show(row):
    late = (
        row["state"] != "done" and row["due"] and row["due"] < date.today().isoformat()
    )
    details = [
        f"#{row['id']}",
        LABELS[row["state"]],
        row["subject"],
        row["title"],
        row["due"] or "без срока",
    ]
    if late:
        details.append("ПРОСРОЧЕНО")
    if row["source"] is not None:
        details.append(f"материал {str(row['source']).zfill(3)}")
    if row["variant"]:
        details.append(f"вариант {row['variant']}")
    if row["page"]:
        details.append(f"стр. {row['page']}")
    if row["tasks"]:
        details.append("задачи " + row["tasks"])
    if row["checklist"]:
        details.append("этап " + LAB[row["checklist"] - 1])
    if row["note"]:
        details.append(row["note"])
    return " · ".join(details)


LAB = ("измерения", "расчёты", "отчёт", "защита")


def homework(db, a):
    sem = active(db)
    if a.action in ("list", "export"):
        today = date.today()
        groups = ["Просрочено", "Сегодня", "До конца периода", "Без срока"]
        rows = []
        output = [sem]
        last = None
        for r in db.execute(
            "SELECT * FROM homework WHERE semester=? ORDER BY state='done',due IS NULL,due,id",
            (sem,),
        ):
            if (a.state and a.state != r["state"]) or (
                a.subject and a.subject.casefold() not in r["subject"].casefold()
            ):
                continue
            d = date.fromisoformat(r["due"]) if r["due"] else None
            if a.week:
                if r["state"] == "done" or d and d > today + timedelta(days=6):
                    continue
                group = 3 if not d else 0 if d < today else 1 if d == today else 2
                if group != last:
                    output.append(groups[group])
                    last = group
            rows.append(r)
            output.append(show(r))
        if a.action == "export":
            from calendar_out import export

            export(rows, a.output)
            return [sem]
        return output if rows else [sem, "Нет заданий"]
    if a.action == "add":
        if not a.title.strip() or not a.subject.strip():
            raise ValueError("Пустое название")
        if (
            not a.repeat
            and db.execute(
                "SELECT 1 FROM homework WHERE semester=? AND title=? AND subject=? AND state!='done' AND source IS ?",
                (sem, a.title.strip(), a.subject.strip(), a.source),
            ).fetchone()
        ):
            raise ValueError("Уже записано. Для повтора --repeat")
        key = db.execute(
            """INSERT INTO homework(semester,title,subject,due,source,variant,page,note,tasks,checklist)
            VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (
                sem,
                a.title.strip(),
                a.subject.strip(),
                a.due,
                a.source,
                a.variant,
                a.page,
                a.note or "",
                a.tasks,
                1 if a.lab else 0,
            ),
        ).lastrowid
    else:
        key = a.id
        if not db.execute(
            "SELECT 1 FROM homework WHERE semester=? AND id=?", (sem, key)
        ).fetchone():
            raise ValueError("Задание не найдено")
        fields = {
            k: getattr(a, k)
            for k in ("page", "note", "state", "due")
            if getattr(a, k) is not None
        }
        if a.clear_due:
            fields["due"] = None
        if a.step:
            fields["checklist"] = LAB.index(a.step) + 1
        if not fields:
            raise ValueError("Укажите изменение")
        for col, val in fields.items():
            db.execute(f"UPDATE homework SET {col}=? WHERE id=?", (val, key))
    return [
        sem,
        show(db.execute("SELECT * FROM homework WHERE id=?", (key,)).fetchone()),
    ]
