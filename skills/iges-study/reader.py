"""Read local documents without sending them to an OCR service."""
import re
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


def read(path, ocr=False, page=None):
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
                scanned = recognize(current)
                if scanned.strip() and scanned.strip() != text.strip():
                    text = (text + "\n[OCR]\n" if text.strip() else "") + scanned
            yield index + 1, text


def variants(pages):
    """Keep ambiguous matches separate. Never infer a student's roster position."""
    for number, text in pages:
        for match in HEADER.finditer(text):
            yield int(match[1]), number, " ".join(text[match.start():match.end()+85].split())
