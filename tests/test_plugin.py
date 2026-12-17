from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "iges-study"))
import study
from reader import read, variants


class TestPlugin(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        old = study.DB
        self.addCleanup(setattr, study, "DB", old)
        study.DB = Path(tmp.name) / "test.db"

    def cli(self, *args):
        buf = StringIO()
        with redirect_stdout(buf):
            study.main(list(args))
        return buf.getvalue()

    def test_inventory(self):
        self.assertEqual(len(study.ROWS), 111)
        self.assertEqual(len({r["subject"] for r in study.ROWS}), 7)
        for i,row in enumerate(study.ROWS):
            self.assertEqual(i, row["id"])
            self.assertEqual(row["file"], f"{i:03}.pdf")
            self.assertTrue((study.DATA / row["file"]).is_file())
            if "index" in row:
                self.assertTrue((study.DATA / row["index"]).is_file())
        self.assertIn("Колебания".lower(), self.cli("колебания").lower())
        self.assertIn("001", self.cli("геометрия", "--subject", "матем"))

    def test_versions(self):
        plugin = json.loads((ROOT / ".codex-plugin/plugin.json").read_text(encoding="utf8"))
        market = json.loads((ROOT / ".agents/plugins/marketplace.json").read_text(encoding="utf8"))
        self.assertEqual(plugin["version"], market["plugins"][0]["version"])

    def test_tables(self):
        self.assertEqual(sum(map(len, study.INDEX.values())), 264)
        for key,table in study.INDEX.items():
            source = study.DATA / study.ROWS[int(key)]["file"]
            pages = dict(read(source))
            for number,row in table.items():
                text = pages[row["page"]]
                if source.suffix == ".txt":
                    text = " ".join(pages[i] for i in range(row["page"],row["page"]+1+len(row["tasks"])))
                line = " ".join(text.lower().split())
                expected = " ".join(["вариант", number, *map(str,row["tasks"])])
                self.assertIn(expected, line)
        self.assertIn("151, 163", self.cli("variant","58","4"))
        self.assertIn("147", self.cli("variant","57","30"))
        with self.assertRaises(ValueError):
            self.cli("variant","54","30")

    def test_local_variants(self):
        self.assertEqual([x[0] for x in variants([(1,"Вариант № 3 и ВАРИАНТ 30")])], [3,30])
        self.assertIn("вариант 4",self.cli("variant","054","4","--remember"))
        self.assertIn("4, 33, 62",self.cli("variant","54"))
        self.assertIn("Доступны",self.cli("variant","55"))
        self.assertIn("вариант 4",self.cli("hw","add","Физика","ДЗ","--source","54"))

    def test_journal(self):
        self.cli("hw","add","Физика","Волны","--due","2001-01-02")
        self.cli("hw","add","Химия","Коррозия","--due","2099-01-02")
        self.cli("hw","add","История","Билеты")
        self.assertIn("ПРОСРОЧЕНО",self.cli("hw","list"))
        self.assertNotIn("Коррозия",self.cli("hw","list","--week"))
        self.assertIn("без срока",self.cli("hw","list","--week"))
        self.cli("hw","update","1","--state","doing","--due","2002-03-04")
        self.assertIn("2002-03-04",self.cli("hw","list","--state","doing"))
        self.cli("hw","update","1","--state","done")
        self.assertNotIn("Волны",self.cli("hw","list","--week"))
        with self.assertRaises(ValueError):
            self.cli("hw","update","55","--state","done")

    def test_ocr(self):
        result = self.cli("ocr",str(study.DATA/"000.pdf"),"--page","3")
        self.assertIn("ГЛАВА",result.upper())
        import pymupdf
        doc = pymupdf.open()
        page = doc.new_page(width=340,height=120)
        page.insert_font(fontname='Test',fontbuffer=pymupdf.Font('helv').buffer)
        page.insert_text((20,60),"Вариант 17",fontsize=32,fontname="Test",encoding=2)
        image = study.DB.parent / "example.png"
        page.get_pixmap(matrix=pymupdf.Matrix(2,2)).save(image)
        self.assertIn("17",self.cli("variant",str(image),"--ocr"))

    def test_subjects(self):
        from retrieve import classify
        cases = {0: "Скалярное произведение векторов", 17: "Точность масштаба",
                 18: "Make up sentences, arranging the words in the correct order",
                 23: "Кто стоял у истоков исторической науки в России?",
                 36: "Основы российской государственности", 53: "Время полета тела",
                 100: "Сколько воды необходимо добавить к 8 кг этого раствора"}
        for expected, query in cases.items():
            with self.subTest(query=query):
                self.assertEqual(classify(query), expected)

    def test_retrieval(self):
        cases = [("Сколько воды необходимо добавить к 8 кг этого раствора", "хим", 102, 30, "дословно"),
                 ("Массовая доля растворенного вещества", "хим", 102, 8, "методика?"),
                 ("Время полета под углом к горизонту высота", "физ", 61, 1, "разбор?")]
        for query, subject, doc, page, label in cases:
            with self.subTest(query=query):
                result = self.cli("find", query, "--subject", subject)
                row = study.ROWS[doc]
                self.assertEqual(result.splitlines()[1],
                    f"{doc:03} · {row['subject']} · {row['title']} · {page} · {label}")
                self.assertTrue(list(read(study.DATA / row["file"], page=page)))

    def test_recognition(self):
        from retrieve import classify
        import pymupdf
        image = study.DB.parent / "task.png"
        with pymupdf.open(study.DATA / "102.pdf") as doc:
            doc[29].get_pixmap(dpi=140).save(image)
        result = self.cli("ocr", str(image), "--page", "1")
        self.assertIn("Жидкое стекло", result)
        self.assertEqual(classify(result), 100)
        matches = self.cli("find", result.split("Решение")[0])
        self.assertIn("102 · Химия · 6. Растворы · 30", matches.splitlines()[1])
        self.assertIn("Нужно условие", self.cli("find", "Реши"))

    def test_solutions(self):
        from checks import flight_error, dilution_error
        # 061 p.1 §1.34 and 102 p.30 task 3, answers checked against PDF.
        h = 9.8 * 2.2**2 / 8
        self.assertEqual(round(h, 1), 5.9)
        self.assertLess(flight_error(2.2, 9.8, h), 1e-10)
        self.assertGreater(flight_error(2.2, 9.8, 59), 1)
        water = 8 * (.4 / .1 - 1)
        self.assertEqual(water, 24)
        self.assertAlmostEqual(dilution_error(8, .4, .1, water), 0)
        with self.assertRaises(ValueError):
            dilution_error(None, .4, .1, water)
