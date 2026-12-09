"""Question Paper Generator — Streamlit UI.

Run:  .venv\\Scripts\\streamlit run app.py

A background writer (qgapp/worker.py, started automatically) reads every chapter PDF and fills the
question bank; the UI shows its progress and makes papers from the bank.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from datetime import datetime
from pathlib import Path

import streamlit as st

from qgapp import bank, logs, worker
from qgapp.generator import (COVERAGE_TYPES, PaperOptions, SectionPlan, cached_key_points, generate_paper,
                             paper_from_bank, regenerate_section, repick_section)
from qgapp.ingest import ChapterData, fingerprint, ingest, load_cached
from qgapp.library import IGNORE_WORDS, Chapter, Subject, active_group, list_groups, list_subjects
from qgapp.llm import LLM, LLMError
from qgapp.pdf import find_browser, html_to_pdf
from qgapp.qtypes import CUSTOM_LABEL, default_language, is_math, qtype as qtype_of, subject_of, types_for
from qgapp.render import render_html, total_marks
from qgapp.settings import OUTPUT_DIR, Settings, load_settings

logs.setup("app")
log = logging.getLogger("qg.app")
st.set_page_config(page_title="Question Paper Generator", page_icon="📝", layout="wide")

if "settings" not in st.session_state:
    st.session_state.settings = load_settings()
settings: Settings = st.session_state.settings
qp = st.query_params


# ---------------------------------------------------------------- cached helpers

@st.cache_resource(show_spinner=False)
def get_llm(base_url: str, api_key: str, model: str, vision_model: str) -> LLM:
    return LLM(base_url, api_key, model, vision_model)


@st.cache_data(ttl=600, show_spinner="Checking the LLM hub…")
def hub_status(base_url: str, api_key: str, model: str) -> tuple[str, str]:
    # the hub may fall back through several providers, so give it time
    return LLM(base_url, api_key, model, timeout=45).check()


@st.cache_data(ttl=300, show_spinner=False)
def scan_groups(root: str) -> list[str]:
    return list_groups(Path(root))


@st.cache_data(ttl=300, show_spinner=False)
def scan_subjects(root: str, group: str) -> list[Subject]:
    return list_subjects(Path(root), group)


def without_ignored(subjects: list[Subject]) -> list[Subject]:
    """Leave out chapters whose heading (read from the PDF) says composition or comprehension.
    PDFs with those words in the file name were already left out by the folder scan."""
    out = []
    for s in subjects:
        keep, skipped = [], list(s.ignored)
        for c in s.chapters:
            d = load_cached(c)
            if d and d.ignored_because:
                skipped.append(c.display_name)
            else:
                keep.append(c)
        out.append(Subject(s.name, s.path, keep, skipped))
    return out


@st.cache_data(show_spinner=False, max_entries=20)
def make_pdf(html: str) -> bytes:
    tmp = OUTPUT_DIR / "_tmp" / (hashlib.md5(html.encode("utf-8")).hexdigest() + ".pdf")
    html_to_pdf(html, tmp)
    data = tmp.read_bytes()
    tmp.unlink(missing_ok=True)
    return data


@st.cache_resource(show_spinner=False)
def _worker_guard() -> dict:
    return {"checked": 0.0}


def ensure_worker() -> None:
    """Keep the background writer running while the app is up (checked at most every 30 s)."""
    g = _worker_guard()
    if time.time() - g["checked"] > 30:
        g["checked"] = time.time()
        try:
            worker.start()
        except OSError as e:
            log.warning("Could not start the background writer: %s", e)


def llm() -> LLM:
    return get_llm(settings.base_url, settings.api_key, settings.model, settings.vision_model)


def go(**params: str) -> None:
    qp.clear()
    for k, v in params.items():
        if v:
            qp[k] = v
    st.rerun()


def slug(s: str) -> str:
    return re.sub(r"[^\w\-]+", "_", s, flags=re.UNICODE).strip("_")[:60] or "paper"


ensure_worker()


# ---------------------------------------------------------------- sidebar

@st.fragment(run_every=10)
def writer_box() -> None:
    """Live status of the background writer."""
    w = worker.get_state()
    with st.container(border=True):
        st.markdown("**🤖 Background question writer**")
        state, msg = w["state"], w["message"]
        if state == "stopped":
            st.error("Not running.", icon="🔴")
            if st.button("▶️ Start it", width="stretch"):
                _worker_guard()["checked"] = 0.0
                worker.start()
                st.rerun(scope="app")
        elif state == "paused":
            st.info("Paused.", icon="⏸️")
        elif state == "waiting":
            st.warning(msg, icon="🟡")
        elif state == "error":
            st.error(msg, icon="⚠️")
        elif state == "idle":
            st.success(msg, icon="✅")
        else:
            st.caption(msg or "Starting…")
        if w["total"]:
            term = active_group(scan_groups(settings.root), settings.term)
            st.progress(w["done"] / w["total"], text=f"{w['done']} of {w['total']} chapters complete"
                                                     + (f" in {term}" if term else ""))
        on = st.toggle("Write questions in the background", settings.auto_build,
                       help="Reads every chapter PDF under the root folder and keeps filling the question "
                            "bank with every question type. Turn off to pause it.")
        if on != settings.auto_build:
            log.info("Background writer %s from the sidebar", "turned on" if on else "paused")
            settings.auto_build = on
            settings.save()
            st.rerun()


with st.sidebar:
    st.markdown("## 📝 Question papers")
    state, msg = hub_status(settings.base_url, settings.api_key, settings.model)
    if state == "ok":
        st.success(f"LLM hub: {msg}", icon="🟢")
    elif state == "busy":
        st.warning(msg, icon="🟡")
    else:
        st.error(msg, icon="🔴")
    if st.button("🔌 Test connection again", width="stretch", type="tertiary"):
        hub_status.clear()
        st.rerun()
    writer_box()

    root = Path(settings.root)
    groups = scan_groups(settings.root)
    group = ""
    if not groups:
        st.warning(f"No subject folders found in\n\n`{settings.root}`\n\nChange the root folder in Settings.")
    elif groups != [""]:
        default = active_group(groups, settings.term)
        group = st.selectbox("Term / folder (default)", groups, index=groups.index(default),
                             help="The default folder. The background writer only works on this term's "
                                  "chapters; changing it here switches the writer to the new term.")
        if group != settings.term:
            if settings.term:
                log.info("Default term folder changed from %s to %s", settings.term, group)
            settings.term = group
            settings.save()
        if group != qp.get("term"):
            go(term=group, page=qp.get("page", ""))

    subjects = without_ignored(scan_subjects(settings.root, group)) if groups else []
    st.markdown("#### Subjects")
    if st.button("🏠 All subjects", width="stretch"):
        go(term=group)
    for s in subjects:
        active = qp.get("subject") == s.name
        if st.button(f"{s.name} · {len(s.chapters)}", key=f"nav_{s.name}", width="stretch",
                     type="primary" if active else "secondary"):
            go(term=group, subject=s.name)

    if st.button("📜 Logs", width="stretch", type="primary" if qp.get("page") == "logs" else "secondary",
                 help="What the background writer and the app have been doing"):
        go(page="logs")
    if st.button("🔄 Re-scan folders", width="stretch"):
        scan_groups.clear()
        scan_subjects.clear()
        st.rerun()

    with st.expander("⚙️ Settings"):
        with st.form("settings_form"):
            new_root = st.text_input("Root folder", settings.root,
                                     help="Contains subject folders (or term folders that contain subject folders). "
                                          "In Docker, the library is mounted at /library, e.g. /library/Std-4.")
            school = st.text_input("School name (printed on the paper)", settings.school_name)
            base_url = st.text_input("LLM hub URL", settings.base_url)
            api_key = st.text_input("Hub API key (only if the hub asks for one)", settings.api_key,
                                    type="password")
            model = st.text_input("Text model", settings.model, help="'auto' lets the hub choose.")
            vision = st.text_input("Vision model", settings.vision_model)
            per_point = st.number_input("Background writer: questions per key point, per type", 1, 10,
                                        int(settings.bank_per_point),
                                        help="It first writes 1 per key point for every chapter, then 2, and so "
                                             "on up to this number.")
            max_type = st.number_input("…but at most this many per type, per chapter", 10, 200,
                                       int(settings.bank_max_per_type), step=10)
            if st.form_submit_button("Save", type="primary"):
                settings.root, settings.school_name = new_root.strip().strip('"'), school.strip()
                settings.base_url, settings.api_key = base_url.strip(), api_key.strip()
                settings.model, settings.vision_model = model.strip() or "auto", vision.strip() or "auto"
                settings.bank_per_point, settings.bank_max_per_type = int(per_point), int(max_type)
                settings.save()
                log.info("Settings saved: root folder %s, hub %s, model %s / %s, %d per key point, max %d per "
                         "type%s", settings.root, settings.base_url, settings.model, settings.vision_model,
                         settings.bank_per_point, settings.bank_max_per_type,
                         ", API key set" if settings.api_key else ", no API key")
                for f in (scan_groups, scan_subjects, hub_status):
                    f.clear()
                get_llm.clear()
                go()


# ---------------------------------------------------------------- chapter status

def term_key() -> str:
    """The term the questions are banked under: the default term folder (or the root's name when the
    library has no term folders), the same as bank.term_of(<chapter pdf>)."""
    return group or root.name


def chapter_rows(subject: Subject, chapters: list[Chapter], language: str) -> list[dict]:
    """One row per chapter: what the background writer has done for it."""
    fps = {c.id: fingerprint(c.path) for c in chapters}
    summ = bank.summary(fps, language, term=term_key())
    states = worker.chapter_states(list(fps))
    w = worker.get_state()
    goal = max(1, int(settings.bank_per_point))
    by_writer = language == default_language(subject.name)
    every = len(types_for(subject.name))
    types = worker.types_by_chapter(subject.name, chapters)
    by_hand = bank.type_overrides([c.id for c in chapters])
    rows = []
    for c in chapters:
        d, s, row = load_cached(c), summ[c.id], states.get(c.id)
        err = row["error"] if row and row["fp"] == fps[c.id] and row["error"] else ""
        if w["state"] == "working" and w["chapter_id"] == c.id:
            status = "⏳ Reading now" if d is None else "⏳ Writing questions now"
        elif d is None:
            status = f"❌ Could not read yet: {err}" if err else "🕓 Waiting to be read"
        elif not s["n"]:
            if err:
                status = f"❌ No questions yet: {err}"
            elif s["stale"]:
                status = "🔄 PDF changed: rewriting soon"
            else:
                status = "🕓 Read · questions coming" if by_writer else f"— none in {language}"
        elif worker.level(row, fps[c.id]) >= goal or not by_writer:
            status = "✅ Complete" if by_writer else "✅ Has questions"
        else:
            status = "🟢 Ready · more coming" + (" (retrying later)" if err else "")
        pts = cached_key_points([d], language, is_math(subject.name)) if d else None
        tested = len({n for n in s["kp"] if pts and 1 <= n <= len(pts)})
        if d is None or (not d.types_sig and c.id not in by_hand):
            kinds = "not chosen yet"
        else:
            kinds = ("✋ " if c.id in by_hand else "") + (f"{len(types[c.id])} of {every}"
                                                         if len(types[c.id]) < every else f"all {every}")
        rows.append({"Chapter": c.display_name, "Title inside the PDF": d.title if d else "",
                     "Status": status, "Question types": kinds, "Questions": s["n"],
                     "Key points tested": f"{tested}/{len(pts)}" if pts and s["n"] else ""})
    return rows


# ---------------------------------------------------------------- home: subject cards

def home() -> None:
    st.title("Question Paper Generator")
    st.caption(f"Library: `{root / group if group else root}`")
    if not subjects:
        st.info("Put each subject's chapter PDFs in its own folder under the root folder, "
                "with an optional `images` folder for extra diagrams.")
        return
    cols = st.columns(3)
    for i, s in enumerate(subjects):
        lang = default_language(s.name)
        summ = bank.summary({c.id: fingerprint(c.path) for c in s.chapters}, lang, term=term_key())
        ready = sum(1 for c in s.chapters if summ[c.id]["n"])
        n_q = sum(v["n"] for v in summ.values())
        with cols[i % 3].container(border=True):
            st.markdown(f"### {s.name}")
            st.progress(ready / max(1, len(s.chapters)),
                        text=f"{ready} of {len(s.chapters)} chapters have questions · {n_q} questions")
            for c in s.chapters[:4]:
                mark = "🟢" if summ[c.id]["n"] else "🕓"
                if st.button(f"{mark} {c.display_name}", key=f"home_{s.name}_{c.id}", type="tertiary"):
                    go(term=group, subject=s.name, chapter=c.id)
            if len(s.chapters) > 4:
                st.caption(f"+ {len(s.chapters) - 4} more")
            if st.button("Open subject →", key=f"open_{s.name}", type="primary"):
                go(term=group, subject=s.name)


# ---------------------------------------------------------------- subject page

def read_chapters(chs: list[Chapter]) -> list[ChapterData]:
    out = []
    with st.status("Reading chapters…", expanded=True) as status:
        for i, c in enumerate(chs, 1):
            d = load_cached(c)
            if d is None:
                status.update(label=f"Reading {i} of {len(chs)}: {c.display_name}")
                d = ingest(c, llm(), progress=status.write)
            out.append(d)
        status.update(label=f"{len(out)} chapter(s) ready", state="complete", expanded=False)
    return out


def default_sections(subject: str, usable: set[str] | None = None) -> list[dict]:
    """The subject's question types; with `usable`, ticks only those the selected chapters use."""
    every = types_for(subject)
    on = {t.key for t in every if t.on and (usable is None or t.key in usable)}
    if not on and usable:
        on = set(usable)
    return [{"Include": t.key in on, "Question type": t.label, "Heading (optional)": "", "How many": t.count,
             "Marks each": float(t.marks), "Lines / rows / parts": t.lines} for t in every]


def build_plans(rows: list[dict], subject: str) -> tuple[list[SectionPlan], list[str]]:
    by_label = {t.label: t for t in types_for(subject)}
    plans, problems, used = [], [], {}
    for r in rows:
        if not r.get("Include") or not r.get("Question type"):
            continue
        count = int(r.get("How many") or 0)
        if count <= 0:
            continue
        label, heading = r["Question type"], str(r.get("Heading (optional)") or "").strip()
        if label == CUSTOM_LABEL:
            if not heading:
                problems.append("A custom section needs a heading, e.g. 'Write the opposites'.")
                continue
            qtype = "custom"
        elif label in by_label:
            qtype = by_label[label].key
        else:
            continue
        used[qtype] = used.get(qtype, 0) + 1
        key = qtype if used[qtype] == 1 else f"{qtype}_{used[qtype]}"
        default_lines = by_label[label].lines if label in by_label else 2
        lines = r.get("Lines / rows / parts")
        lines = int(lines) if lines not in (None, "") else default_lines
        if qtype == "label_diagram":
            lines = max(2, lines or 5)
        plans.append(SectionPlan(key, qtype, heading, count, float(r.get("Marks each") or 1), lines))
    return plans, problems


def section_name(p: SectionPlan, subject: str) -> str:
    t = qtype_of(subject, p.qtype)
    return p.heading or (t.label if t else p.qtype)


def subject_page(subject: Subject) -> None:
    st.title(subject.name)
    imgs = subject.image_files()
    st.caption(f"`{subject.path}` · {len(subject.chapters)} chapter PDFs · "
               + (f"{len(imgs)} pictures in `images/`" if subject.images_dir.is_dir() else "no `images/` folder"))
    if subject.ignored:
        st.caption(f"🙈 **Left out** ({len(subject.ignored)}), because the file name or the heading inside the "
                   "PDF says composition or comprehension: " + " · ".join(subject.ignored))
    kinds = subject_of(subject.name)
    st.caption(f"**Question types{'' if kinds.key == 'general' else ' for ' + subject.name}:** "
               + " · ".join(t.label for t in kinds.types))
    noticed = sorted({x for c in subject.chapters if (d := load_cached(c)) for x in d.other_styles})
    if noticed:
        st.caption("The AI also noticed these question styles in the PDFs, which are not on the list yet: "
                   + "; ".join(noticed[:12]))
    if subject.ignored:
        st.caption(f"Not used ({' / '.join(IGNORE_WORDS)}): " + ", ".join(subject.ignored))

    # ---- chapters and what the background writer has done for them
    f1, f2 = st.columns([4, 1], vertical_alignment="bottom")
    flt = f1.text_input("Filter chapters", placeholder="type part of a name…", label_visibility="collapsed")
    if f2.button("↻ Refresh status", width="stretch"):
        st.rerun()
    chapters = [c for c in subject.chapters if flt.lower() in c.display_name.lower()
                or (load_cached(c) and flt.lower() in load_cached(c).title.lower())]
    lang_now = st.session_state.get(f"lang_{subject.name}", default_language(subject.name))
    rows = chapter_rows(subject, chapters, lang_now)
    pre = [i for i, c in enumerate(chapters) if c.id == qp.get("chapter")]
    event = st.dataframe(rows, hide_index=True, width="stretch", on_select="rerun", selection_mode="multi-row",
                         key=f"tbl_{group}_{subject.name}_{flt}",
                         selection_default={"selection": {"rows": pre}} if pre else None,
                         height=min(420, 38 + 35 * max(1, len(rows))),
                         column_config={"Status": st.column_config.TextColumn(width="medium"),
                                        "Questions": st.column_config.NumberColumn(width="small")})
    selected = [chapters[i] for i in event.selection.rows if i < len(chapters)]

    if not selected:
        st.info("Select one or more chapters in the table to make a question paper. Questions are written "
                "in the background, so a chapter can be used as soon as it shows 🟢 or ✅.")
        show_paper(subject)
        return

    # ---- paper options
    st.subheader("Paper")
    names = [(load_cached(c).title if load_cached(c) else c.display_name) for c in selected]
    sel_key = "_".join(c.id for c in selected)
    a, b, c_ = st.columns([4, 1, 1])
    title = a.text_input("Paper title", f"{subject.name} – {', '.join(names)}"[:120], key=f"title_{sel_key}")
    std = b.text_input("Std / Class", settings.std)
    langs = ["English", "Hindi", "Marathi"]
    language = c_.selectbox("Language", langs, index=langs.index(default_language(subject.name)),
                            key=f"lang_{subject.name}")

    usable = {t.key for ts in worker.types_by_chapter(subject.name, selected).values() for t in ts}
    st.markdown("**Sections**: tick the ones you want and set how many. The ones the selected chapter(s) "
                "use are ticked.")
    table = st.data_editor(
        default_sections(subject.name, usable),
        key=f"sections_editor_{subject_of(subject.name).key}_{abs(hash(tuple(sorted(usable))))}",
        num_rows="dynamic", hide_index=True, width="stretch",
        column_config={
            "Include": st.column_config.CheckboxColumn(width="small"),
            "Question type": st.column_config.SelectboxColumn(options=[t.label for t in types_for(subject.name)] + [CUSTOM_LABEL],
                                                              required=True, width="medium"),
            "Heading (optional)": st.column_config.TextColumn(
                help="Leave empty for the default heading. Custom sections need one, and are written by the "
                     "AI when the paper is made."),
            "How many": st.column_config.NumberColumn(min_value=0, max_value=40, step=1,
                                                      help="Questions in the section (for diagrams: pictures)."),
            "Marks each": st.column_config.NumberColumn(min_value=0, max_value=20, step=0.5),
            "Lines / rows / parts": st.column_config.NumberColumn(
                min_value=0, max_value=15, step=1,
                help="Written answers: answer lines (maths sums: working space). Differentiate: rows. "
                     "Label the diagram: parts to label."),
        })
    plans, problems = build_plans(table, subject.name)
    for p in problems:
        st.warning(p)

    n_types = len(plans)
    can_cover = any(p.qtype in COVERAGE_TYPES for p in plans)
    v1, v2 = st.columns([3, 1], vertical_alignment="bottom")
    cover_all = v1.toggle(
        "Cover the whole chapter", value=0 < n_types <= 2 and can_cover, key=f"cover_{n_types <= 2}",
        disabled=not can_cover,
        help="Picks one question for every key point in the chapter, using your chosen types. 'How many' is "
             "then set automatically. Differentiate and diagram sections keep your counts.")
    max_q = v2.number_input("Max questions", 10, 150, 60, step=5, disabled=not cover_all,
                            help="If the chapter has more key points than this, nearby points share a question.")

    ids = [c.id for c in selected]
    fps = {c.id: fingerprint(c.path) for c in selected}
    in_bank = {p.key: bank.available(ids, language, p.qtype, p.heading, fps, term_key()) for p in plans}
    missing = [p for p in plans if not in_bank[p.key]]
    unread = [c for c in selected if load_cached(c) is None]

    # ---- less common options
    with st.expander("More options"):
        source = st.segmented_control(
            "Make the paper from", ["Question bank", "New AI questions"], default="Question bank",
            key=f"src_{sel_key}", required=True,
            help="Question bank: instant, picks questions the background writer has already written "
                 "(least-used first). New AI questions: writes a fresh paper now (takes a minute or two).")
        o1, o2 = st.columns(2)
        difficulty = o1.selectbox("Difficulty (new AI questions only)", ["Easy", "Medium", "Challenging"], index=1)
        extra = o2.text_area("Extra instructions (new AI questions only)", height=68,
                             placeholder="e.g. focus on the keywords; avoid questions on page 3")
        o3, o4 = st.columns(2)
        hide_labels = o3.checkbox("Hide printed labels on diagrams", True)
        word_bank = o4.checkbox("Word bank for diagrams", True)

        st.markdown("**Question types for this PDF**")
        if len(selected) == 1:
            ch = selected[0]
            every = types_for(subject.name)
            label = {t.key: t.label for t in every}
            mine = worker.types_by_chapter(subject.name, [ch])[ch.id]
            hand = bank.type_overrides([ch.id]).get(ch.id)
            d = load_cached(ch)
            st.caption("Chosen by hand." if hand is not None else
                       "Chosen by the AI when it read the PDF." if d and d.types_sig else
                       "Not chosen yet: the writer will ask the AI soon. Until then all types are used.")
            if d and d.other_styles:
                st.caption("The PDF also has styles that are not on the list: " + "; ".join(d.other_styles))
            pick = st.multiselect("Question types written for this PDF", [t.key for t in every],
                                  default=[t.key for t in mine], format_func=label.get, key=f"types_{ch.id}")
            t1, t2 = st.columns(2)
            if t1.button("💾 Save these types", disabled=not pick or set(pick) == {t.key for t in mine},
                         width="stretch"):
                bank.set_type_override(ch.id, pick)
                worker.reset_chapters([ch.id])
                worker.queue_add([ch.id])
                log.info("Question types of %s › %s set by hand: %s", subject.name, ch.display_name,
                         ", ".join(label[k] for k in pick))
                st.toast("Saved. The writer removes the other types and writes any new ones next.", icon="💾")
                st.rerun()
            if t2.button("↩️ Use the AI's choice", disabled=hand is None, width="stretch"):
                bank.set_type_override(ch.id, None)
                worker.reset_chapters([ch.id])
                worker.queue_add([ch.id])
                log.info("Question types of %s › %s back to the AI's choice", subject.name, ch.display_name)
                st.rerun()
        else:
            st.caption("Select a single chapter to see or change the question types written for it.")

        st.markdown("**Question bank for the selected chapter(s)**")
        k1, k2 = st.columns(2)
        if k1.button("⏩ Write questions for these chapters next", width="stretch",
                     help="Moves them to the front of the background writer's queue."):
            worker.queue_add(ids)
            log.info("Asked the writer to do next: %s › %s", subject.name, ", ".join(names))
            st.toast("Queued. The writer will take them next.", icon="⏩")
        really = k2.checkbox("I want to throw away their questions", key=f"really_{sel_key}")
        if k2.button("♻️ Delete and rewrite all their questions", disabled=not really, width="stretch"):
            bank.clear(ids, language)
            log.info("Deleted all %s questions of %s › %s; they will be rewritten", language, subject.name,
                     ", ".join(names))
            worker.reset_chapters(ids)
            worker.queue_add(ids)
            st.rerun()
        qrows = bank.list_questions(ids, language, fps, term_key())
        if qrows:
            def _text(r: dict) -> str:
                it = json.loads(r["item"])
                return it.get("q") or it.get("left") or (f"{it.get('a')} / {it.get('b')}" if it.get("a")
                                                           else Path(it.get("image", "")).name)
            st.caption(f"{len(qrows)} questions. Select rows to delete bad ones.")
            ev = st.dataframe([{"Chapter": r["chapter_title"], "Type": r["heading"] or r["qtype"],
                                "Question": _text(r), "Used": r["used"]} for r in qrows],
                              hide_index=True, on_select="rerun", selection_mode="multi-row",
                              key=f"bank_{sel_key}_{language}", height=300)
            chosen = [qrows[i]["id"] for i in ev.selection.rows]
            if st.button(f"🗑️ Delete {len(chosen)} selected", disabled=not chosen):
                bank.delete(chosen)
                log.info("Deleted %d banked question(s) of %s › %s", len(chosen), subject.name, ", ".join(names))
                st.rerun()

    use_bank = source == "Question bank"
    if use_bank:
        st.dataframe([{"Section": section_name(p, subject.name), "In the bank": in_bank[p.key],
                       "Paper uses": "auto" if cover_all and p.qtype in COVERAGE_TYPES else p.count}
                      for p in plans], hide_index=True, width="content")
        if unread:
            st.warning("Not read yet: " + ", ".join(c.display_name for c in unread)
                       + ". The background writer will get to it, or use ⏩ under More options.")
        elif missing:
            st.caption("No questions yet for: " + ", ".join(section_name(p, subject.name) for p in missing)
                       + (". The background writer is still working on them" if language
                          == default_language(subject.name) else f". The background writer only writes "
                          f"{default_language(subject.name)}")
                       + ". These sections will be left out, or choose *New AI questions* under More options.")

    opts = PaperOptions(subject=subject.name, std=std.strip(), language=language, difficulty=difficulty,
                        title=title.strip() or subject.name, extra=extra, hide_printed_labels=hide_labels,
                        word_bank=word_bank, cover_all=cover_all and can_cover, max_questions=int(max_q))
    ready = bool(plans) and (not use_bank or (not unread and len(missing) < len(plans)))
    if st.button("✨ Make the question paper", type="primary", disabled=not ready):
        try:
            if use_bank:
                data = [load_cached(c) for c in selected]
                with st.status("Picking questions…", expanded=False) as status:
                    paper = paper_from_bank(data, plans, opts, llm(), status.write)
                    status.update(label="Question paper ready", state="complete")
            else:
                data = read_chapters(selected)
                with st.status("Writing new questions…", expanded=True) as status:
                    paper = generate_paper(llm(), data, imgs, plans, opts, progress=status.write)
                    if len(data) == 1:   # new AI questions also go into the bank
                        for sec in paper["sections"]:
                            bank.add(data[0].id, data[0].title, subject.name, language, sec["type"],
                                     sec["heading"] if sec["type"] == "custom" else "", sec["items"],
                                     data[0].fingerprint, term_key())
                    status.update(label="Question paper ready", state="complete", expanded=False)
            if not hide_labels:
                for s in paper["sections"]:
                    for it in s["items"]:
                        it.pop("text_boxes", None)
            st.session_state.paper = paper
            st.session_state.paper_owner = (group, subject.name)
            log.info("Made a paper from %s: %s › %s (%s) – %s%s", "the bank" if use_bank else "new AI questions",
                     subject.name, ", ".join(names), language,
                     ", ".join(f"{len(x['items'])} {x['type']}" for x in paper["sections"]) or "no questions",
                     " · warnings: " + " / ".join(paper["warnings"]) if paper.get("warnings") else "")
        except LLMError as e:
            log.error("Could not make the paper for %s › %s: %s", subject.name, ", ".join(names), e)
            st.error(str(e))

    show_paper(subject)


# ---------------------------------------------------------------- generated paper

def save_outputs(paper: dict, q_pdf: bytes, k_pdf: bytes) -> Path:
    folder = OUTPUT_DIR / slug(paper["subject"]) / f"{datetime.now():%Y%m%d_%H%M}_{slug(paper['title'])}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "question_paper.pdf").write_bytes(q_pdf)
    (folder / "answer_key.pdf").write_bytes(k_pdf)
    (folder / "paper.json").write_text(json.dumps(paper, ensure_ascii=False, indent=1), encoding="utf-8")
    return folder


def show_paper(subject: Subject) -> None:
    paper = st.session_state.get("paper")
    if not paper or st.session_state.get("paper_owner") != (group, subject.name):
        return
    st.divider()
    st.subheader(f"📄 {paper['title']}")
    st.caption(f"{len(paper['sections'])} sections · {total_marks(paper):g} marks · made {paper['created']}")
    for w in paper.get("warnings", []):
        st.warning(w)
    cov = paper.get("coverage") or {}
    if cov.get("points"):
        pts, done = cov["points"], set(cov.get("covered", []))
        missing = [i for i in range(1, len(pts) + 1) if i not in done]
        msg = f"Covers {len(pts) - len(missing)} of {len(pts)} key points in the chapter"
        (st.warning if missing else st.success)(msg + (" — use 'Rewrite this section' to fill gaps"
                                                       if missing else ""), icon=":material/checklist:")
        with st.expander("Key points and which question tests each"):
            where: dict[int, str] = {}
            for n, s in enumerate(paper["sections"], 1):
                for q, it in enumerate(s["items"], 1):
                    for k in it.get("kp", []):
                        where.setdefault(k, f"Section {n}, Q{q}")
            st.dataframe([{"#": i, "Key point": t, "Tested in": where.get(i, "not covered")}
                          for i, t in enumerate(pts, 1)], hide_index=True)

    q_html = render_html(paper, False, settings.school_name)
    k_html = render_html(paper, True, settings.school_name)
    base = slug(paper["title"])

    d1, d2, d3, d4 = st.columns(4)
    if find_browser():
        try:
            with st.spinner("Making PDFs…"):
                q_pdf, k_pdf = make_pdf(q_html), make_pdf(k_html)
            d1.download_button("⬇️ Question paper (PDF)", q_pdf, f"{base}.pdf", "application/pdf", type="primary")
            d2.download_button("⬇️ Answer key (PDF)", k_pdf, f"{base}_answer_key.pdf", "application/pdf")
            if d3.button("💾 Save to output folder"):
                folder = save_outputs(paper, q_pdf, k_pdf)
                log.info("Saved \"%s\" to %s", paper["title"], folder)
                st.success(f"Saved to `{folder}`")
        except Exception as e:  # noqa: BLE001
            log.error("PDF conversion failed for \"%s\": %s", paper["title"], e)
            st.error(f"PDF conversion failed: {e}")
    d4.download_button("⬇️ HTML (print from browser)", q_html, f"{base}.html", "text/html")

    # regenerate one section
    if paper["sections"] or paper.get("plans"):
        r1, r2, r3 = st.columns([2, 1, 2])
        keys = [p["key"] for p in paper["plans"] if p["count"] > 0]
        label_of = {s["key"]: s["heading"] for s in paper["sections"]}
        pick = r1.selectbox("Not happy with a section?", keys, format_func=lambda k: label_of.get(k, k),
                            label_visibility="collapsed")
        if paper.get("source") == "bank" and r3.button("🎲 Pick different questions",
                                                      help="Swap this section for other questions from the bank."):
            st.session_state.paper = repick_section(paper, pick)
            log.info("Picked different questions for section %s of \"%s\"", pick, paper["title"])
            st.rerun()
        if r2.button("🔁 Rewrite this section"):
            chs = [c for c in subject.chapters if c.id in paper["chapter_ids"]]
            data = [load_cached(c) for c in chs]
            data = [d for d in data if d]
            try:
                with st.status("Rewriting…", expanded=True) as status:
                    log.info("Rewriting section %s of \"%s\" with the AI", pick, paper["title"])
                    st.session_state.paper = regenerate_section(llm(), paper, pick, data, subject.image_files(),
                                                                status.write)
                    status.update(label="Done", state="complete", expanded=False)
                st.rerun()
            except LLMError as e:
                log.error("Could not rewrite section %s of \"%s\": %s", pick, paper["title"], e)
                st.error(str(e))

    t1, t2, t3 = st.tabs(["Question paper", "Answer key", "✏️ Edit questions"])
    with t1:
        st.iframe(q_html, height=1000, alt="Preview of the printable question paper")
    with t2:
        st.iframe(k_html, height=1000, alt="Preview of the answer key")
    with t3:
        st.caption("Change wording, delete items or fix answers here, then press Apply. "
                   "MCQ `answer` is the option number counting from 0.")
        txt = st.text_area("Sections (JSON)", json.dumps(paper["sections"], ensure_ascii=False, indent=2),
                           height=500, key=f"edit_{paper['seed']}")
        if st.button("Apply changes"):
            try:
                secs = json.loads(txt)
                assert isinstance(secs, list) and all("items" in s and "type" in s for s in secs)
                paper["sections"] = secs
                st.rerun()
            except (ValueError, AssertionError):
                st.error("That isn't valid — check commas and quotes.")


# ---------------------------------------------------------------- route

LEVEL_ICON = {"INFO": "ℹ️ info", "WARNING": "⚠️ warning", "ERROR": "❌ error", "CRITICAL": "❌ critical"}


@st.fragment(run_every=5)
def log_view(process: str, n: int, problems_only: bool, find: str) -> None:
    entries = logs.read(process, n)
    if problems_only:
        entries = [e for e in entries if e["level"] != "INFO"]
    if find:
        entries = [e for e in entries if find.lower() in (e["message"] + " " + e["area"]).lower()]
    path = logs.FILES[process]
    if not entries:
        st.info("Nothing logged yet." if not path.exists() else "No matching entries.")
        return
    st.dataframe([{"Time": e["time"], "Level": LEVEL_ICON.get(e["level"], e["level"]), "Area": e["area"],
                   "What happened": e["message"]} for e in entries],
                 hide_index=True, width="stretch", height=620,
                 column_config={"Time": st.column_config.TextColumn(width="small"),
                                "Level": st.column_config.TextColumn(width="small"),
                                "Area": st.column_config.TextColumn(width="small"),
                                "What happened": st.column_config.TextColumn(width="large")})
    st.caption(f"Showing {len(entries)} entries, newest first · refreshes every 5 s · `{path}`")


def logs_page() -> None:
    st.title("📜 Logs")
    st.caption("What the background question writer and this app have been doing. The files are plain text "
               f"in `{logs.LOG_DIR}`.")
    c1, c2, c3 = st.columns([1, 1, 3], vertical_alignment="bottom")
    n = c1.selectbox("Show", [200, 500, 2000], format_func=lambda x: f"last {x} entries")
    problems_only = c2.toggle("Only warnings and errors")
    find = c3.text_input("Search", placeholder="e.g. Science, Plants, failed, waiting")
    tabs = st.tabs(["🤖 Background writer", "🖥️ App"])
    for tab, process in zip(tabs, ("writer", "app")):
        with tab:
            log_view(process, n, problems_only, find)
            path = logs.FILES[process]
            if path.exists():
                st.download_button(f"⬇️ Download {path.name}", path.read_bytes(), path.name, "text/plain",
                                   key=f"dl_{process}")


current = next((s for s in subjects if s.name == qp.get("subject")), None)
if qp.get("page") == "logs":
    logs_page()
elif current is None:
    home()
else:
    subject_page(current)
