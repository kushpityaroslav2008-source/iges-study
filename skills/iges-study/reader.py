"""Read local documents without sending them to an OCR service."""
import re
import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from shutil import copyfile

MODELS = Path(__file__).resolve().parent / "tessdata"
HEADER = re.compile(r"вариант\s*(?:№|#|:)?\s*(\d{1,4})\b", re.I)


def recognize(page):
    # MuPDF on Windows can reject non-ASCII Tesseract paths.
    with TemporaryDirectory() as tmp:
        folder = MODELS
        if not str(folder).isascii():
            folder = Path(tmp)
            for name in ("rus.traineddata", "eng.traineddata"):
                copyfile(MODELS / name, folder / name)
        layer = page.get_textpage_ocr(language="rus+eng", dpi=260,
                                      full=True, tessdata=str(folder))
        return page.get_text(textpage=layer)


def scan_cached(page, cache):
    """Reuse identical rendered scans; skip caching on I/O failure."""
    if cache is None:
        return recognize(page)
    import pymupdf
    # Key on the original bytes so a replaced upload cannot reuse stale numbers.
    path = Path(page.parent.name)
    text = None
    try:
        stat = path.stat()
        if stat.st_size > 32 * 1024**2:
            return recognize(page)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        key = f"rus+eng:260:{pymupdf.VersionBind}:{digest}:{page.number}"
        cache.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(cache/'ocr.sqlite3')) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS scans(key TEXT PRIMARY KEY, body TEXT)")
            row = db.execute("SELECT body FROM scans WHERE key=?", (key,)).fetchone()
            if row:
                return row[0]
            text = recognize(page)
            if text.strip():
                db.execute("INSERT OR REPLACE INTO scans VALUES(?,?)", (key,text))
                db.execute("DELETE FROM scans WHERE rowid NOT IN (SELECT rowid FROM scans ORDER BY rowid DESC LIMIT 32)")
            return text
    except (OSError, sqlite3.Error):
        return recognize(page) if text is None else text


def read(path, ocr=False, page=None, cache=None):
    if path.suffix.lower() == ".txt":
        for n, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            if page is None or n == page:
                yield n, line
        return
    if path.suffix.lower() not in {".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff"}:
        raise ValueError("Нужен PDF, TXT, JPEG, PNG или TIFF")
    import pymupdf
    with pymupdf.open(path) as doc:
        if page is not None and not 1 <= page <= len(doc):
            raise ValueError("Страница вне диапазона")
        for index in range(len(doc)) if page is None else [page - 1]:
            current = doc[index]
            text = current.get_text()
            # Keep short, valid formula layers when OCR loses symbols.
            if ocr and (not text.strip() or "\ufffd" in text or
                        (len(text.strip()) < 30 and current.get_images())):
                scanned = scan_cached(current, cache)
                if scanned.strip() and scanned.strip() != text.strip():
                    text = (text + "\n[OCR]\n" if text.strip() else "") + scanned
            yield index + 1, text


def variants(pages):
    """Keep ambiguous matches separate. Never infer a student's roster position."""
    for number, text in pages:
        for match in HEADER.finditer(text):
            yield int(match[1]), number, " ".join(text[match.start():match.end()+85].split())
