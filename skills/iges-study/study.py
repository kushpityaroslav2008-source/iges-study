"""Offline search. Python 3.10+."""
import argparse
import json
import sys
import unicodedata
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"


def norm(value):
    return unicodedata.normalize("NFC", value).casefold().replace("ё", "е")


def pages(path):
    if path.suffix.lower() == ".txt":
        yield from path.read_text(encoding="utf8").splitlines()
    elif path.suffix.lower() == ".pdf":
        import pymupdf
        with pymupdf.open(path) as doc:
            for page in doc:
                yield page.get_text()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", nargs="?", default="")
    parser.add_argument("--subject", default="")
    parser.add_argument("--local", type=Path)
    parser.add_argument("--text", action="store_true")
    args = parser.parse_args()
    rows = json.loads((DATA / "catalog.json").read_text(encoding="utf8"))
    if args.local:
        if not args.local.is_dir():
            parser.error("Папка не найдена")
        for p in sorted(args.local.rglob("*")):
            if p.is_file() and p.suffix.lower() in {".pdf",".docx",".ppt",".pptx",".txt",".zip"}:
                rows.append(dict(subject=p.relative_to(args.local).parts[0],
                                 category=p.parent.name, title=p.stem, file=str(p.resolve())))
    if not args.query and not args.subject:
        for name, count in Counter(r["subject"] for r in rows).items():
            print(name, count)
        return
    words = norm(args.query).split()
    warned = False
    for row in rows:
        if norm(args.subject) not in norm(row["subject"]):
            continue
        label = " / ".join(row[k] for k in ("subject", "category", "title"))
        path = DATA / row["file"] if row["file"] else None
        missing = [w for w in words if w not in norm(label)]
        if not missing:
            print(label, "|", path or "только каталог")
        if not (args.text and path and words):
            continue
        try:
            for num, page in enumerate(pages(path), 1):
                line = " ".join(page.split())
                value = norm(line)
                if all(w in value for w in missing) and any(w in value for w in words):
                    pos = min(value.index(w) for w in words if w in value)
                    print(label, "|", path, "#", num, line[max(0,pos-45):pos+125])
                    break
        except ImportError:
            if not warned:
                print("Для поиска внутри PDF установите PyMuPDF", file=sys.stderr)
                warned = True
        except (OSError, RuntimeError, ValueError) as error:
            print(path, error, file=sys.stderr)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
