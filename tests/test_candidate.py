import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from datetime import date, timedelta
from io import StringIO
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "iges-study"))
import intake
import page_index
import profile_db
import study


class Candidate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "Мой профиль"
        self.root.mkdir()
        self.db = self.root / "homework.sqlite3"
        override = patch.object(study, "DB", self.db)
        override.start()
        self.addCleanup(override.stop)

    def cli(self, *args):
        buf = StringIO()
        with redirect_stdout(buf):
            study.main(list(map(str, args)))
        return buf.getvalue()

    def test_migration(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript("""CREATE TABLE preferences(source INTEGER PRIMARY KEY,variant INTEGER);
            INSERT INTO preferences VALUES(58,4);
            CREATE TABLE homework(id INTEGER PRIMARY KEY,title,subject,due,state,variant,source);
            INSERT INTO homework VALUES(12,'Работа','Физика','2024-02-29','done',4,58);""")
            db.execute("BEGIN EXCLUSIVE")
            with self.assertRaises(sqlite3.OperationalError):
                self.cli("hw", "list")
            db.rollback()
        with patch.object(profile_db, "SCHEMA", profile_db.SCHEMA + "invalid;"):
            with self.assertRaises(ValueError):
                self.cli("hw", "list")
        self.assertIn("#12", self.cli("hw", "list"))
        self.assertIn("151, 163", self.cli("variant", 58))
        self.assertIn("Сдано", self.cli("hw", "list"))
        self.assertTrue(list(self.root.glob("before-v5*")))
        self.cli("backup", "create", self.root / "copy")
        self.cli("backup", "restore", self.root / "copy", "--dest", self.root / "new")
        with closing(sqlite3.connect(self.root / "new" / self.db.name)) as db:
            self.assertEqual(db.execute("select id from homework").fetchone()[0], 12)
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("pragma user_version=9")
        with self.assertRaises(ValueError):
            self.cli("hw", "list")

    def test_semesters(self):
        self.cli("variant", 58, 4, "--remember")
        a = ("hw", "add", "Физика", "Волны", "--source", 58, "--lab")
        self.assertIn("151, 163", self.cli(*a))
        with self.assertRaises(ValueError):
            self.cli(*a)
        self.cli("variant", 58, 5, "--remember")
        self.assertIn("151, 163", self.cli("hw", "update", 1, "--step", "защита"))
        self.cli("semester", "add", "Весна")
        self.assertNotIn("Волны", self.cli("hw", "list"))
        self.assertIn("Доступны", self.cli("variant", 58))
        with self.assertRaises(ValueError):
            self.cli("hw", "update", 1, "--state", "done")
        self.cli("semester", "use", "Исходный")
        self.assertIn("защита", self.cli("hw", "list"))

    def test_calendar(self):
        today = date.today()
        for i in [-2, 0, 6, 7]:
            self.cli(
                "hw",
                "add",
                "Химия",
                "Вода; " + str(i) + "я" * 72,
                "--due",
                today + timedelta(days=i),
                "--note",
                "секрет",
            )
        self.cli("hw", "add", "Тест", "позже")
        week = self.cli("hw", "list", "--week")
        for s in ["Сегодня", "Просрочено", "До конца периода", "Без срока"]:
            self.assertIn(s, week)
        ids = []
        for i in range(2):
            f = self.root / f"{i}.ics"
            self.cli("hw", "export", "--week", "--output", f)
            b = f.read_bytes()
            self.assertTrue(all(len(line) <= 75 for line in b.split(b"\r\n")))
            self.assertEqual(b.count(b"BEGIN:VEVENT"), 3)
            self.assertNotIn("секрет", b.decode())
            ids.append([l for l in b.splitlines() if l.startswith(b"UID:")])
        self.assertEqual(*ids)
        self.assertIn("без срока", self.cli("hw", "update", 1, "--clear-due"))

    def test_import(self):
        p = self.root / "лекция.txt"
        p.write_text("гидролиз солей", encoding="utf8")
        f = self.root / "result.json"
        f.write_text(
            json.dumps(
                dict(
                    id=9,
                    messages=[
                        dict(id=1, title="Физика"),
                        dict(
                            id=2,
                            file=p.name,
                            reply_to_message_id=1,
                            text="до пятницы",
                            date="2026-12-17T12:00:00",
                        ),
                        dict(id=3, file="../secret.txt"),
                        dict(id=4, file="инжграф.pdf"),
                    ],
                )
            )
        )
        args = ["import", "telegram", f]
        s = self.cli(*args)
        for word in ("На разбор", "2026-12-18", "Пропуск", "Исключено"):
            self.assertIn(word, s)
        self.assertFalse(self.cli("import", "list"))
        self.cli(*args, "--apply")
        self.cli(*args, "--apply")
        self.assertEqual(self.cli("import", "list").count("local-"), 1)
        doc, batch = self.cli("import", "list").split()[::3][:2]
        self.cli("import", "assign", "--subject", "Химия", "--doc", doc)
        self.cli("import", "undo", "--batch", batch)
        self.assertIn("Химия", self.cli("import", "list"))
        p.write_text("новый файл", encoding="utf8")
        self.assertIn("Редакция", self.cli(*args, "--apply"))
        self.assertIn("Недоступен", self.cli("import", "list"))
        for path in ("/etc/passwd", "C:/Windows", "\\\\server\\share", "../bad"):
            with self.assertRaises(ValueError):
                intake.safe(self.root, path)
        self.assertEqual(
            intake.deadline("до пятницы", "2024-02-29T12:00:00"), "2024-03-01"
        )

    def test_review(self):
        self.cli("review", "start", "--source", "023", "--count", 5)
        for k, g in enumerate([0, 1, 2, 2, 2], 1):
            self.cli("review", "answer", "--reply", "ответ", "--grade", g, "--card", k)
        with self.assertRaises(ValueError):
            self.cli("review", "answer", "--reply", "ответ", "--grade", 2, "--card", 5)
        self.assertIn("Карточка 1", self.cli("review", "start", "--mode", "errors"))
        self.assertIn("Карточка 1", self.cli("review", "start"))
        self.assertIn(
            "Карточка 2",
            self.cli("review", "answer", "--reply", "ответ", "--grade", 2, "--card", 1),
        )
        self.cli("review", "correct", "--grade", 0, "--card", 1)
        self.assertIn("оценка 0", self.cli("review", "progress"))

    def test_portable(self):
        self.assertEqual(study.catalog(reversed(study.ROWS))[0]["file"], "000.pdf")
        with self.assertRaises(ValueError):
            study.catalog([study.ROWS[0]] * 2)
        with (
            patch.object(study, "ROWS", [study.BY_ID[17]]),
            patch.dict(os.environ, IGES_NO_FTS="1"),
            patch.object(page_index, "find_spec", return_value=None),
        ):
            self.assertIn("017", self.cli("find", "точность масштаба"))
            self.assertIn("Обновлено 0", self.cli("index", "build"))
            self.assertIn("Совпадений нет", self.cli("find", 'сверхнебывалопатч *("'))
            self.assertTrue(json.loads(self.cli("doctor", "--json"))["data"])

    def test_control_queries(self):
        for query, expected in [
            ("колебания", "058"),
            ("механика 2026/27 ДЗ", "054"),
            ("гидролиз солей", "104"),
            ("история вопросы зачёт", "023"),
            ("функции нескольких переменных", "016"),
            ("000", "000"),
        ]:
            lines = self.cli("find", query, "--limit", 3).splitlines()
            self.assertTrue(any(l.startswith(expected + " ·") for l in lines), query)
        self.assertIn("Обновлено 0", self.cli("index", "build"))

    def test_import_office_and_undo(self):
        import zipfile

        folder = self.root / "Учебный материал"
        folder.mkdir()
        doc = folder / "Тема.docx"
        with zipfile.ZipFile(doc, "w") as z:
            z.writestr("word/document.xml", "<doc><t>Векторы и матрицы</t></doc>")
        (folder / "ошибка.docx").write_bytes(b"bad")
        with zipfile.ZipFile(folder / "Слайды.pptx", "w") as z:
            z.writestr("ppt/slides/slide4.xml", "<doc><t>Тестовая страница</t></doc>")
        with zipfile.ZipFile(folder / "внешний.docx", "w") as z:
            z.writestr("word/document.xml", "<!DOCTYPE d><doc/>")
        args = ("import", "folder", folder, "--subject", "Алгебра", "--apply")
        result = self.cli(*args)
        self.assertEqual(result.count("Пропуск"), 2)
        batch = result.splitlines()[0].split()[1]
        with patch.object(study, "ROWS", []):
            self.assertIn("· 4 ·", self.cli("find", "тестовая страница"))
        doc.rename(folder / "Новая тема.docx")
        self.assertIn("Повтор", self.cli(*args))
        self.cli("import", "undo", "--batch", batch)
        self.assertIn("Новая тема", self.cli("import", "list"))
        self.assertTrue((folder / "Новая тема.docx").exists())

    def test_boundaries(self):
        self.assertEqual(
            intake.deadline("до пятницы", "2026-12-31T12:00:00"), "2027-01-01"
        )
        self.assertEqual(
            intake.deadline("до пятницы", "2026-12-31T12:00:00+03:00"), "2027-01-01"
        )
        self.assertEqual(intake.deadline("нет даты", "2026-12-31T12:00:00"), "")
        self.assertIn("условие, стр. 2", self.cli("variant", 58, 4))
        self.assertIn(
            "задачи 4, 33, 62",
            self.cli("hw", "add", "Физика", "ДЗ", "--source", 54, "--variant", 4),
        )
        self.assertIn("без срока", self.cli("hw", "list"))
        self.assertIn(
            "не задан",
            self.cli("review", "start", "--source", "023")
            + self.cli(
                "review", "answer", "--grade", 1, "--reply", "ответ", "--card", 1
            ),
        )
        self.cli("review", "stop")
        self.assertIn("Очередь пуста", self.cli("review", "start", "--mode", "repeat"))
