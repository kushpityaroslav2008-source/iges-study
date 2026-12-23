import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class CloudContextTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name

    def context(self, *args, error=False):
        result = subprocess.run(
            [sys.executable, str(ROOT / 'skills/iges-study/solve_context.py'), *args],
            env=dict(os.environ, IGES_HOME=self.home, PYTHONUTF8='1'),
            capture_output=True, encoding='utf8')
        if error:
            self.assertNotEqual(result.returncode, 0)
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_exact_variant(self):
        output = self.context('Вариант 3. В треугольнике ABC медианы выразить вектор AB',
                              '--source', '015', '--task', '1')
        self.assertIn('015 · вариант 3 · стр. 6', output)
        self.assertIn('В треугольнике ABC медианы', output)
        self.assertIn('Высшая математика', output)

    def test_ambiguity(self):
        for query in ('Вариант 3 и вариант 5', 'Вариант 99', 'Реши'):
            self.assertIn('вариант', self.context(query, '--source', '015', error=True).lower())
        self.assertIn('условие', self.context('Реши', error=True).lower())
        self.assertIn('вариант', self.context('Вариант 3', '--source', '058',
                                              '--variant', '4', error=True).lower())
        self.assertIn('задач', self.context('--source', '058', '--variant', '4',
                                             '--task', '152', error=True).lower())

    def test_physics(self):
        output = self.context('--source', '058', '--variant', '4', '--task', '163')
        self.assertIn('058 · вариант 4 · стр. 2', output)
        self.assertIn('Максимальная кинетическая энергия', output)
        self.assertNotIn('164. Написать уравнение', output.split('Поиск')[0])

    def test_variant_inventory(self):
        from functools import lru_cache
        from unittest.mock import patch
        sys.path.insert(0, str(ROOT / 'skills/iges-study'))
        self.addCleanup(sys.path.pop, 0)
        import solve_context as context
        original = context.read

        @lru_cache(None)
        def pages(path, page=None):
            return list(original(path, page=page))

        checked = 0
        with patch.object(context, 'read', side_effect=lambda *a, **k: iter(pages(*a, **k))):
            for source, table in context.study.INDEX.items():
                for variant, entry in table.items():
                    with self.subTest(source=source, variant=variant):
                        args = int(source), int(variant), entry, None
                        if (source, variant) == ('55', '12'):
                            with self.assertRaisesRegex(ValueError, '772'):
                                context.extract(*args)
                        else:
                            fragments = context.extract(*args)
                            expected = entry['tasks'] or list(range(1, 17 if source == '15' else 6))
                            numbers = [int(context.TASK.match(t)[1]) for _, t in fragments]
                            self.assertEqual(numbers, expected)
                        checked += 1
        self.assertEqual(checked, 264)

    def test_subject_from_evidence(self):
        sys.path.insert(0, str(ROOT / 'skills/iges-study'))
        self.addCleanup(sys.path.pop, 0)
        from solve_context import evidence_subject
        geo = '017 · Инженерная геодезия · Тетрадь · 6 · текст'
        phys = '058 · Физика · Колебания · 2 · текст'
        self.assertEqual(evidence_subject([geo, geo.replace('6 ·', '9 ·')]),
                         'Инженерная геодезия')
        self.assertIsNone(evidence_subject([geo, phys]))
        self.assertIsNone(evidence_subject(['017 · Инженерная геодезия · Тетрадь · каталог']))
        self.assertIsNone(evidence_subject([geo]))
