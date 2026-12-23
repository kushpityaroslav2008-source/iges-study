"""Render 15 real page regions. Check anchors, not full mathematical transcription."""
import os
from pathlib import Path
import re
import sys
import tempfile

import pymupdf

SKILL = Path(__file__).resolve().parents[1]/'skills/iges-study'
sys.path.insert(0,str(SKILL))
from reader import read

# PDF ID, physical page, expected text anchors in the top of the original.
SAMPLES = [
    (5,2,'скалярн произведен'), (7,4,'геометрическ производн'),
    (15,6,'вариант треугольник'), (17,9,'теодолит'), (17,18,'нивелир'),
    (20,3,'sentence words'), (20,6,'active voice'), (24,3,'историческ познания'),
    (24,7,'берестян грамот'), (49,4,'климатическ регион'),
    (51,14,'уровни мировоззрения'), (61,1,'полет высот'),
    (102,28,'250 глюкоз'), (102,30,'40% 10% стекло'), (104,3,'гидролиз солей'),
]


def run(root):
    passed = 0
    for doc,number,expected in SAMPLES:
        png = root/f'{doc:03}-{number}.png'
        with pymupdf.open(SKILL/'data'/f'{doc:03}.pdf') as pdf:
            page = pdf[number-1]
            rect = page.rect
            rect.y1 *= 0.62 if (doc, number) == (104, 3) else 0.41
            page.get_pixmap(clip=rect,dpi=150).save(png)
        text = next(read(png,True,1,root))[1]
        clean = re.sub(r'\s+','',text.casefold().replace('ё','е'))
        missing = [w for w in expected.split() if w not in clean]
        if missing:
            print(png.stem,'missing',missing)
        else:
            passed += 1
    print('OCR anchors',passed,'/',len(SAMPLES))


if __name__ == '__main__':
    os.environ.setdefault('OMP_THREAD_LIMIT','1')
    with tempfile.TemporaryDirectory() as root:
        run(Path(root))
