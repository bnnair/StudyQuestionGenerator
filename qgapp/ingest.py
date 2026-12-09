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
from .qtypes import types_for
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
    # question types (keys) the AI found suit this PDF, out of its subject's list; None = all of them
    qtypes: list[str] | None = None
    types_sig: str = ""          # the subject's list they were chosen from ("" = not checked yet)
    other_styles: list[str] = field(default_factory=list)   # styles in the PDF that are not on the list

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
Subject: {subject}
The document (it may be cut short):
\"\"\"{text}\"\"\"

Question papers for {subject} can use these question types:
{types}

Which of them suit THIS document? Choose the types it uses or practises, and the ones its content clearly
suits (a story or lesson suits questions on the lesson and its words; a grammar worksheet suits grammar
types, not questions on a story; a sheet of sums suits sums, not word problems unless it has them).
Also list any question styles the document uses that are NOT covered by the list.

Return JSON: {{"title": "<the chapter / lesson / topic name, in the document's language, e.g. 'Lesson 4 – Transport'>",
"kind": "<one of: lesson notes, classwork, worksheet, answer key, assessment, syllabus, other>",
"types": ["<type key>", ...],
"other_styles": ["<short name of a style not in the list, e.g. 'Complete the table'>", ...]}}"""
TYPES_TEXT = 6000      # characters of the PDF the AI sees when choosing its question types


def types_sig(subject: str) -> str:
    return ",".join(t.key for t in types_for(subject))


def describe(name: str, subject: str, text: str, llm: LLM) -> dict:
    """Ask the AI for the chapter's title and kind, and which of the subject's question types suit it."""
    listing = "\n".join(f"- {t.key}: {t.label}" + (f" ({t.hint})" if t.hint else "") for t in types_for(subject))
    d = llm.chat_json(TITLE_SYSTEM, TITLE_PROMPT.format(name=name, subject=subject, text=text[:TYPES_TEXT],
                                                       types=listing), temperature=0)
    if not isinstance(d, dict):
        raise LLMError("Unexpected reply shape from the model.")
    keys = [t.key for t in types_for(subject)]
    raw = d.get("types") if isinstance(d.get("types"), list) else []
    picked = {str(x).strip() for x in raw}
    chosen = [k for k in keys if k in picked]
    others = d.get("other_styles") if isinstance(d.get("other_styles"), list) else []
    others = [str(x).strip()[:80] for x in others if str(x).strip()][:8]
    return {"title": str(d.get("title") or "").strip(), "kind": str(d.get("kind") or "").strip(),
            "qtypes": chosen or None, "other_styles": others}


def save(data: ChapterData) -> None:
    out = CACHE_DIR / "chapters" / data.id
    out.mkdir(parents=True, exist_ok=True)
    (out / "data.json").write_text(json.dumps(asdict(data), ensure_ascii=False, indent=1), encoding="utf-8")


def needs_types(data: ChapterData, subject: str) -> bool:
    """True when the PDF's question types have not been chosen from the subject's current list."""
    return bool("".join(data.pages).strip()) and data.types_sig != types_sig(subject)


def check_types(data: ChapterData, subject: str, llm: LLM) -> ChapterData:
    """Choose the question types of a PDF read earlier (or whose subject's list has changed)."""
    d = describe(Path(data.source).stem, subject, "\n".join(data.pages).strip(), llm)
    data.qtypes, data.other_styles, data.types_sig = d["qtypes"], d["other_styles"], types_sig(subject)
    save(data)
    return data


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

    title, kind, found = ch.display_name, "", {}
    joined = "\n".join(pages).strip()
    if llm is not None and joined:
        progress(f"{ch.display_name}: naming the chapter and choosing its question types")
        try:
            found = describe(ch.display_name, ch.subject, joined, llm)
            title, kind = found["title"] or title, found["kind"]
        except LLMError as e:
            log.warning("Could not get the title and question types of %s: %s", ch.path.name, e)

    data = ChapterData(id=ch.id, source=str(ch.path), fingerprint=fingerprint(ch.path), title=title,
                       kind=kind, pages=pages, images=images, scanned_pages=scanned)
    if found:
        data.qtypes, data.other_styles = found["qtypes"], found["other_styles"]
        data.types_sig = types_sig(ch.subject)
    save(data)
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
