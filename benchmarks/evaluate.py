"""Measure public CLI output on a fresh profile, never a student's index."""
from collections import Counter
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'skills' / 'iges-study'
sys.path.insert(0, str(ROOT / 'tests'))
from benchmark import cases
sys.path.insert(0, str(ROOT / 'skills/iges-study'))
from solve_context import infer_subject, choose_subject


def run(home, additional=False):
    data = SKILL / 'data'
    rows = json.loads((data / 'catalog.json').read_text(encoding='utf8'))
    extra = Path(__file__).with_name('queries.txt').read_text(encoding='utf8').splitlines()
    queries = Path(__file__).with_name("additional.txt").read_text(encoding="utf8").splitlines() if additional else cases + extra
    metrics = Counter()
    seen = set()
    sizes = {}
    for case in queries:
        doc, page, query = case.split(' ', 2)
        row = rows[int(doc)]
        if doc not in sizes:
            with pymupdf.open(data / row['file']) as pdf:
                sizes[doc] = len(pdf)
        if not 1 <= int(page) <= sizes[doc] or query in seen:
            raise ValueError(case)
        seen.add(query)
        start = time.monotonic()
        result = subprocess.check_output(
            [sys.executable, str(SKILL / 'study.py'), 'find', query, '--limit', '5'],
            env=dict(os.environ, IGES_HOME=home), encoding='utf8')
        if len(seen) == 1:
            print(f'Cold start {time.monotonic()-start:.2f}s')
        subject = row['subject'] in result.splitlines()[0]
        evidence = infer_subject(result.splitlines())
        metrics['evidence_available'] += evidence is not None
        metrics['evidence_correct'] += evidence == row['subject']
        lexical = result.splitlines()[0].split(' |')[0].removeprefix('Предмет: ')
        metrics['subject_combined'] += choose_subject('', lexical, evidence) == row['subject']
        hits = re.findall(r'^(\d{3}) · [^\n]+? · (\d+) · ', result, re.M)
        ref = (doc.zfill(3), page)
        metrics['queries'] += 1
        metrics['subject'] += subject
        metrics['document@5'] += any(d == ref[0] for d, _ in hits)
        for k in (1, 3, 5):
            metrics[f'page@{k}'] += ref in hits[:k]
        if ref not in hits or not subject:
            print(doc, page, 'subject' if not subject else '', 'page' if ref not in hits else '', query[:40])
    print(json.dumps(dict(metrics), ensure_ascii=False))


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as home:
        run(home, "--additional" in sys.argv)
