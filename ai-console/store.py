"""Left column: root files are always given to the AI, folders (projects) only on request."""
import io
import re
import shutil
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree

TEXT_SUFFIXES = {".txt", ".md", ".csv", ".tsv", ".json", ".xml", ".yaml", ".yml", ".ini",
                 ".log", ".dbc", ".a2l", ".cdd", ".odx", ".py", ".c", ".h"}
BINARY_SUFFIXES = {".xlsx", ".xlsm", ".docx"}
MAX_FILE = 10 * 1024 * 1024


class Store:
    def __init__(self, root: Path, trash: Path):
        self.root, self.trash = root.resolve(), trash
        self.root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def safe_name(name):
        name = str(name).strip()
        if not name or len(name) > 120 or name.startswith(".") or "/" in name or "\\" in name \
                or any(ord(c) < 32 for c in name):
            raise ValueError(f"Niedozwolona nazwa: {name!r}")
        return name

    def path(self, folder, name=None):
        target = self.root
        if folder:
            target = target / self.safe_name(folder)
        if name is not None:
            target = target / self.safe_name(name)
        if target.is_symlink() or not target.resolve().is_relative_to(self.root):
            raise ValueError("Ścieżka poza obszarem plików")
        return target

    def files(self, folder=""):
        base = self.path(folder)
        if not base.is_dir():
            return []
        return sorted(p.name for p in base.iterdir()
                      if p.is_file() and not p.is_symlink() and not p.name.startswith("."))

    def folders(self):
        return sorted(p.name for p in self.root.iterdir()
                      if p.is_dir() and not p.is_symlink() and not p.name.startswith("."))

    def tree(self):
        return {"files": self.files(),
                "folders": [{"name": f, "files": self.files(f)} for f in self.folders()]}

    def mkdir(self, name):
        self.path(name).mkdir(exist_ok=False)

    def save(self, folder, name, content: bytes, overwrite=False):
        if len(content) > MAX_FILE:
            raise ValueError("Plik większy niż 10 MB")
        name = self.safe_name(name)
        if name.lower().endswith(".pcf"):
            name = name[:-4] + ".txt"
        suffix = Path(name).suffix.lower()
        if suffix not in TEXT_SUFFIXES | BINARY_SUFFIXES:
            raise ValueError(f"Nieobsługiwany typ pliku: {suffix or name} (tekst, .pcf, .xlsx, .docx)")
        if folder and not self.path(folder).is_dir():
            raise ValueError("Nie ma takiego folderu")
        target = self.path(folder, name)
        if target.exists() and not overwrite:
            raise ValueError(f"Plik {name} już istnieje")
        if target.exists():
            self._trash(target)
        target.write_bytes(content)
        return name

    def _trash(self, target):
        self.trash.mkdir(parents=True, exist_ok=True)
        shutil.move(str(target), str(self.trash / f"{time.time_ns()}-{target.name}"))

    def delete(self, folder, name=None):
        if not folder and name is None:
            raise ValueError("Nie można usunąć całego obszaru plików")
        target = self.path(folder, name)
        if not target.exists():
            raise ValueError("Nie ma takiego elementu")
        self._trash(target)

    def read_text(self, folder, name):
        path = self.path(folder, name)
        raw = path.read_bytes()
        suffix = path.suffix.lower()
        try:
            if suffix in (".xlsx", ".xlsm"):
                return xlsx_text(raw)
            if suffix == ".docx":
                return docx_text(raw)
        except Exception as error:
            return f"[NIE UDAŁO SIĘ ODCZYTAĆ PLIKU {name}: {error}]"
        for encoding in ("utf-8-sig", "cp1250"):
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError:
                pass
        return raw.decode("latin-1")

    def mentioned(self, message):
        """Folders named in the message as a whole word."""
        return [f for f in self.folders()
                if re.search(rf"(?<!\w){re.escape(f)}(?!\w)", message, re.IGNORECASE)]

    def context(self, projects, limit=400_000):
        """Text for the AI: every root file plus files of the selected projects only."""
        wanted = [("", n) for n in self.files()]
        for project in projects:
            if project in self.folders():
                wanted += [(project, n) for n in self.files(project)]
        parts, used, cut = [], 0, []
        for folder, name in wanted:
            label = f"{folder}/{name}" if folder else name
            text = self.read_text(folder, name)
            if used + len(text) > limit:
                cut.append(label)
                text = text[:max(0, limit - used)] + "\n[PLIK UCIĘTY - za duży]"
            used += len(text)
            parts.append(f'<plik nazwa="{label}">\n{text}\n</plik>')
        labels = [f"{f}/{n}" if f else n for f, n in wanted]
        return "\n\n".join(parts), labels, cut


def xlsx_text(raw):
    from openpyxl import load_workbook
    book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    lines = []
    for sheet in book.worksheets:
        lines.append(f"## Arkusz: {sheet.title}")
        for row in sheet.iter_rows():
            cells = [f"{c.coordinate}={c.value}" for c in row if c.value not in (None, "")]
            if cells:
                lines.append(" | ".join(cells))
    return "\n".join(lines)


def docx_text(raw):
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        if archive.getinfo("word/document.xml").file_size > 4 * MAX_FILE:
            raise ValueError("dokument za duży")
        root = ElementTree.fromstring(archive.read("word/document.xml"))
    return "\n".join("".join(t.text or "" for t in p.iter(ns + "t")) for p in root.iter(ns + "p"))
