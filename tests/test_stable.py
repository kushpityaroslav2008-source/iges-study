"""Public CLI regression cases for the 1.0 workflow."""
from contextlib import closing, redirect_stdout
from datetime import date, timedelta
from io import StringIO
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'skills/iges-study'))
import intake
import profile_db
import study


class Stable(unittest.TestCase):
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

    def test_from_v8(self):
        with closing(sqlite3.connect(study.DB)) as db:
            db.executescript(profile_db.SCHEMA)
            db.execute(profile_db.PROFILE)
            db.execute("INSERT INTO student_notes VALUES('Исходный','Физика','format','Кратко')")
            db.execute("INSERT INTO homework(title,subject) VALUES ('Кинематика','Физика')")
            db.execute('pragma user_version=8')
            db.commit()
        self.assertIn('Кинематика', self.cli('plan'))
        self.assertIn('Кратко', self.cli('profile','show'))
        self.assertEqual(len(list(self.root.glob('before-v10-*'))),1)

    def test_import_audit(self):
        a,b = self.root/'a',self.root/'b'
        a.mkdir()
        b.mkdir()
        for folder in (a,b):
            (folder/'Лекция.txt').write_text('вектор',encoding='utf8')
        self.cli('import','folder',self.root,'--apply','--subject','Физика')
        self.assertIn('Дубликат',self.cli('import','audit'))
        (a/'Лекция.txt').write_text('интеграл',encoding='utf8')
        self.assertIn('Изменён',self.cli('import','audit'))
        self.cli('import','folder',a,'--apply','--subject','Физика')
        self.assertIn('Редакции',self.cli('import','audit'))
        self.cli('semester','add','Весна')
        self.assertNotIn('Лекция',self.cli('import','audit'))

    def test_archives(self):
        path = self.root/'tasks.zip'
        with zipfile.ZipFile(path,'w') as archive:
            archive.writestr('folder/a.txt','заряд электрона')
        self.assertIn('заряд электрона',next(intake.content(path))[1])
        with zipfile.ZipFile(path,'w') as archive:
            archive.writestr('../outside.txt','bad')
        with self.assertRaises(ValueError):
            list(intake.content(path))

    def test_plan_and_subtasks(self):
        today = date.today()
        for title,days,priority in [('Дальнее',10,3),('ДЗ',1,1),('Зачёт',1,3),('Старое',-1,2)]:
            self.cli('hw','add','Физика',title,'--priority',priority,'--due',today+timedelta(days=days))
        self.cli('hw','part',3,'Билет 1')
        self.cli('hw','part',3,'Билет 2')
        result = self.cli('plan')
        self.assertNotIn('Дальнее',result)
        self.assertLess(result.index('Старое'),result.index('Зачёт'))
        self.assertLess(result.index('Зачёт'),result.index('ДЗ'))
        self.assertIn('0/2',result)
        self.cli('hw','tick',3,1)
        self.assertIn('1/2',self.cli('plan'))
        self.cli('hw','update',3,'--state','done')
        self.assertIn('Сдано',self.cli('hw','history',3))
        self.assertNotIn('Зачёт',self.cli('plan'))
        self.cli('semester','add','Лето')
        with self.assertRaises(ValueError):
            self.cli('hw','tick',3,2)
        self.assertNotIn('Старое',self.cli('plan'))

    def test_exam(self):
        text = self.cli('review','plan','--source','023','--days',3,'--count',7)
        self.assertIn('День 3',text)
        self.assertIn('7 вопросов',text)
        self.assertIn('Карточка',self.cli('review','start','--source','023','--count',2))
        self.cli('review','answer','--reply','не помню','--grade',0,'--card',1)
        self.assertIn('Карточка 2',self.cli('resume'))
        self.assertIn('Повторить',self.cli('review','summary'))
        self.cli('semester','add','Следующий')
        self.assertNotIn('Карточка 2',self.cli('resume'))

    def test_restore_invalid(self):
        bad = self.root/'bad.db'
        with closing(sqlite3.connect(bad)) as db:
            db.execute('CREATE TABLE homework(id INTEGER)')
            db.execute('pragma user_version=8')
        with self.assertRaises(ValueError):
            self.cli('backup','restore',bad,'--dest',self.root/'restored')
        self.assertFalse((self.root/'restored').exists())

    def test_query_numeric_local(self):
        (self.root/'note.txt').write_text('Гидролиз солей',encoding='utf8')
        self.cli('import','folder',self.root,'--apply')
        self.assertIn('058 ·',self.cli('find','058'))

    def test_mobile(self):
        from unittest.mock import patch
        import page_index
        with patch.object(study, 'ROWS', [study.BY_ID[58],study.BY_ID[87]]), \
                patch.object(page_index, 'sync', wraps=page_index.sync) as synced:
            result = self.cli('solve-context','--source','058','--variant',4,
                              '--task',163,'--brief','--mode','hint')
            self.assertIn('Подсказка',result)
            self.assertIn('087 ·',result)
            self.assertNotIn(str(study.DATA),result)
            self.assertEqual(synced.call_count,1)

    def test_coordinates(self):
        from unittest.mock import patch
        with patch.object(study, 'ROWS', [study.BY_ID[15]]):
            result = self.cli('find','Составить уравнение плоскости через точку A(1, −1, 0)')
            self.assertIn(' · 5 · ',result)
            result = self.cli('find','В треугольнике ABC медианы выразить вектор AB')
            self.assertIn(' · 6 · ',result)

    def test_scoped_repeats(self):
        for doc in (23,47):
            self.cli('review','start','--source',doc,'--question','Вопрос о дисциплине')
            self.cli('review','answer','--reply','не помню','--grade',0,'--card',1 if doc==23 else 2)
        out = self.cli('review','start','--mode','errors','--source','047')
        self.assertIn('Карточка 2',out)

    def test_diagnostics(self):
        self.cli('profile','show')
        self.assertIn('Схема 10', self.cli('doctor','--deep'))
        with closing(sqlite3.connect(study.DB)) as db:
            db.execute("DROP TABLE parts")
        with self.assertRaises(ValueError):
            self.cli('doctor','--deep')

    def test_mobile_subject(self):
        import solve_context
        lines = ['Предмет: уточнить по совпадениям | Варианты: —',
                 '017 · Инженерная геодезия · Тетрадь · 6 · дословно',
                 'Условие', '024 · История России · Практикум · 6 · текст']
        self.assertEqual(solve_context.infer_subject(lines),'Инженерная геодезия')
        self.assertIsNone(solve_context.infer_subject([]))

    def test_plan_continuation(self):
        self.cli('review','start','--source','023','--count',2)
        self.cli('review','answer','--reply','не знаю','--grade',0,'--card',1)
        self.assertIn('Карточка 2',self.cli('resume'))
        self.cli('review','stop')
        self.assertIn('Повторить',self.cli('resume'))

    def test_refuse_zip_overflow(self):
        z = self.root/'trick.zip'
        with zipfile.ZipFile(z,'w') as archive:
            for i in range(501):
                archive.writestr(str(i)+'.txt', 'ok')
        with self.assertRaises(ValueError):
            list(intake.content(z))

    def test_bad_cache(self):
        from unittest.mock import patch
        study.DB.with_name('index.sqlite3').write_bytes(b'Broken page cache x30')
        with patch.object(study, 'ROWS', [study.BY_ID[15]]):
            out = self.cli('index','rebuild')
            self.assertIn('Ошибки 0',out)
            self.assertIn('015 ·',self.cli('find','вектор'))

    def test_subject_priority(self):
        from solve_context import choose_subject
        self.assertEqual('История России',choose_subject('история','История России','Физика'))
        self.assertEqual('Физика',choose_subject('','История России','Физика'))
        self.assertIsNone(choose_subject('',None,None))

    def test_review_unseen(self):
        self.cli('review','start','--source','023','--count',2)
        self.cli('review','answer','--reply','не знаю','--grade',0,'--card',1)
        self.cli('review','stop')
        result = self.cli('review','start','--source','023','--mode','new','--count',1)
        self.assertIn('Карточка 2',result)

    def test_repeated_study_date(self):
        self.cli('review','start','--source','023','--count',1)
        self.cli('review','answer','--reply','ответ','--grade',2,'--card',1)
        with closing(sqlite3.connect(study.DB)) as db:
            db.execute("UPDATE attempts SET day='2025-12-30'")
            db.commit()
        self.assertIn('2026-01-02',self.cli('review','correct','--card',1,'--grade',1))

    def test_real_cases(self):
        # 015 variant 3, exercise 1. AB = 2/3 (AK - BM), checked in a non-degenerate triangle.
        from fractions import Fraction
        for a,b,c in zip((3,4),(-4,6),(7,12)):
            ak = Fraction(b+c,2)-a
            bm = Fraction(a+c,2)-b
            self.assertEqual(Fraction(2,3)*(ak-bm),b-a)
        # 017 p.4, graphical precision at 0.1 mm.
        for denominator, metres in [(10000,1),(500,.05)]:
            self.assertIn('совпадает',self.cli('check','map',denominator,0.1,metres))
        # 102 p.28, 54 g glucose / 250 g water, K=1.86 K kg/mol.
        self.assertAlmostEqual(round(-1.86 * (54/180) / .25,2),-2.23)
        self.assertIn('совпадает',self.cli('check','molarity','0.92','1.824',98,0.92*1824/98))
        self.assertIn('расхождение',self.cli('check','molarity','0.92','1.824',98,34.2))

    def test_undo_scoped(self):
        (self.root/'note.txt').write_text('Скорость точки',encoding='utf8')
        self.cli('import','folder',self.root,'--apply')
        doc = self.cli('import','list').split()[0]
        self.cli('hw','add','Физика','Скорость','--source',doc)
        self.cli('semester','add','Новый')
        batch = self.cli('import','folder',self.root,'--apply').splitlines()[0].split()[1]
        self.assertIn('Убрано связей 1',self.cli('import','undo','--batch',batch))
        self.cli('semester','use','Исходный')
        self.assertIn(doc,self.cli('import','list'))

    def test_archive_review(self):
        with zipfile.ZipFile(self.root/'questions.zip','w') as archive:
            archive.writestr('1.txt','1. Какова масса тела?')
            archive.writestr('2.txt','1. Чему равна скорость?')
        self.cli('import','folder',self.root,'--apply')
        doc = self.cli('import','list').split()[0]
        self.assertIn('Чему равна скорость?',self.cli('review','start','--source',doc,'--page',2))

    def test_invalid_columns(self):
        self.cli('profile','show')
        with closing(sqlite3.connect(study.DB)) as db:
            db.execute("DROP TABLE attempts")
            db.execute("CREATE TABLE attempts(card,grade)")
        with self.assertRaises(ValueError):
            self.cli('doctor','--deep')
