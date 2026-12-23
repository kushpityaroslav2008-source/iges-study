import re
from datetime import date, timedelta
from pathlib import Path

from intake import content, digest
from profile_db import active


def parser(cmd):
    p = cmd.add_parser("review")
    p.add_argument(
        "action", choices=["start", "answer", "due", "progress", "correct", "stop", "plan", "summary"]
    )
    p.add_argument("--source")
    p.add_argument("--days", type=int, default=3)
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--count", type=int, default=5)
    p.add_argument("--question")
    p.add_argument("--reference", default="")
    p.add_argument("--mode", choices=["blitz", "errors", "repeat", "new"], default="blitz")
    p.add_argument("--card", type=int)
    p.add_argument("--grade", type=int, choices=[0, 1, 2])
    p.add_argument("--reply")


def source(db, data, by_id, key):
    if key.isdecimal() and int(key) in by_id:
        return data / by_id[int(key)]["file"]
    from intake import local_rows

    for r in local_rows(db, active(db)):
        if r["id"] == key:
            return Path(r["file"])
    raise ValueError("Уточните источник")


def questions(text):
    blocks = re.split(r"(?m)^\s*\d{1,3}\.\s+", text)
    for block in blocks[1:]:
        item = " ".join(re.split(r"\n\s*\d+\s*\n", block)[0].split())
        if len(item) >= 8:
            yield item
    if len(blocks) == 1:
        yield from (x.strip() for x in text.splitlines() if x.strip().endswith("?"))


def summary(db):
    rows = db.execute("""SELECT c.source,c.page,c.question,c.due,
                (SELECT grade FROM attempts WHERE card=c.id ORDER BY id DESC LIMIT 1) score
                FROM cards c WHERE semester=? ORDER BY score,due,c.id""",(active(db),)).fetchall()
    studied = [r for r in rows if r['score'] is not None]
    weak = [r for r in studied if r['score'] < 2]
    print('Проверено',len(studied),'из',len(rows),'· верно',len(studied)-len(weak))
    if studied:
        print('Ближайшее повторение', min(r['due'] for r in studied))
    if weak:
        print('Повторить', len(weak))
        for r in weak[:5]:
            print(f"{r['source']} · стр. {r['page']} · {r['question'][:130]}")


def review_pages(path):
    """Use the archive order as a text fragment index, not as printed pagination."""
    for index,(page,text) in enumerate(content(path),1):
        yield page or index,text


def exam_plan(db, a, data, by_id):
    """Build a reproducible question order for a source, without mutating the queue."""
    if not a.source or not 1 <= a.days <= 90 or not 1 <= a.count <= 100 or a.page<1:
        raise ValueError('Укажите источник, страницу, 1–90 дней и 1–100 вопросов')
    key = str(int(a.source)) if a.source.isdecimal() else a.source
    path = source(db,data,by_id,key)
    grades = {(r[0],r[1]):r[2] for r in db.execute("""
        SELECT page,question,(SELECT grade FROM attempts WHERE card=c.id ORDER BY id DESC LIMIT 1)
        FROM cards c WHERE semester=? AND source=?""",(active(db),key))}
    pool = {}
    for page,text in review_pages(path):
        page = page or 1
        if page < a.page:
            continue
        for question in questions(text):
            pair = page,question
            grade = grades.get(pair)
            pool[pair] = {0:0,1:1,None:2,2:3}[grade]
        if len(pool)>=a.count and not grades:
            break
    if not pool:
        raise ValueError('Нет вопросов в источнике')
    chosen = sorted(pool,key=pool.get)[:a.count]
    if path.suffix.lower() == '.zip':
        print('Для ZIP номер означает порядковый номер TXT внутри архива')
    print(f'{len(chosen)} вопросов · источник {key} · сначала ошибки')
    for day in range(a.days):
        group = chosen[day::a.days]
        print(f'День {day+1} ·',date.today()+timedelta(days=day))
        if not group:
            print('Повторить ошибки и проверить прогресс')
        for page,q in group:
            print(f'стр. {page} · {q[:140]}')


def run(db, a, data, by_id):
    sem = active(db)
    today = date.today()
    if a.action == "plan":
        return exam_plan(db,a,data,by_id)
    if a.action == "summary":
        return summary(db)
    if a.action == "stop":
        db.execute("DELETE FROM queue WHERE semester=?", (sem,))
        print("Очередь закрыта, история сохранена")
        return
    if a.action in ("due", "progress"):
        for r in db.execute(
            """SELECT c.*, (SELECT grade FROM attempts WHERE card=c.id ORDER BY id DESC LIMIT 1) AS score
                              FROM cards c WHERE semester=? ORDER BY due,id""",
            (sem,),
        ):
            if a.action == "progress" or (r["score"] is not None and r["due"] <= str(today)):
                print(
                    r["id"], r["source"], r["question"], r["due"], "оценка", r["score"]
                )
        return

    def current():
        return db.execute(
            "SELECT c.* FROM queue q JOIN cards c ON c.id=q.card WHERE q.semester=? ORDER BY c.id LIMIT 1",
            (sem,),
        ).fetchone()

    if a.action == "start" and not current():
        if not 1 <= a.count <= 100 or a.page < 1:
            raise ValueError("Проверьте размер тренировки и страницу")
        if a.mode in ("blitz","new"):
            if not a.source:
                raise ValueError("Укажите --source")
            key = str(int(a.source)) if a.source.isdecimal() else a.source
            path = source(db, data, by_id, key)
            stamp = digest(path)
            if path.suffix.lower() == ".pdf":
                from reader import read
                text = next(read(path,page=a.page))[1]
            else:
                text = next((t for n, t in review_pages(path) if n == a.page), "")
            items = [a.question] if a.question and text else list(questions(text))
            if not items:
                raise ValueError(
                    "Нет вопросов. Проверьте страницу и задайте --question"
                )
            if a.mode == "new":
                answered = {r[0] for r in db.execute(
                    """SELECT question FROM cards c WHERE semester=? AND source=? AND page=?
                       AND EXISTS (SELECT 1 FROM attempts WHERE card=c.id)""",(sem,key,a.page))}
                items = [q for q in items if q not in answered]
            for q in items[: a.count]:
                db.execute(
                    "INSERT OR IGNORE INTO cards(semester,source,page,question,answer,stamp,due) VALUES(?,?,?,?,?,?,?)",
                    (
                        sem,
                        key,
                        a.page,
                        q,
                        a.reference if a.question else "",
                        stamp,
                        str(today),
                    ),
                )
                db.execute(
                    "INSERT OR IGNORE INTO queue SELECT semester,id FROM cards WHERE semester=? AND source=? AND page=? AND question=?",
                    (sem, key, a.page, q),
                )
        else:
            key = str(int(a.source)) if a.source and a.source.isdecimal() else a.source
            db.execute(
                """INSERT INTO queue SELECT semester,id FROM cards c WHERE semester=? AND
                (? IS NULL OR source=?) AND
                ((?='repeat' AND due<=? AND EXISTS(SELECT 1 FROM attempts WHERE card=c.id)) OR (?='errors' AND (SELECT grade FROM attempts WHERE card=c.id ORDER BY id DESC LIMIT 1)<2))
                ORDER BY id LIMIT ?""",
                (sem, key, key, a.mode, str(today), a.mode, a.count),
            )
    if a.action in ("answer", "correct"):
        card = db.execute(
            "SELECT * FROM cards WHERE id=? AND semester=?", (a.card, sem)
        ).fetchone()
        if not card or a.grade is None:
            raise ValueError("Нужны --card и --grade")
        if digest(source(db, data, by_id, card["source"])) != card["stamp"]:
            raise ValueError("Источник изменился. Проверьте карточку")
        if a.action == "answer":
            if (
                not current()
                or current()["id"] != a.card
                or not (a.reply or "").strip()
            ):
                raise ValueError("Ответьте на текущий вопрос с --reply")
            db.execute(
                "INSERT INTO attempts(card,reply,grade,day) VALUES(?,?,?,?)",
                (a.card, a.reply, a.grade, str(today)),
            )
            db.execute("DELETE FROM queue WHERE card=?", (a.card,))
        else:
            if not db.execute(
                "UPDATE attempts SET grade=? WHERE id=(SELECT max(id) FROM attempts WHERE card=?)",
                (a.grade, a.card),
            ).rowcount:
                raise ValueError("Нет попытки")
        last = db.execute("SELECT day FROM attempts WHERE card=? ORDER BY id DESC LIMIT 1",(a.card,)).fetchone()
        due = date.fromisoformat(last[0]) + timedelta(days=(1, 3, 7)[a.grade])
        db.execute("UPDATE cards SET due=? WHERE id=?", (str(due), a.card))
        print(
            "Источник",
            source(db, data, by_id, card["source"]),
            "стр./фрагмент",
            card["page"],
            card["answer"] or "Проверьте по материалам. Эталон не задан",
            "Повтор",
            due,
        )
    r = current()
    if r:
        if digest(source(db, data, by_id, r["source"])) != r["stamp"]:
            print("Источник изменился. Проверьте карточку")
        print("Карточка", r["id"], r["question"])
    else:
        print("Очередь пуста. Итоги — review progress")
