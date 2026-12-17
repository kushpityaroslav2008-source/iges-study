import re
from datetime import date, timedelta
from pathlib import Path

from intake import content, digest
from profile_db import active


def parser(cmd):
    p = cmd.add_parser("review")
    p.add_argument(
        "action", choices=["start", "answer", "due", "progress", "correct", "stop"]
    )
    p.add_argument("--source")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--count", type=int, default=5)
    p.add_argument("--question")
    p.add_argument("--reference", default="")
    p.add_argument("--mode", choices=["blitz", "errors", "repeat"], default="blitz")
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


def run(db, a, data, by_id):
    sem = active(db)
    today = date.today()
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
        if a.mode == "blitz":
            if not a.source:
                raise ValueError("Укажите --source")
            key = str(int(a.source)) if a.source.isdecimal() else a.source
            path = source(db, data, by_id, key)
            stamp = digest(path)
            text = next((t for n, t in content(path) if (n or 1) == a.page), "")
            items = [a.question] if a.question and text else list(questions(text))
            if not items:
                raise ValueError(
                    "Нет вопросов. Проверьте страницу и задайте --question"
                )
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
            db.execute(
                """INSERT INTO queue SELECT semester,id FROM cards c WHERE semester=? AND
                ((?='repeat' AND due<=? AND EXISTS(SELECT 1 FROM attempts WHERE card=c.id)) OR (?='errors' AND (SELECT grade FROM attempts WHERE card=c.id ORDER BY id DESC LIMIT 1)<2))
                ORDER BY id LIMIT ?""",
                (sem, a.mode, str(today), a.mode, a.count),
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
        due = today + timedelta(days=(1, 3, 7)[a.grade])
        db.execute("UPDATE cards SET due=? WHERE id=?", (str(due), a.card))
        print(
            "Источник",
            source(db, data, by_id, card["source"]),
            "стр.",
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
