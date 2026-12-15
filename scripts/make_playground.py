"""Create a playground folder full of broken Hebrew files, for trying the tools by hand.

Run from the project folder:
    uv run python scripts/make_playground.py

Every run deletes the playground and creates it again, so you can start over after
fixing things. It prints the command that starts the MCP Inspector on it.
"""

import shutil
import zipfile
from pathlib import Path

from hebrew_doctor.logic.encoding import read_as_cp1252
from hebrew_doctor.logic.reverse import fix_line

ROOT = Path(__file__).resolve().parent.parent
PLAYGROUND = ROOT / "playground"
JOURNAL = ROOT / ".playground-journal"

ZIP_FILES = {
    "דוחות/סיכום שנתי.txt": "סיכום שנת 2026".encode("utf-8"),
    "דוחות/2026/מאזן.csv": "חודש,סכום\r\nינואר,100\r\n".encode("utf-8"),
    "שלום.txt": "שלום עולם".encode("utf-8"),
    'דו"ח חודשי.txt': b"report",
}

PDF_LINES = [
    "שלום, מה שלומך?",
    "שילמתי 150 שקל בתאריך 6.12.2026",
    "פתחתי את Microsoft Word היום (ראה נספח)",
]


class RawNameInfo(zipfile.ZipInfo):
    """A ZIP entry whose name is stored as given bytes, without the UTF-8 flag (like old ZIP programs)."""

    raw_name: bytes

    def _encodeFilenameFlags(self):
        return self.raw_name, self.flag_bits & ~0x800


def write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def make_encoding() -> None:
    folder = PLAYGROUND / "encoding"
    write(folder / "list.csv", "שם,עיר,טלפון\r\nכהן,ירושלים,02-1234567\r\nלוי,בני ברק,03-7654321\r\n".encode("cp1255"))
    write(folder / "subtitles.srt", "1\r\n00:00:01,000 --> 00:00:03,000\r\nשלום לכולם\r\n\r\n2\r\n00:00:04,000 --> 00:00:06,000\r\nברוכים הבאים\r\n".encode("cp1255"))
    write(folder / "saved.txt", read_as_cp1252("זה קובץ שנפתח ונשמר בטעות".encode("cp1255")).encode("utf-8"))
    write(folder / "good.txt", "קובץ תקין לגמרי, אסור שישתנה".encode("utf-8"))


def make_reversed() -> None:
    lines = [fix_line(line) for line in PDF_LINES] + ["שורה זו כבר תקינה ונשארת כמו שהיא"]
    write(PLAYGROUND / "reversed" / "from_pdf.txt", "\r\n".join(lines).encode("utf-8"))


def make_zip() -> Path:
    zip_path = PLAYGROUND / "reports.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        for name, data in ZIP_FILES.items():
            raw = name.encode("cp862")
            info = RawNameInfo(raw.decode("cp437"))
            info.raw_name = raw
            zf.writestr(info, data)
    return zip_path


def make_zip_gibberish(zip_path: Path) -> None:
    """Extract the way old programs do: names read as cp437 come out as gibberish."""
    folder = PLAYGROUND / "zip_gibberish"
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            write(folder / info.filename.replace('"', "_"), zf.read(info))


def make_lost_names() -> None:
    """Every Hebrew letter became '_': only the original ZIP can tell the names."""
    folder = PLAYGROUND / "lost_names"
    for name, data in ZIP_FILES.items():
        write(folder / "".join("_" if ord(ch) > 127 or ch == '"' else ch for ch in name), data)


def main() -> None:
    shutil.rmtree(PLAYGROUND, ignore_errors=True)
    shutil.rmtree(JOURNAL, ignore_errors=True)
    PLAYGROUND.mkdir()
    make_encoding()
    make_reversed()
    make_zip_gibberish(make_zip())
    make_lost_names()

    print(f"Playground ready: {PLAYGROUND}")
    print("\nStart the MCP Inspector with:\n")
    print(
        "npx @modelcontextprotocol/inspector "
        f'-e HEBREW_DOCTOR_ALLOWED_DIRS="{PLAYGROUND}" '
        f'-e HEBREW_DOCTOR_DATA_DIR="{JOURNAL}" '
        f'-- uv --directory "{ROOT}" run hebrew-doctor'
    )


if __name__ == "__main__":
    main()
