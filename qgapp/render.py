"""Paper dict -> printable A4 HTML (question paper or answer key)."""
from __future__ import annotations

import random
import re
from functools import lru_cache
from html import escape as e
from pathlib import Path

from PIL import Image

from .llm import data_url, image_bytes
from .qtypes import TF_WORDS, kind_of

BLANK_RE = re.compile(r"_{3,}|\.{5,}|…{2,}")
ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII"]

CSS = """
@page { size: A4; margin: 14mm 14mm 16mm 14mm;
        @bottom-center { content: "Page " counter(page) " of " counter(pages); font-size: 9pt; color: #555; font-family: "Segoe UI", "Noto Sans", Arial; } }
* { box-sizing: border-box; }
body { font-family: "Segoe UI", "Nirmala UI", Mangal, "Noto Sans", "Noto Sans Devanagari", Arial, sans-serif; font-size: 12.5pt; color: #000;
       line-height: 1.45; margin: 0; }
.sheet { max-width: 182mm; margin: 0 auto; }
.head { border: 1.5px solid #000; padding: 3mm 4mm; margin-bottom: 5mm; }
.school { text-align: center; font-weight: 700; font-size: 14pt; }
.title { text-align: center; font-weight: 700; font-size: 15pt; margin: 1mm 0 2mm; }
.key-badge { text-align: center; font-weight: 700; color: #b00020; letter-spacing: .5px; }
.meta { display: grid; grid-template-columns: 1fr 1fr; gap: 1.5mm 6mm; font-size: 11.5pt; }
.meta .full { grid-column: 1 / -1; }
.fill { display: inline-block; border-bottom: 1px solid #000; min-width: 40mm; }
.section { margin-top: 5mm; }
.sec-head { display: flex; justify-content: space-between; font-weight: 700; border-bottom: 1px solid #000;
            padding-bottom: 1mm; margin-bottom: 2mm; break-after: avoid; }
.instr { font-style: italic; font-size: 11pt; margin-bottom: 2mm; }
.q { display: flex; gap: 2mm; margin: 0 0 3.5mm; break-inside: avoid; }
.q .n { min-width: 7mm; font-weight: 600; }
.q .body { flex: 1; }
.opts { display: grid; grid-template-columns: 1fr 1fr; gap: 1mm 6mm; margin-top: 1mm; }
.opt .box { display: inline-block; width: 4mm; height: 4mm; border: 1px solid #000; margin-right: 2mm;
            vertical-align: -0.5mm; }
.opt.correct { font-weight: 700; color: #b00020; }
.blank { display: inline-block; min-width: 32mm; border-bottom: 1px solid #000; text-align: center;
         padding: 0 1mm; }
.ans { color: #b00020; font-weight: 600; }
.tfbox { display: inline-block; min-width: 22mm; height: 7mm; border: 1px solid #000; margin-left: 3mm;
         text-align: center; vertical-align: middle; line-height: 7mm; }
.row { display: flex; justify-content: space-between; align-items: center; gap: 3mm; }
.line { border-bottom: 1px dotted #444; height: 9mm; }
.keyline { color: #b00020; margin-top: 1mm; }
.working { color: #b00020; white-space: pre-wrap; font-family: Consolas, "Courier New", monospace;
           font-size: 11pt; margin-top: 1mm; padding-left: 3mm; border-left: 2px solid #e0b0b8; }
table { border-collapse: collapse; width: 100%; margin-top: 1mm; }
td, th { border: 1px solid #000; padding: 1.5mm 2mm; vertical-align: top; }
th { background: #f0f0f0; }
.diff td { height: 11mm; }
.match td.mid { width: 22mm; }
.diagram { break-inside: avoid; margin: 1mm 0 4mm; }
.diagram svg { width: 100%; max-width: 170mm; display: block; margin: 0 auto; }
.extract { border-left: 3px solid #000; padding: 1mm 0 1mm 4mm; margin: 1mm 0 2mm; white-space: pre-wrap;
           font-style: italic; }
.subq { margin: 0 0 2.5mm 2mm; break-inside: avoid; }
.wordbank { border: 1px dashed #000; padding: 1.5mm 3mm; margin: 2mm 0; font-size: 11.5pt; }
.labels { display: grid; grid-template-columns: 1fr 1fr; gap: 3mm 8mm; margin-top: 2mm; }
.labels div { display: flex; gap: 2mm; align-items: flex-end; }
.labels .blank { flex: 1; text-align: left; }
.end { text-align: center; margin-top: 6mm; letter-spacing: 3px; }
@media screen { body { background: #e9e9e9; padding: 8mm 0; }
                .sheet { background: #fff; padding: 12mm; box-shadow: 0 1px 6px rgba(0,0,0,.25); } }
"""


def _marks(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else f"{x:g}"


def total_marks(paper: dict) -> float:
    return sum(s["marks_each"] * len(s["items"]) for s in paper["sections"])


def _lines(n: int) -> str:
    return "".join('<div class="line"></div>' for _ in range(max(0, n)))


def _fill_text(q: str, answers: list[str], key: bool) -> str:
    pieces = BLANK_RE.split(q)
    if len(pieces) == 1:
        pieces.append("")
    out = [e(pieces[0])]
    for i, rest in enumerate(pieces[1:]):
        word = answers[i] if key and i < len(answers) else ""
        out.append(f'<span class="blank{" ans" if key else ""}">{e(word) or "&nbsp;"}</span>{e(rest)}')
    return "".join(out)


def _q(n: int, body: str) -> str:
    return f'<div class="q"><div class="n">{n}.</div><div class="body">{body}</div></div>'


def _mcq(items, key, lang):
    out = []
    for i, it in enumerate(items, 1):
        opts = "".join(
            f'<div class="opt{" correct" if key and j == it["answer"] else ""}"><span class="box">'
            f'{"✔" if key and j == it["answer"] else ""}</span>({"abcd"[j]}) {e(o)}</div>'
            for j, o in enumerate(it["options"]))
        out.append(_q(i, f'{e(it["q"])}<div class="opts">{opts}</div>'))
    return "".join(out)


def _fill(items, key, lang):
    return "".join(_q(i, _fill_text(it["q"], it.get("answers", []), key)) for i, it in enumerate(items, 1))


def _tf(items, key, lang):
    t, f = TF_WORDS.get(lang, ("True", "False"))
    return "".join(
        _q(i, f'<div class="row"><span>{e(it["q"])}</span><span class="tfbox ans">'
              f'{(t if it["answer"] else f) if key else ""}</span></div>')
        for i, it in enumerate(items, 1))


def _written(items, key, lang, lines):
    out = []
    for i, it in enumerate(items, 1):
        if key and it.get("working"):
            tail = (f'<div class="working">{e(it["working"])}</div>'
                    f'<div class="keyline"><b>Answer:</b> {e(it.get("answer", ""))}</div>')
        elif key:
            tail = f'<div class="keyline">{e(it.get("answer", ""))}</div>'
        else:
            tail = _lines(lines)
        out.append(_q(i, e(it["q"]) + tail))
    return "".join(out)


def _extracts(items, key, lines):
    out = []
    for i, it in enumerate(items, 1):
        qs = []
        for j, x in enumerate(it["questions"]):
            tail = f'<div class="keyline">{e(x.get("answer", ""))}</div>' if key else _lines(lines)
            qs.append(f'<div class="subq"><b>({"abcdefgh"[j]})</b> {e(x["q"])}{tail}</div>')
        body = f'<div class="extract">{e(it["extract"])}</div>{"".join(qs)}'
        out.append(_q(i, body) if len(items) > 1 else body)
    return "".join(out)


def _match(items, key, lang, seed):
    rights = [it["right"] for it in items]
    order = list(range(len(items)))
    random.Random(seed).shuffle(order)
    letter = {orig: "abcdefghijklmnop"[pos] for pos, orig in enumerate(order)}
    rows = []
    for i, it in enumerate(items):
        ans = f'<span class="ans">({letter[i]})</span>' if key else ""
        rows.append(f'<tr><td>{i + 1}. {e(it["left"])}</td><td class="mid">{ans}</td>'
                    f'<td>({"abcdefghijklmnop"[i]}) {e(rights[order[i]])}</td></tr>')
    return (f'<table class="match"><tr><th>Column A</th><th>Answer</th><th>Column B</th></tr>'
            f'{"".join(rows)}</table>')


def _differentiate(items, key, lang, lines):
    out = []
    for i, it in enumerate(items, 1):
        n = max(lines, len(it["points"])) if key else max(lines, 1)
        rows = []
        for r in range(n):
            a, b = (it["points"][r] if key and r < len(it["points"]) else ("", ""))
            rows.append(f'<tr><td class="ans">{e(a)}</td><td class="ans">{e(b)}</td></tr>')
        out.append(_q(i, f'{e(it["a"])} / {e(it["b"])}'
                         f'<table class="diff"><tr><th style="width:50%">{e(it["a"])}</th><th>{e(it["b"])}</th></tr>'
                         f'{"".join(rows)}</table>'))
    return "".join(out)


@lru_cache(maxsize=64)
def _img(path: str) -> tuple[str, int, int]:
    b = image_bytes(path, 1400)
    with Image.open(path) as im:
        w, h = im.size
    return data_url(b), w, h


def _diagram_svg(it: dict, key: bool) -> str:
    try:
        url, w, h = _img(it["image"])
    except OSError:
        return '<p><i>(picture missing)</i></p>'
    pad, area = 70, 600
    iw, ih = area, area * h / w
    if ih > 470:
        ih, iw = 470, 470 * w / h
    ox, oy = pad + (area - iw) / 2, 12
    W, H = area + 2 * pad, ih + 2 * oy
    parts = [(n, p) for n, p in enumerate(it["parts"], 1)]
    svg = [f'<svg viewBox="0 0 {W:.0f} {H:.0f}" xmlns="http://www.w3.org/2000/svg">',
           f'<image href="{url}" x="{ox:.1f}" y="{oy:.1f}" width="{iw:.1f}" height="{ih:.1f}"/>']
    for b in it.get("text_boxes", []):
        x0, y0, x1, y1 = b
        svg.append(f'<rect x="{ox + x0 * iw - 2:.1f}" y="{oy + y0 * ih - 2:.1f}" width="{(x1 - x0) * iw + 4:.1f}" '
                   f'height="{(y1 - y0) * ih + 4:.1f}" fill="#fff"/>')
    for side in ("L", "R"):
        group = sorted([(n, p) for n, p in parts if (p["x"] < 0.5) == (side == "L")], key=lambda t: t[1]["y"])
        last = -1e9
        for n, p in group:
            px, py = ox + p["x"] * iw, oy + p["y"] * ih
            ey = min(max(py, last + 34, 16), H - 16)
            last = ey
            cx = 22 if side == "L" else W - 22
            lx = cx + 14 if side == "L" else cx - 14
            svg.append(f'<line x1="{px:.1f}" y1="{py:.1f}" x2="{lx:.1f}" y2="{ey:.1f}" stroke="#000" stroke-width="1.6"/>'
                       f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3.2" fill="#000"/>'
                       f'<circle cx="{cx}" cy="{ey:.1f}" r="13" fill="#fff" stroke="#000" stroke-width="1.6"/>'
                       f'<text x="{cx}" y="{ey + 5:.1f}" text-anchor="middle" font-size="15" font-weight="700" '
                       f'font-family="Segoe UI, Noto Sans, Arial">{n}</text>')
    svg.append("</svg>")
    return "".join(svg)


def _diagrams(items, key, lang, word_bank, seed):
    out = []
    for i, it in enumerate(items, 1):
        labels = [p["label"] for p in it["parts"]]
        bank = ""
        if word_bank and not key:
            shuffled = labels[:]
            random.Random(seed + i).shuffle(shuffled)
            bank = f'<div class="wordbank"><b>Word bank:</b> {" &nbsp;·&nbsp; ".join(e(x) for x in shuffled)}</div>'
        blanks = "".join(f'<div><b>{n}.</b><span class="blank{" ans" if key else ""}">{e(l) if key else "&nbsp;"}'
                         f'</span></div>' for n, l in enumerate(labels, 1))
        body = (f'<div class="diagram">{_diagram_svg(it, key)}</div>{bank}<div class="labels">{blanks}</div>')
        out.append(_q(i, body) if len(items) > 1 else body)
    return "".join(out)


def render_html(paper: dict, answer_key: bool = False, school: str = "") -> str:
    lang = paper.get("language", "English")
    opts = paper.get("options", {})
    seed = int(paper.get("seed", 1))
    total = total_marks(paper)
    chapters = ", ".join(paper.get("chapters", []))
    head = [f'<div class="head">']
    if school:
        head.append(f'<div class="school">{e(school)}</div>')
    head.append(f'<div class="title">{e(paper.get("title", "Question Paper"))}</div>')
    if answer_key:
        head.append('<div class="key-badge">ANSWER KEY</div>')
    head.append('<div class="meta">')
    std = f'Std: {e(paper["std"])} &nbsp;&nbsp; ' if paper.get("std") else ""
    head.append(f'<div>{std}Subject: {e(paper.get("subject", ""))}</div>'
                f'<div style="text-align:right">Max. marks: {_marks(total)}</div>'
                f'<div class="full">Chapter: {e(chapters)}</div>')
    if not answer_key:
        head.append('<div>Name: <span class="fill" style="min-width:60mm"></span></div>'
                    '<div style="text-align:right">Roll no.: <span class="fill" style="min-width:20mm"></span></div>'
                    '<div>Date: <span class="fill"></span></div>'
                    '<div style="text-align:right">Marks obtained: <span class="fill" style="min-width:20mm"></span>'
                    f' / {_marks(total)}</div>')
    head.append("</div></div>")

    body = []
    for n, s in enumerate(paper["sections"]):
        items, lines = s["items"], int(s.get("lines", 2))
        t = s.get("kind") or kind_of(s["type"])
        if t == "mcq":
            inner = _mcq(items, answer_key, lang)
        elif t == "fill":
            inner = _fill(items, answer_key, lang)
        elif t == "tf":
            inner = _tf(items, answer_key, lang)
        elif t == "match":
            inner = _match(items, answer_key, lang, seed)
        elif t == "differentiate":
            inner = _differentiate(items, answer_key, lang, lines)
        elif t == "diagram":
            inner = _diagrams(items, answer_key, lang, opts.get("word_bank", True), seed)
        elif t == "extract":
            inner = _extracts(items, answer_key, max(1, lines))
        elif t == "oneline" and lines <= 1 and all(len(it.get("q", "")) < 70 for it in items):
            inner = "".join(_q(i, f'<div class="row"><span>{e(it["q"])}</span><span class="blank ans">'
                                  f'{e(it["answer"]) if answer_key else "&nbsp;"}</span></div>')
                            for i, it in enumerate(items, 1))
        else:
            inner = _written(items, answer_key, lang, max(lines, 1) if t == "oneline" else lines)
        sec_marks = s["marks_each"] * len(items)
        marks_txt = f'[{len(items)} × {_marks(s["marks_each"])} = {_marks(sec_marks)}]' if len(items) > 1 \
            else f'[{_marks(sec_marks)}]'
        roman = ROMAN[n] if n < len(ROMAN) else str(n + 1)
        instr = f'<div class="instr">{e(s["instructions"])}</div>' if s.get("instructions") and lang == "English" else ""
        body.append(f'<div class="section"><div class="sec-head"><span>{roman}. {e(s["heading"])}</span>'
                    f'<span>{marks_txt}</span></div>{instr}{inner}</div>')

    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>{e(paper.get("title", ""))}</title>'
            f'<style>{CSS}</style></head><body><div class="sheet">{"".join(head)}{"".join(body)}'
            f'<div class="end">*****</div></div></body></html>')
