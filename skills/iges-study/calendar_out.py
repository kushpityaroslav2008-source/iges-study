from datetime import date, datetime, timedelta, timezone
from hashlib import sha256


def escape(s):
    return (
        s.replace("\\", "\\\\")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\n", "\\n")
        .replace(";", "\\;")
        .replace(",", "\\,")
    )


def fold(s):
    line = b""
    for ch in s:
        b = ch.encode()
        if len(line) + len(b) > 75:
            yield line
            line = b" "
        line += b
    yield line


def export(rows, path):
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//IGES//Study 1.0//RU"]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for r in rows:
        if not r["due"] or r["state"] == "done":
            continue
        start = date.fromisoformat(r["due"])
        end = start + timedelta(days=1)
        uid = sha256(f"{r['semester']}:{r['id']}".encode()).hexdigest()[:32]
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{uid}@iges-study",
                f"DTSTAMP:{stamp}",
                f"DTSTART;VALUE=DATE:{start:%Y%m%d}",
                f"DTEND;VALUE=DATE:{end:%Y%m%d}",
                "SUMMARY:" + escape(r["subject"] + " · " + r["title"]),
                "END:VEVENT",
            ]
        )
    lines.append("END:VCALENDAR")
    with path.open("xb") as f:
        f.write(b"\r\n".join(part for line in lines for part in fold(line)) + b"\r\n")
    print(path, lines.count("BEGIN:VEVENT"))
