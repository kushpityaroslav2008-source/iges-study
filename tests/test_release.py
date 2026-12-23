from contextlib import redirect_stdout, closing
from io import StringIO
from pathlib import Path
import sys
import tempfile
import unittest
import sqlite3

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT/'skills/iges-study'
sys.path.insert(0, str(SKILL))
import study
import profile_db


class Release(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.addCleanup(setattr, study, 'DB', study.DB)
        study.DB = self.root/'homework.sqlite3'

    def cli(self, *args):
        buf = StringIO()
        with redirect_stdout(buf):
            study.main(list(map(str, args)))
        return buf.getvalue()

    def test_profile(self):
        self.cli('profile','set','Физика','format','Для тетради')
        self.cli('profile','set','Физика','format','Подробно')
        out = self.cli('profile','show')
        self.assertIn('Подробно',out)
        self.assertNotIn('Для тетради',out)
        self.cli('semester','add','Весна')
        self.assertNotIn('Подробно',self.cli('profile','show'))
        self.cli('semester','use','Исходный')
        self.cli('variant','058','4','--remember')
        ctx = self.cli('solve-context','--source','058','--task','163')
        for s in ('Подробно','стр. 2','вариант 4','Максимальная кинетическая','physics.md'):
            self.assertIn(s,ctx)
        self.cli('backup','create',self.root/'snapshot')
        self.cli('backup','restore',self.root/'snapshot','--dest',self.root/'copy')
        study.DB = self.root/'copy/homework.sqlite3'
        self.assertIn('Подробно',self.cli('profile','show'))
        self.cli('profile','remove','Физика','format')
        self.assertNotIn('Подробно',self.cli('profile','show'))

    def test_upgrade_v5(self):
        with closing(sqlite3.connect(study.DB)) as db:
            db.executescript(profile_db.SCHEMA)
            db.execute("INSERT INTO homework(title,subject) VALUES ('Тест','Физика')")
            db.execute('pragma user_version=5')
            db.commit()
        self.assertIn('Тест',self.cli('hw','list'))
        self.assertEqual(len(list(self.root.glob('before-v8-*'))),1)
        self.cli('profile','set','Физика','topic','Пружины')
        self.assertIn('Пружины',self.cli('profile','show'))

    def test_lab(self):
        report = self.root/'report.md'
        text = self.cli('lab','1,0','2','3','--unit','м','--output',report)
        self.assertIn('Среднее = 2 м',text)
        self.assertIn('0.57735',text)
        self.assertIn('1 | 1',report.read_text(encoding='utf8'))
        with self.assertRaises(FileExistsError):
            self.cli('lab','1','2','--unit','м','--output',report)
        for readings in [('1',),('nan','2'),('1','inf')]:
            with self.assertRaises(ValueError):
                self.cli('lab',*readings,'--unit','м')

    def test_check(self):
        self.assertIn('совпадает', self.cli('check','spring','1','0.05','800'))
        self.assertIn('расхождение',self.cli('check','spring','1','5','800'))
        self.assertIn('совпадает',self.cli('check','dilution','8','0.4','0.1','24'))
        with self.assertRaises(ValueError):
            self.cli('check','flight','2.2','9.8')

    def test_guides(self):
        import solve_context
        for key, name in solve_context.GUIDES.items():
            text = (SKILL/'references'/'subjects'/(name+'.md')).read_text(encoding='utf8')
            self.assertIn(study.BY_ID[key]['subject'],text)
        self.assertIn('производн', solve_context.formula_query("y′(x)"))
        self.assertIn('гидролиз',solve_context.formula_query("гидролиз солей"))
        self.assertIn('пружин',solve_context.method_query('Жёсткость пружины, кинетическая энергия'))
        self.assertIn('амплитуд',solve_context.method_query('Найти амплитуду колебаний'))

    def test_measurement_chart(self):
        import xml.etree.ElementTree as ET
        chart = self.root/'chart.svg'
        self.cli('lab', '2','2','2','--unit','м&с','--plot',chart)
        root = ET.parse(chart).getroot()
        self.assertEqual(len(root.findall('.//{*}circle')),3)
        self.assertIn('м&с',''.join(root.itertext()))

    def test_profile_safety(self):
        for text in ['один','два']:
            self.cli('profile','set','Химия','error',text)
        with self.assertRaises(ValueError):
            self.cli('profile','remove','Химия','error')
        self.cli('profile','remove','Химия','error','один')
        self.assertNotIn('один',self.cli('profile','show'))
        self.assertIn('два',self.cli('profile','show'))

    def test_cached_scan(self):
        import reader
        from unittest.mock import patch
        import pymupdf
        path = self.root/'scan.png'
        with pymupdf.open() as pdf:
            page = pdf.new_page(width=200,height=100)
            page.get_pixmap().save(path)
            with patch.object(reader, 'recognize', return_value='10 кг') as mock:
                for _ in range(2):
                    self.assertIn('10 кг',self.cli('ocr',path))
                self.assertEqual(mock.call_count,1)
                page.insert_text((20,50),'20 kg')
                page.get_pixmap().save(path)
                self.cli('ocr',path)
                self.assertEqual(mock.call_count,2)

    def test_lab_without_fake_values(self):
        with self.assertRaises(ValueError):
            self.cli('lab', '0','nan','--unit','м')
        with self.assertRaises(ValueError):
            self.cli('check','dilution','8','40','10','24')

    def test_negative_comma(self):
        self.assertIn('Среднее = -1.25', self.cli('lab','-1,2','-1,3','--unit','°C'))
