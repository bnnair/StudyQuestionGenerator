"""Builds the question paper (a plain dict) from chapter material via the LLM."""
from __future__ import annotations

import hashlib
import json
import logging
import random
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Callable

from .ingest import ChapterData, caption_images
from .llm import LLM, LLMError, image_bytes
from .settings import CACHE_DIR
from .qtypes import BY_KEY, CUSTOM_FORMAT, is_math, qtype as qtype_of

log = logging.getLogger(__name__)
Progress = Callable[[str], None]
MAX_MATERIAL_CHARS = 60_000
# question types that can test any single fact, so they can be stretched to cover a whole chapter
COVERAGE_TYPES = {"mcq", "fill_blank", "true_false", "one_word", "match", "short_answer",
                  "long_answer", "custom",
                  "mental_math", "write_directed", "solve", "estimate", "word_problem"}   # maths
WORKED_TYPES = {"solve", "estimate", "word_problem"}     # maths answers that carry their working
BATCH = 12  # questions per LLM call in coverage mode (keeps replies short and complete)


@dataclass
class SectionPlan:
    key: str          # unique key in the paper, e.g. "mcq" or "custom_1"
    qtype: str        # a QTYPES key, or "custom"
    heading: str      # "" = default heading
    count: int
    marks: float      # marks per item
    lines: int
    # coverage mode: one entry per question, the key-point numbers that question must test
    groups: list[list[int]] = field(default_factory=list)


@dataclass
class PaperOptions:
    subject: str
    std: str
    language: str
    difficulty: str
    title: str
    extra: str = ""
    hide_printed_labels: bool = True
    word_bank: bool = True
    cover_all: bool = False   # write enough questions to test every key point of the chapter
    max_questions: int = 60   # upper limit in cover_all mode (points are then grouped)


def _material(chapters: list[ChapterData]) -> str:
    parts = [f"=== {c.title} ===\n{c.text}" for c in chapters]
    text = "\n\n".join(parts)
    return text[:MAX_MATERIAL_CHARS]


def _system(opts: PaperOptions) -> str:
    std = f"Std {opts.std} " if opts.std else ""
    return (f"You are an experienced primary-school teacher in India who writes printable {std}"
            f"{opts.subject} question papers. Questions must be age-appropriate, unambiguous and based "
            "only on the given study material. Reply with JSON only.")


def _section_spec(p: SectionPlan, opts: PaperOptions) -> str:
    if p.qtype == "custom":
        fmt = CUSTOM_FORMAT
        what = f'questions for the section titled "{p.heading}" (answers fit in about {p.lines} lines)'
    else:
        t = qtype_of(opts.subject, p.qtype)
        fmt = t.item_format
        what = t.label
        if p.qtype == "differentiate":
            what += f" ({p.lines} points of difference each)"
        elif p.qtype == "short_answer":
            what += " (answers of 1–2 sentences)"
        elif p.qtype == "long_answer":
            what += f" (answers of about {p.lines} lines)"
        elif p.qtype == "match":
            what += " (each item is one pair; I will shuffle column B myself)"
        elif p.qtype == "mental_math":
            what += " (one-line oral questions a child can answer in the head in under a minute)"
        elif p.qtype == "solve":
            what += (" (sums to work out on paper, like 'Arrange and add: 5608 + 2861', 'Multiply: 243 × 6' "
                     "or 'Divide 728 by 6 and write the quotient and remainder')")
        elif p.qtype == "estimate":
            what += " (round off to the nearest tens/hundreds as stated, estimate, and find the actual answer)"
        elif p.qtype == "word_problem":
            what += " (short real-life stories, each needing one or two operations)"
    return f'- "{p.key}": exactly {p.count} items — {what}. Each item: {fmt}'


MATH_RULES = """
This is a maths paper. Practise the same skills and question styles as the material, at the same level and
with numbers of the same size, but use new numbers: do not copy the material's sums. Work out every answer
step by step and check it again before writing it; a wrong answer in the key is the worst possible mistake.
Never write a question that needs a picture, abacus, blocks or a table you cannot show in plain text.
Write × for multiply and ÷ for divide."""


def _prompt(material: str, plans: list[SectionPlan], opts: PaperOptions, avoid: list[str],
            targets: str = "") -> str:
    specs = "\n".join(_section_spec(p, opts) for p in plans)
    keys = ", ".join(f'"{p.key}"' for p in plans)
    lang_note = ""
    if opts.language != "English":
        lang_note = (f" Write every question, option and answer in {opts.language} "
                     "(Devanagari script). Also give each section heading in that language.")
    avoid_note = ""
    if avoid:
        avoid_note = "\nDo not repeat these existing questions:\n" + "\n".join(f"- {q}" for q in avoid[:60])
    extra = f"\nTeacher's instructions: {opts.extra.strip()}" if opts.extra.strip() else ""
    math_note = MATH_RULES if is_math(opts.subject) else ""
    return f"""STUDY MATERIAL
<<<
{material}
>>>
The material may include worksheets and answer keys. Use them to learn the syllabus and the
question style, but write fresh questions. Cover different parts of the material; no two questions
should test the same fact.

Write a question paper. Language: {opts.language}.{lang_note} Difficulty: {opts.difficulty}.{extra}

Sections (use exactly these keys and exactly this many items):
{specs}

Rules: for fill-in-the-blanks, mark each blank with ______ (6 underscores) and give one answer per blank.
For MCQ the 4 options must be plausible and only one correct. True/false statements should be a mix of true and false.{math_note}{avoid_note}{targets}

Return ONLY this JSON:
{{"headings": {{<key>: "<section heading>"}}, "sections": {{{keys}: [items]}}}}"""


def _norm_item(qtype: str, it: dict) -> dict | None:
    if not isinstance(it, dict):
        return None
    if qtype == "mcq":
        opts = [str(o) for o in it.get("options", [])][:4]
        if not it.get("q") or len(opts) < 2:
            return None
        try:
            ans = int(it.get("answer", 0))
        except (TypeError, ValueError):
            a = str(it.get("answer", ""))
            ans = next((i for i, o in enumerate(opts) if o.strip().lower() == a.strip().lower()),
                       "abcd".find(a.strip().lower()[:1]) if a else 0)
        return {"q": str(it["q"]), "options": opts, "answer": max(0, min(len(opts) - 1, ans))}
    if qtype == "fill_blank":
        q = str(it.get("q", ""))
        answers = it.get("answers", it.get("answer", []))
        if isinstance(answers, str):
            answers = [answers]
        return {"q": q, "answers": [str(a) for a in answers]} if q else None
    if qtype == "true_false":
        a = it.get("answer")
        if isinstance(a, str):
            a = a.strip().lower() in ("true", "t", "yes", "सही", "बरोबर")
        return {"q": str(it.get("q", "")), "answer": bool(a)} if it.get("q") else None
    if qtype == "match":
        return {"left": str(it.get("left", "")), "right": str(it.get("right", ""))} if it.get("left") else None
    if qtype == "differentiate":
        pts = [[str(x) for x in p][:2] for p in it.get("points", []) if isinstance(p, (list, tuple)) and len(p) >= 2]
        return {"a": str(it.get("a", "")), "b": str(it.get("b", "")), "points": pts} if it.get("a") else None
    if not it.get("q"):
        return None
    out = {"q": str(it["q"]), "answer": str(it.get("answer", ""))}
    if qtype in WORKED_TYPES and it.get("working"):
        w = it["working"]
        out["working"] = "\n".join(map(str, w)) if isinstance(w, list) else str(w)
    return out


def _ask_sections(llm: LLM, material: str, plans: list[SectionPlan], opts: PaperOptions,
                  avoid: list[str] | None = None, targets: str = "") -> tuple[dict[str, list], dict[str, str]]:
    data = llm.chat_json(_system(opts), _prompt(material, plans, opts, avoid or [], targets), temperature=0.7)
    if not isinstance(data, dict):
        raise LLMError("Unexpected reply shape from the model.")
    raw = data.get("sections", data)
    headings = data.get("headings", {}) if isinstance(data.get("headings"), dict) else {}
    out: dict[str, list] = {}
    for p in plans:
        items = raw.get(p.key, []) if isinstance(raw, dict) else []
        norm = [n for n in (_norm_item(p.qtype, it) for it in items if it) if n]
        out[p.key] = norm[:p.count]
    return out, {k: str(v) for k, v in headings.items()}


# ---------------------------------------------------------------- whole-chapter coverage

POINTS_SYSTEM = "You are a primary-school teacher planning revision. Reply with JSON only."
POINTS_PROMPT = """STUDY MATERIAL
<<<
{material}
>>>
List EVERY distinct thing a Std {std} student is expected to learn from this material: facts, keywords and
their meanings, names, numbers, reasons, processes, examples, rules. Go through all pages in order and
miss nothing. The material may repeat itself (lesson notes plus worksheets/answer keys): merge repeats into
one point. Ignore school instructions, headers, dates and marks.
Write each point as one short, self-contained line in {language}.
Return JSON: {{"points": ["...", "..."]}}"""
MATH_POINTS_PROMPT = """STUDY MATERIAL
<<<
{material}
>>>
This is Std {std} maths material (worksheets, smart sheets, recaps, mental maths and answer keys).
List EVERY distinct skill or concept a student is expected to practise from it, one per line, e.g.
"Divide a 3-digit number by a 1-digit number and find the quotient and remainder",
"Round off a 4-digit number to the nearest hundreds", "Smallest and greatest factor of a number",
"Word problem using multiplication". Cover every exercise and question style; merge repeats.
Ignore school instructions, headers, dates and marks.
Write each point as one short, self-contained line in {language}.
Return JSON: {{"points": ["...", "..."]}}"""


def _points_file(chapters: list[ChapterData], language: str, math: bool = False) -> Path:
    sig = "|".join(f"{c.id}:{c.fingerprint}" for c in chapters) + "|" + language + ("|math" if math else "")
    return CACHE_DIR / "points" / (hashlib.sha1(sig.encode("utf-8")).hexdigest()[:16] + ".json")


def cached_key_points(chapters: list[ChapterData], language: str, math: bool = False) -> list[str] | None:
    """Key points already listed for this exact version of the chapter(s), without asking the LLM."""
    f = _points_file(chapters, language, math)
    try:
        return json.loads(f.read_text(encoding="utf-8")) or None
    except (OSError, ValueError):
        return None


def key_points(llm: LLM, chapters: list[ChapterData], opts: PaperOptions, progress: Progress) -> list[str]:
    """The chapter's testable points, cached per chapter selection + PDF version + language."""
    math = is_math(opts.subject)
    if pts := cached_key_points(chapters, opts.language, math):
        return pts
    f = _points_file(chapters, opts.language, math)
    progress("Listing every key point in the chapter…")
    d = llm.chat_json(POINTS_SYSTEM, (MATH_POINTS_PROMPT if math else POINTS_PROMPT).format(material=_material(chapters), std=opts.std or "",
                                                          language=opts.language), temperature=0.2)
    raw = d.get("points", []) if isinstance(d, dict) else d if isinstance(d, list) else []
    pts, seen = [], set()
    for x in raw:
        t = str(x).strip(" -•\t\n")
        if t and t.lower() not in seen:
            seen.add(t.lower())
            pts.append(t)
    if not pts:
        raise LLMError("Could not list the chapter's key points. Try again.")
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(pts, ensure_ascii=False, indent=1), encoding="utf-8")
    return pts


def plan_coverage(plans: list[SectionPlan], n_points: int, max_questions: int) -> list[SectionPlan]:
    """Give every key point to a question. Points are dealt round-robin to the coverage-capable
    sections, so each question type spans the whole chapter. If there are more points than
    max_questions, neighbouring points share a question."""
    cov = [p for p in plans if p.qtype in COVERAGE_TYPES and p.count > 0]
    if not cov or n_points == 0:
        return plans
    slots = max(len(cov), min(n_points, max(1, max_questions)))
    numbers = list(range(1, n_points + 1))
    size, extra = divmod(n_points, slots)
    groups, i = [], 0
    for s_ in range(slots):
        k = size + (1 if s_ < extra else 0)
        if k:
            groups.append(numbers[i:i + k])
        i += k
    dealt: dict[str, list[list[int]]] = {p.key: [] for p in cov}
    for j, g in enumerate(groups):
        dealt[cov[j % len(cov)].key].append(g)
    return [replace(p, groups=dealt[p.key], count=len(dealt[p.key])) if p.key in dealt else p for p in plans]


def _targets_text(groups: list[list[int]], points: list[str]) -> str:
    lines = []
    for i, g in enumerate(groups, 1):
        lines.append(f"{i}. " + " / ".join(f"[{n}] {points[n - 1]}" for n in g))
    return ("\n\nWrite the items IN THIS ORDER. Item number i must test the key point(s) listed for it "
            "(and nothing outside the material):\n" + "\n".join(lines))


def _cover_section(llm: LLM, material: str, plan: SectionPlan, opts: PaperOptions, points: list[str],
                   progress: Progress, avoid: list[str] | None = None) -> tuple[list, str]:
    """Write one question per group, in batches; retry once for groups that came back empty."""
    out: list[dict] = []
    heading = ""
    todo = list(plan.groups)
    for attempt in range(2):
        missing: list[list[int]] = []
        for b in range(0, len(todo), BATCH):
            batch = todo[b:b + BATCH]
            name = plan.heading or (BY_KEY[plan.qtype].label if plan.qtype in BY_KEY else plan.key)
            progress(f"{name}: writing questions {len(out) + 1}–{len(out) + len(batch)} "
                     f"of {len(plan.groups)}" + (" (filling gaps)" if attempt else ""))
            sub = replace(plan, count=len(batch))
            try:
                got, heads = _ask_sections(llm, material, [sub], opts, avoid, _targets_text(batch, points))
            except LLMError as e:
                log.warning("A batch of %s questions could not be written (%s); will retry it", plan.qtype, e)
                missing += batch
                continue
            heading = heading or heads.get(plan.key, "")
            items = got.get(plan.key, [])
            for i, g in enumerate(batch):
                if i < len(items):
                    items[i]["kp"] = g
                    out.append(items[i])
                else:
                    missing.append(g)
        if not missing:
            break
        todo = missing
    order = {tuple(g): i for i, g in enumerate(plan.groups)}
    out.sort(key=lambda it: order.get(tuple(it.get("kp", [])), 10**6))
    return out, heading


# ---------------------------------------------------------------- diagrams

DIAGRAM_SYSTEM = "You prepare 'label the diagram' questions for primary-school papers. Reply with JSON only."
DIAGRAM_PROMPT = """This picture is for a Std {std} "{subject}" question: "Label the diagram" (topic: {topic}).
Identify the {n} most important parts a student should label. For each part give its name ("label", in
{language}) and a point ("x", "y") that lies ON that part, as fractions of the picture's width and
height (0,0 = top-left; 1,1 = bottom-right). Spread the points out; do not choose two points close together.
If the picture already shows printed words or labels, give a tight box around each one in "text_boxes"
as [x0, y0, x1, y1] fractions, so they can be hidden from the student.
Return JSON: {{"parts": [{{"label": "...", "x": 0.5, "y": 0.5}}], "text_boxes": [[0.1, 0.1, 0.3, 0.15]]}}"""
CHOOSE_PROMPT = """Chapter(s): {topic}
Pictures available:
{listing}
Pick the {n} picture(s) that best suit a "label the parts" question for this chapter.
Return JSON: {{"chosen": [<picture numbers>]}}"""


def _clamp(v, lo=0.0, hi=1.0) -> float:
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return lo


def _diagram_items(llm: LLM, chapters: list[ChapterData], subject_images: list[Path], plan: SectionPlan,
                   opts: PaperOptions, progress: Progress, exclude: set[str] = frozenset()) -> tuple[list, list[str]]:
    warnings: list[str] = []
    candidates = [p for c in chapters for p in c.image_paths()] + list(subject_images)
    candidates = [p for p in candidates if str(p) not in exclude] or candidates
    if not candidates:
        return [], ["No pictures were found in the chapter PDF or in the subject's images folder, "
                    "so 'Label the diagram' was skipped."]
    progress("Checking which pictures can be labelled…")
    caps = caption_images(candidates, llm, progress)
    usable = [p for p in candidates if caps.get(str(p), {}).get("labelable")]
    if not usable:
        return [], ["None of the pictures look like diagrams with parts to label. Add one to the "
                    "subject's images folder."]
    topic = ", ".join(c.title for c in chapters)
    if len(usable) > plan.count:
        listing = "\n".join(f"{i + 1}. {caps[str(p)]['caption']}" for i, p in enumerate(usable))
        try:
            d = llm.chat_json(DIAGRAM_SYSTEM, CHOOSE_PROMPT.format(topic=topic, listing=listing, n=plan.count),
                              temperature=0)
            idx = [int(i) - 1 for i in d.get("chosen", []) if str(i).strip().isdigit()]
            chosen = [usable[i] for i in idx if 0 <= i < len(usable)][:plan.count]
        except (LLMError, AttributeError):
            chosen = []
        chosen = chosen or random.sample(usable, plan.count)
    else:
        chosen = usable
        if len(usable) < plan.count:
            warnings.append(f"Only {len(usable)} labelable picture(s) found; asked for {plan.count}.")

    items = []
    for i, p in enumerate(chosen):
        progress(f"Finding the parts to label in picture {i + 1} of {len(chosen)}…")
        try:
            d = llm.chat_json(DIAGRAM_SYSTEM, DIAGRAM_PROMPT.format(
                std=opts.std or "", subject=opts.subject, topic=topic, n=plan.lines, language=opts.language),
                images=[image_bytes(p)], temperature=0.2)
        except LLMError as e:
            warnings.append(f"Could not read picture {p.name}: {e}")
            continue
        parts = [{"label": str(x.get("label", "")).strip(), "x": _clamp(x.get("x")), "y": _clamp(x.get("y"))}
                 for x in d.get("parts", []) if isinstance(x, dict) and x.get("label")][:plan.lines]
        boxes = [[_clamp(v) for v in b[:4]] for b in d.get("text_boxes", [])
                 if isinstance(b, (list, tuple)) and len(b) >= 4]
        boxes = [b for b in boxes if b[2] > b[0] and b[3] > b[1] and (b[2] - b[0]) * (b[3] - b[1]) < 0.25]
        if parts:
            items.append({"image": str(p), "caption": caps.get(str(p), {}).get("caption", ""),
                          "parts": parts, "text_boxes": boxes})
    return items, warnings


# ---------------------------------------------------------------- public API

def _section_dict(p: SectionPlan, items: list, heading: str, subject: str = "") -> dict:
    t = qtype_of(subject, p.qtype)
    return {"key": p.key, "type": p.qtype, "heading": heading or (t.label if t else p.key),
            "instructions": t.instructions if t else "", "marks_each": p.marks, "count": p.count,
            "lines": p.lines, "items": items}


def generate_paper(llm: LLM, chapters: list[ChapterData], subject_images: list[Path],
                   plans: list[SectionPlan], opts: PaperOptions, progress: Progress) -> dict:
    material = _material(chapters)
    if not material.strip():
        raise LLMError("The selected chapter(s) have no readable text.")
    warnings: list[str] = []
    items: dict[str, list] = {}
    headings: dict[str, str] = {}
    points: list[str] = []
    if opts.cover_all and any(p.qtype in COVERAGE_TYPES and p.count > 0 for p in plans):
        points = key_points(llm, chapters, opts, progress)
        plans = plan_coverage(plans, len(points), opts.max_questions)
        progress(f"Found {len(points)} key points → {sum(len(p.groups) for p in plans)} questions")
        for p in plans:
            if p.groups:
                items[p.key], headings[p.key] = _cover_section(llm, material, p, opts, points, progress)
    text_plans = [p for p in plans if p.qtype != "label_diagram" and p.count > 0 and not p.groups]
    if text_plans:
        progress("Writing the questions… (this can take a minute)")
        got, heads = _ask_sections(llm, material, text_plans, opts)
        items.update(got)
        headings.update(heads)
        for p in text_plans:
            if len(items.get(p.key, [])) < p.count:
                name = p.heading or (BY_KEY[p.qtype].label if p.qtype in BY_KEY else p.key)
                warnings.append(f"{name}: got "
                                f"{len(items.get(p.key, []))} of {p.count} questions.")
    for p in plans:
        if p.qtype == "label_diagram" and p.count > 0:
            items[p.key], w = _diagram_items(llm, chapters, subject_images, p, opts, progress)
            warnings += w

    sections = []
    for p in plans:
        if p.count > 0 and items.get(p.key):
            heading = p.heading or (headings.get(p.key, "") if opts.language != "English" else "")
            sections.append(_section_dict(p, items[p.key], heading, opts.subject))
    return {
        "title": opts.title, "subject": opts.subject, "std": opts.std, "language": opts.language,
        "chapters": [c.title for c in chapters], "chapter_ids": [c.id for c in chapters],
        "created": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "options": asdict(opts), "plans": [asdict(p) for p in plans],
        "sections": sections, "warnings": warnings, "seed": random.randint(1, 10**6),
        "coverage": _coverage(points, sections),
    }


def _coverage(points: list[str], sections: list[dict]) -> dict:
    covered = sorted({n for s in sections for it in s["items"] for n in it.get("kp", [])})
    return {"points": points, "covered": covered}


def regenerate_section(llm: LLM, paper: dict, key: str, chapters: list[ChapterData],
                       subject_images: list[Path], progress: Progress) -> dict:
    opts = PaperOptions(**paper["options"])
    plan = next(SectionPlan(**p) for p in paper["plans"] if p["key"] == key)
    sec = next((s for s in paper["sections"] if s["key"] == key), None)
    if plan.qtype == "label_diagram":
        used = {it["image"] for it in sec["items"]} if sec else set()
        new_items, warnings = _diagram_items(llm, chapters, subject_images, plan, opts, progress, exclude=used)
    elif plan.groups and paper.get("coverage", {}).get("points"):
        others = [json.dumps(it, ensure_ascii=False)[:160] for s in paper["sections"] if s["key"] != key
                  for it in s["items"]]
        new_items, _ = _cover_section(llm, _material(chapters), plan, opts, paper["coverage"]["points"],
                                      progress, others)
        warnings = []
    else:
        avoid = [json.dumps(it, ensure_ascii=False)[:160] for s in paper["sections"] for it in s["items"]]
        progress("Rewriting the section…")
        got, _ = _ask_sections(llm, _material(chapters), [plan], opts, avoid)
        new_items, warnings = got.get(key, []), []
    if new_items:
        if sec:
            sec["items"] = new_items
        else:
            paper["sections"].append(_section_dict(plan, new_items, plan.heading, opts.subject))
    paper["warnings"] = warnings
    paper["seed"] = random.randint(1, 10**6)
    if paper.get("coverage", {}).get("points"):
        paper["coverage"] = _coverage(paper["coverage"]["points"], paper["sections"])
    return paper


# ---------------------------------------------------------------- question bank

TYPE_LIMITS = {"label_diagram": 3, "differentiate": 8, "long_answer": 10}  # per chapter in the bank


def bank_target(qtype: str, n_points: int, target: int, per_point: int = 0) -> int:
    """How many questions of a type the bank should hold for one chapter."""
    cap = min(target, TYPE_LIMITS.get(qtype, target))
    if per_point and qtype in COVERAGE_TYPES and n_points:
        cap = min(cap, max(5, per_point * n_points))
    return cap


def build_bank(llm: LLM, chapter: ChapterData, subject: str, subject_images: list[Path], types: list[SectionPlan],
               target: int, opts: PaperOptions, progress: Progress, per_point: int = 0) -> dict[str, int]:
    """Fill the bank for one chapter until each type has `target` questions (diagrams: up to 3 pictures,
    differentiate: up to 8), or with per_point, about per_point questions per key point.
    Questions are spread over the chapter's key points, least-covered first."""
    from . import bank
    added: dict[str, int] = {}
    material = _material([chapter])
    if not material.strip():
        raise LLMError("The chapter has no readable text.")
    term = bank.term_of(chapter.source)
    points = key_points(llm, [chapter], opts, progress)
    for t in types:
        name = t.heading or (BY_KEY[t.qtype].label if t.qtype in BY_KEY else t.key)
        cap = bank_target(t.qtype, len(points), target, per_point)
        have = bank.list_questions([chapter.id], opts.language, {chapter.id: chapter.fingerprint}, term)
        mine = [r for r in have if r["qtype"] == t.qtype and r["heading"] == (t.heading if t.qtype == "custom" else "")]
        need = cap - len(mine)
        if need <= 0:
            continue
        progress(f"{chapter.title} · {name}: writing {need} questions for the bank…")
        items: list[dict] = []
        heading = ""
        if t.qtype in COVERAGE_TYPES:
            hits = {n: 0 for n in range(1, len(points) + 1)}
            for r in mine:
                for n in json.loads(r["points"]):
                    hits[n] = hits.get(n, 0) + 1
            order = sorted(hits, key=lambda n: (hits[n], n))       # least-covered points first
            groups = [[order[i % len(order)]] for i in range(need)]
            avoid = [json.loads(r["item"]).get("q", "")[:120] for r in mine][-60:]
            plan = replace(t, count=need, groups=groups)
            items, heading = _cover_section(llm, material, plan, opts, points, progress, avoid)
        elif t.qtype == "label_diagram":
            used = {json.loads(r["item"]).get("image") for r in mine}
            items, _ = _diagram_items(llm, [chapter], subject_images, replace(t, count=need), opts, progress,
                                      exclude=used)
            items = [it for it in items if it["image"] not in used]
        else:
            got, heads = _ask_sections(llm, material, [replace(t, count=need)], opts,
                                       [json.loads(r["item"]).get("a", "") for r in mine])
            items, heading = got.get(t.key, []), heads.get(t.key, "")
        bank.save_heading(opts.language, t.qtype if t.qtype != "custom" else f"custom:{t.heading}", heading)
        added[name] = bank.add(chapter.id, chapter.title, subject, opts.language, t.qtype, t.heading, items,
                               chapter.fingerprint, term)
    return added


def paper_from_bank(chapters: list[ChapterData], plans: list[SectionPlan], opts: PaperOptions,
                    llm: LLM | None = None, progress: Progress = lambda _: None) -> dict:
    """Make a paper from banked questions only (no LLM call, except listing key points once if
    'cover the whole chapter' is on and they are not cached yet)."""
    from . import bank
    rng = random.Random()
    ids = [c.id for c in chapters]
    fps = {c.id: c.fingerprint for c in chapters}
    terms = {bank.term_of(c.source) for c in chapters}
    term = terms.pop() if len(terms) == 1 else None      # only questions banked for this term
    items: dict[str, list] = {p.key: [] for p in plans}
    warnings: list[str] = []
    all_points: list[str] = []
    cov_plans = [p for p in plans if p.qtype in COVERAGE_TYPES and p.count > 0] if opts.cover_all else []
    if cov_plans:
        per_chapter = max(1, opts.max_questions // len(chapters))
        for c in chapters:
            pts = key_points(llm, [c], opts, progress) if llm else []
            if not pts:
                continue
            offset = len(all_points)
            all_points += pts
            got = bank.pick_covering(c.id, opts.language, [(p.qtype, p.heading) for p in cov_plans], len(pts),
                                     per_chapter, rng, fps, term)
            for p in cov_plans:
                for it in got[(p.qtype, p.heading)]:
                    it["kp"] = [offset + n for n in it.get("kp", [])]
                    items[p.key].append(it)
    for p in plans:
        if p in cov_plans or p.count <= 0:
            continue
        items[p.key] = bank.pick(ids, opts.language, p.qtype, p.heading, p.count, rng=rng, fps=fps, term=term)
        if not cov_plans:
            for it in items[p.key]:
                it.pop("kp", None)
        if len(items[p.key]) < p.count:
            name = p.heading or (BY_KEY[p.qtype].label if p.qtype in BY_KEY else p.key)
            hint = ("Add a labelled diagram to the subject's images folder, or check the chapter has pictures."
                    if p.qtype == "label_diagram" else
                    "Custom sections are not banked: choose 'New AI questions' to write them." if p.qtype == "custom"
                    else "The background writer adds more as it goes.")
            warnings.append(f"{name}: the bank has only {len(items[p.key])} of the {p.count} questions "
                            f"asked for. {hint}")
    final_plans = [replace(p, count=len(items[p.key])) if p in cov_plans else p for p in plans]
    sections = []
    for p in final_plans:
        if items.get(p.key):
            hkey = p.qtype if p.qtype != "custom" else f"custom:{p.heading}"
            heading = p.heading or bank.get_heading(opts.language, hkey)
            sections.append(_section_dict(p, items[p.key], heading, opts.subject))
    bank.mark_used([it["bank_id"] for s in sections for it in s["items"] if "bank_id" in it])
    return {
        "title": opts.title, "subject": opts.subject, "std": opts.std, "language": opts.language,
        "chapters": [c.title for c in chapters], "chapter_ids": ids, "chapter_fps": fps, "term": term,
        "created": datetime.now().strftime("%Y-%m-%d %H:%M"), "source": "bank",
        "options": asdict(opts), "plans": [asdict(p) for p in final_plans],
        "sections": sections, "warnings": warnings, "seed": rng.randint(1, 10**6),
        "coverage": _coverage(all_points, sections) if cov_plans else {},
    }


def repick_section(paper: dict, key: str) -> dict:
    """Swap a section for different banked questions."""
    from . import bank
    plan = next(SectionPlan(**p) for p in paper["plans"] if p["key"] == key)
    sec = next((s for s in paper["sections"] if s["key"] == key), None)
    current = {it.get("bank_id") for it in (sec["items"] if sec else [])}
    new = bank.pick(paper["chapter_ids"], paper["language"], plan.qtype, plan.heading,
                    max(plan.count, len(current)), exclude={i for i in current if i},
                    fps=paper.get("chapter_fps"), term=paper.get("term"))
    if new and sec:
        if not paper.get("coverage"):
            for it in new:
                it.pop("kp", None)
        sec["items"] = new
        bank.mark_used([it["bank_id"] for it in new])
    paper["warnings"] = [] if new else ["No other questions of this type in the bank."]
    paper["seed"] = random.randint(1, 10**6)
    if paper.get("coverage", {}).get("points"):
        paper["coverage"] = _coverage(paper["coverage"]["points"], paper["sections"])
    return paper
