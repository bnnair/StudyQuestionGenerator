"""Read a chapter PDF once and cache it: page text (vision OCR for scanned pages),
embedded pictures, and a chapter title. Cached under cache/chapters/<id>/ and
refreshed automatically when the PDF changes."""
from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

import pymupdf

from .library import Chapter, ignore_word
from .llm import LLM, LLMError, image_bytes
from .settings import CACHE_DIR

log = logging.getLogger(__name__)

MIN_PAGE_TEXT = 40     # fewer characters than this => treat page as scanned
MIN_IMG_SIDE = 120     # skip icons / bullets
MAX_IMG_ASPECT = 3.0   # skip banners such as the school header strip
Progress = Callable[[str], None]


def _noop(_: str) -> None:
    pass


def fingerprint(p: Path) -> str:
    st = p.stat()
    return f"{st.st_size}-{int(st.st_mtime)}"


def _chapter_dir(ch: Chapter) -> Path:
    return CACHE_DIR / "chapters" / ch.id


@dataclass
class ChapterData:
    id: str
    source: str
    fingerprint: str
    title: str
    kind: str
    pages: list[str]
    images: list[str] = field(default_factory=list)   # file names inside the cache dir
    scanned_pages: list[int] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n\n".join(f"[Page {i + 1}]\n{t}" for i, t in enumerate(self.pages) if t.strip())

    @property
    def heading(self) -> str:
        """The chapter's title plus the first lines of page 1."""
        first = next((p for p in self.pages if p.strip()), "")
        lines = [ln.strip() for ln in first.splitlines() if ln.strip()][:2]
        return " / ".join([self.title, *lines])

    @property
    def ignored_because(self) -> str:
        """The ignore-word (e.g. 'composition') in the heading, or '' if the chapter is used."""
        return ignore_word(self.heading)

    def image_paths(self) -> list[Path]:
        d = CACHE_DIR / "chapters" / self.id
        return [d / n for n in self.images if (d / n).exists()]


def load_cached(ch: Chapter) -> ChapterData | None:
    f = _chapter_dir(ch) / "data.json"
    if not f.exists():
        return None
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        if d.get("fingerprint") != fingerprint(ch.path):
            return None
        return ChapterData(**d)
    except (OSError, ValueError, TypeError):
        return None


OCR_SYSTEM = "You are a precise OCR engine for school worksheets."
OCR_PROMPT = ("Transcribe all text on this page exactly, in its original language and script. Keep "
              "question numbers, options and headings. For each picture write [Picture: short "
              "description]. Output plain text only.")
TITLE_SYSTEM = "You catalogue school study material. Reply with JSON only."
TITLE_PROMPT = """File name: {name}
Beginning of the document:
\"\"\"{text}\"\"\"

Return JSON: {{"title": "<the chapter / lesson / topic name, in the document's language, e.g. 'Lesson 4 – Transport'>",
"kind": "<one of: lesson notes, classwork, worksheet, answer key, assessment, syllabus, other>"}}"""


def _extract_images(doc: pymupdf.Document, out: Path) -> list[str]:
    seen_xref: set[int] = set()
    seen_hash: set[str] = set()
    names: list[str] = []
    for pno, page in enumerate(doc):
        for info in page.get_images(full=True):
            xref, smask, w, h = info[0], info[1], info[2], info[3]
            if xref in seen_xref:
                continue
            seen_xref.add(xref)
            if min(w, h) < MIN_IMG_SIDE or max(w, h) / max(1, min(w, h)) > MAX_IMG_ASPECT:
                continue
            try:
                pix = pymupdf.Pixmap(doc, xref)
                if smask:
                    try:
                        pix = pymupdf.Pixmap(pix, pymupdf.Pixmap(doc, smask))
                    except Exception:  # noqa: BLE001
                        pass
                if pix.colorspace and pix.colorspace.n > 3:
                    pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
                png = pix.tobytes("png")
            except Exception as e:  # noqa: BLE001
                log.debug("skipped an unreadable picture (%s): %s", xref, e)
                continue
            digest = hashlib.md5(png).hexdigest()
            if digest in seen_hash:
                continue
            seen_hash.add(digest)
            name = f"img_p{pno + 1}_{len(names) + 1}.png"
            (out / name).write_bytes(png)
            names.append(name)
    return names


def ingest(ch: Chapter, llm: LLM | None, progress: Progress = _noop) -> ChapterData:
    out = _chapter_dir(ch)
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.png"):
        old.unlink()

    doc = pymupdf.open(ch.path)
    pages: list[str] = []
    scanned: list[int] = []
    for i, page in enumerate(doc):
        progress(f"{ch.display_name}: reading page {i + 1} of {len(doc)}")
        text = page.get_text().strip()
        if len(text) < MIN_PAGE_TEXT:
            png = page.get_pixmap(dpi=150).tobytes("png")
            (out / f"page_{i + 1}.png").write_bytes(png)
            if llm is not None:
                progress(f"{ch.display_name}: page {i + 1} is scanned, reading it with the vision model")
                try:
                    text = llm.chat(OCR_SYSTEM, OCR_PROMPT, images=[png], temperature=0)
                    scanned.append(i + 1)
                except LLMError as e:
                    log.warning("Could not read scanned page %s of %s: %s", i + 1, ch.path.name, e)
        pages.append(text)

    progress(f"{ch.display_name}: collecting pictures")
    images = _extract_images(doc, out)
    doc.close()

    title, kind = ch.display_name, ""
    joined = "\n".join(pages).strip()
    if llm is not None and joined:
        progress(f"{ch.display_name}: naming the chapter")
        try:
            d = llm.chat_json(TITLE_SYSTEM, TITLE_PROMPT.format(name=ch.display_name, text=joined[:2500]),
                              temperature=0)
            if isinstance(d, dict):
                title = str(d.get("title") or title).strip()
                kind = str(d.get("kind") or "").strip()
        except LLMError as e:
            log.warning("Could not get the chapter title of %s: %s", ch.path.name, e)

    data = ChapterData(id=ch.id, source=str(ch.path), fingerprint=fingerprint(ch.path), title=title,
                       kind=kind, pages=pages, images=images, scanned_pages=scanned)
    (out / "data.json").write_text(json.dumps(asdict(data), ensure_ascii=False, indent=1), encoding="utf-8")
    return data


# ---------------------------------------------------------------- picture captions

CAPTIONS_FILE = CACHE_DIR / "captions.json"
CAPTION_SYSTEM = "You describe pictures from primary-school worksheets. Reply with JSON only."
CAPTION_PROMPT = ('Return JSON: {"caption": "<one line: what the picture shows>", '
                  '"labelable": <true if it is a diagram or picture with distinct parts a student could '
                  'label, e.g. parts of a plant, tooth, flower, map, machine; false for photos of people, '
                  'logos, tables, text, or decorations>}')


def _file_key(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest()


def caption_images(paths: list[Path], llm: LLM, progress: Progress = _noop) -> dict[str, dict]:
    """Return {str(path): {"caption", "labelable"}}; results are cached by file content."""
    cache: dict[str, dict] = {}
    if CAPTIONS_FILE.exists():
        try:
            cache = json.loads(CAPTIONS_FILE.read_text(encoding="utf-8"))
        except ValueError:
            cache = {}
    result: dict[str, dict] = {}
    for i, p in enumerate(paths):
        try:
            key = _file_key(p)
        except OSError:
            continue
        if key not in cache:
            progress(f"Looking at picture {i + 1} of {len(paths)}: {p.name}")
            try:
                d = llm.chat_json(CAPTION_SYSTEM, CAPTION_PROMPT, images=[image_bytes(p, 1024)], temperature=0)
                cache[key] = {"caption": str(d.get("caption", "")), "labelable": bool(d.get("labelable"))}
            except (LLMError, OSError, AttributeError) as e:
                log.warning("Could not describe the picture %s: %s", Path(p).name, e)
                continue
            CAPTIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
            CAPTIONS_FILE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
        result[str(p)] = cache[key]
    return result
