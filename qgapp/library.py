"""Scans the root folder: [term/]subject/*.pdf, with optional subject/images/ folder."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

SKIP_DIRS = {"images", "__pycache__"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
# PDFs whose name or heading contains one of these words are not used (no questions are made from them).
# English words match anywhere ("compositionbank" too); Hindi/Marathi words must be whole words, so that
# e.g. रचनाकार ("author", common at the top of Hindi lessons) does not count as रचना.
IGNORE_WORDS = ("composition", "comprehension")
IGNORE_WORDS_HI_MR = (
    "रचना",      # composition (Hindi, Marathi)
    "निबंध",     # essay / composition (Hindi, Marathi)
    "अपठित",     # unseen passage: comprehension (Hindi, Marathi)
    "आकलन",      # comprehension (Marathi)
)
_SPLIT = re.compile(r"[\s\-–—_:;,.()/\\[\]{}\"'!?।॥|]+")


def ignore_word(*texts: str) -> str:
    """The ignore-word found in any of the texts ('' if none)."""
    for t in texts:
        low = (t or "").lower()
        for w in IGNORE_WORDS:
            if w in low:
                return w
        tokens = set(_SPLIT.split(t or ""))
        for w in IGNORE_WORDS_HI_MR:
            if w in tokens:
                return w
    return ""


def clean_name(stem: str) -> str:
    """Turn a download name like 'l-10tenaliramanandthethieves0mqvgensym' into something readable.

    School-portal downloads end in a 10-character random suffix (letters + digits); drop it.
    """
    s = stem
    m = re.search(r"([a-z0-9]{10})$", s)
    if m and len(s) > 14 and re.search(r"\d", m.group(1)) and re.search(r"[a-z]", m.group(1)):
        s = s[:-10]
    s = re.sub(r"[-_.]+", " ", s)
    s = re.sub(r"\(\d+\)", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s or stem


@dataclass(frozen=True)
class Chapter:
    path: Path
    subject: str

    @property
    def id(self) -> str:
        return hashlib.sha1(str(self.path.resolve()).lower().encode("utf-8")).hexdigest()[:16]

    @property
    def display_name(self) -> str:
        return clean_name(self.path.stem)


@dataclass
class Subject:
    name: str
    path: Path
    chapters: list[Chapter] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)   # PDF names skipped because of IGNORE_WORDS

    @property
    def images_dir(self) -> Path:
        return self.path / "images"

    def image_files(self) -> list[Path]:
        if not self.images_dir.is_dir():
            return []
        return sorted(p for p in self.images_dir.iterdir() if p.suffix.lower() in IMAGE_EXTS)


def _visible_dirs(p: Path) -> list[Path]:
    try:
        return sorted(
            d for d in p.iterdir()
            if d.is_dir() and d.name not in SKIP_DIRS and not d.name.startswith(".")
        )
    except OSError:
        return []


def _has_pdfs(p: Path) -> bool:
    try:
        return any(f.suffix.lower() == ".pdf" for f in p.iterdir() if f.is_file())
    except OSError:
        return False


def list_groups(root: Path) -> list[str]:
    """Return [''] when root holds subject folders directly, else the term folder names
    (folders whose sub-folders contain PDFs), e.g. ['FebAssessment', 'FirstHalf']."""
    if not root.is_dir():
        return []
    subs = _visible_dirs(root)
    terms = [d.name for d in subs if any(_has_pdfs(x) for x in _visible_dirs(d))]
    if terms:
        return terms
    return [""] if any(_has_pdfs(d) for d in subs) else []


def active_group(groups: list[str], term: str) -> str:
    """The term folder in use: the saved default if it still exists, else the first one."""
    if not groups:
        return ""
    return term if term in groups else groups[0]


def list_subjects(root: Path, group: str = "") -> list[Subject]:
    base = root / group if group else root
    subjects = []
    for d in _visible_dirs(base):
        pdfs = sorted((f for f in d.iterdir() if f.is_file() and f.suffix.lower() == ".pdf"),
                      key=lambda f: clean_name(f.stem).lower())
        skipped = [clean_name(f.stem) for f in pdfs if ignore_word(clean_name(f.stem), f.stem)]
        pdfs = [f for f in pdfs if not ignore_word(clean_name(f.stem), f.stem)]
        if pdfs or skipped or (d / "images").is_dir():
            subjects.append(Subject(d.name, d, [Chapter(f, d.name) for f in pdfs], skipped))
    return subjects
