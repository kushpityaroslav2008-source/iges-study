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
    if row['priority'] != 2:
        details.append('высокий приоритет' if row['priority']==3 else 'низкий приоритет')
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
    if a.action in ("part","tick","history"):
        return change_part(db,a)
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
            output.append(detail(db,r))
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
            """INSERT INTO homework(semester,title,subject,due,source,variant,page,note,tasks,checklist,priority)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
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
                a.priority or 2,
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
            for k in ("page", "note", "state", "due", "priority")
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
    row = db.execute("SELECT * FROM homework WHERE id=?", (key,)).fetchone()
    record(db,key,show(row))
    return [sem,detail(db,row)]


def record(db, key, text):
    db.execute("INSERT INTO events VALUES(?,datetime('now'),?)",(key,text))


def parts(db, key):
    return db.execute('SELECT * FROM parts WHERE work=? ORDER BY number',(key,)).fetchall()


def detail(db, row):
    items = parts(db,row['id'])
    if not items:
        return show(row)
    count = sum(x['done'] for x in items)
    return show(row)+f" · {count}/{len(items)}" + ''.join(
        f"\n  {x['number']}. {'✓' if x['done'] else '○'} {x['title']}" for x in items)


def change_part(db, a):
    row = db.execute("SELECT * FROM homework WHERE id=? AND semester=?", (a.id,active(db))).fetchone()
    if not row:
        raise ValueError('Задание не найдено')
    if a.action == 'history':
        return [detail(db,row)]+[f'{ts} UTC · {note}' for ts,note in db.execute(
            'SELECT stamp,detail FROM events WHERE work=? ORDER BY rowid',(a.id,))]
    if a.action == 'part':
        title = a.title.strip()
        if not title:
            raise ValueError('Пустой пункт')
        db.execute('INSERT INTO parts(work,number,title) SELECT ?,coalesce(max(number),0)+1,? FROM parts WHERE work=?',
                   (a.id,title,a.id))
        record(db,a.id,'Новый пункт · '+title)
    else:
        if not db.execute('UPDATE parts SET done=? WHERE work=? AND number=?',
                          (int(not a.reopen),a.id,a.number)).rowcount:
            raise ValueError('Пункт не найден')
        record(db,a.id,f"Пункт {a.number} · "+('снова открыт' if a.reopen else 'готов'))
    return [detail(db,row)]


def plan(db, a):
    today = date.today()
    end = today + timedelta(days=a.days-1)
    sem = active(db)
    print(f'{sem} · {today} — {end}')
    rows = db.execute("""SELECT h.*,count(p.number) total, coalesce(sum(p.done),0) finished
        FROM homework h LEFT JOIN parts p ON p.work=h.id
        WHERE h.semester=? AND h.state!='done' AND (h.due IS NULL OR h.due<=?)
        GROUP BY h.id ORDER BY h.due IS NULL,h.due,h.priority DESC,h.id""",(sem,str(end)))
    visible = 0
    for r in rows:
        if a.subject and a.subject.casefold() not in r['subject'].casefold():
            continue
        if visible < a.limit:
            count = f" · {r['finished']}/{r['total']}" if r['total'] else ''
            print(show(r)+count)
        visible += 1
    if not visible:
        print('Нет открытых заданий')
    if visible > a.limit:
        print('Ещё',visible-a.limit,'· увеличьте --limit')
    if not a.subject:
        due = db.execute("""SELECT count(*) FROM cards WHERE semester=? AND due<=?
          AND EXISTS(SELECT 1 FROM attempts WHERE card=cards.id)""",(sem,str(end))).fetchone()[0]
        if due:
            print('Карточек для повторения за период',due)
