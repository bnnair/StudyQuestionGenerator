"""Question bank: questions written once by the LLM, stored per chapter in SQLite, then picked
at random (least-used first, spread over the chapter's key points) to make papers instantly."""
from __future__ import annotations

import json
import logging
import random
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from .settings import CACHE_DIR, DATA_DIR

DB_FILE = DATA_DIR / "question_bank.sqlite"

SCHEMA = """
CREATE TABLE IF NOT EXISTS questions (
    id            INTEGER PRIMARY KEY,
    chapter_id    TEXT NOT NULL,
    chapter_title TEXT NOT NULL,
    subject       TEXT NOT NULL,
    language      TEXT NOT NULL,
    qtype         TEXT NOT NULL,           -- a QTYPES key, or 'custom'
    heading       TEXT NOT NULL DEFAULT '', -- custom sections are banked under their heading
    item          TEXT NOT NULL,           -- the question as JSON (same shape the paper uses)
    points        TEXT NOT NULL DEFAULT '[]', -- key-point numbers (per chapter) it tests
    created       TEXT NOT NULL,
    used          INTEGER NOT NULL DEFAULT 0,
    last_used     TEXT,
    source_fp     TEXT NOT NULL DEFAULT '', -- size-mtime of the PDF the question was written from
    term          TEXT NOT NULL DEFAULT ''  -- term folder of the chapter, e.g. 'FirstHalf'
);
CREATE INDEX IF NOT EXISTS ix_q ON questions (chapter_id, language, qtype, heading);
CREATE TABLE IF NOT EXISTS headings (language TEXT, qtype TEXT, text TEXT, PRIMARY KEY (language, qtype));
-- background writer: how far each chapter has got, what the writer is doing, chapters asked for first
CREATE TABLE IF NOT EXISTS chapter_status (
    chapter_id  TEXT PRIMARY KEY,
    language    TEXT NOT NULL,
    fp          TEXT NOT NULL,              -- PDF version the depth below refers to
    depth       INTEGER NOT NULL DEFAULT 0, -- bank filled to this many questions per key point
    error       TEXT NOT NULL DEFAULT '',
    fails       INTEGER NOT NULL DEFAULT 0,
    retry_after REAL NOT NULL DEFAULT 0,
    updated     TEXT
);
CREATE TABLE IF NOT EXISTS worker (
    id INTEGER PRIMARY KEY CHECK (id = 1), heartbeat REAL, state TEXT, message TEXT,
    chapter_id TEXT, done INTEGER, total INTEGER
);
CREATE TABLE IF NOT EXISTS queue (chapter_id TEXT PRIMARY KEY, added REAL);
-- question types chosen by hand for a chapter (instead of the AI's choice)
CREATE TABLE IF NOT EXISTS chapter_types (chapter_id TEXT PRIMARY KEY, types TEXT NOT NULL);
"""
_ready = False


def _connect() -> sqlite3.Connection:
    """The app and the background writer share this database, so wait for each other's writes."""
    global _ready
    DB_FILE.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_FILE, timeout=60)
    con.row_factory = sqlite3.Row
    if _ready:
        return con
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    _ready = True
    cols = {r["name"] for r in con.execute("PRAGMA table_info(questions)")}
    if "source_fp" not in cols:  # databases made before PDF-change tracking
        con.execute("ALTER TABLE questions ADD COLUMN source_fp TEXT NOT NULL DEFAULT ''")
    if "term" not in cols:       # databases made before questions were tagged with their term
        con.execute("ALTER TABLE questions ADD COLUMN term TEXT NOT NULL DEFAULT ''")
    con.execute("CREATE INDEX IF NOT EXISTS ix_term ON questions (term, language)")
    _backfill_terms(con)
    if con.execute("PRAGMA user_version").fetchone()[0] < 1:
        _drop_old_maths(con)
        con.execute("PRAGMA user_version = 1")
    con.commit()
    return con


def _drop_old_maths(con: sqlite3.Connection) -> None:
    """One-time clean-up: maths questions banked before maths had its own types and rules (some even
    ask about pictures the child cannot see). The writer rewrites those chapters with the maths types."""
    from .qtypes import MATH_SUBJECTS
    q = ",".join("?" * len(MATH_SUBJECTS))
    ids = [r[0] for r in con.execute(f"SELECT DISTINCT chapter_id FROM questions WHERE lower(subject) IN ({q})",
                                     tuple(MATH_SUBJECTS))]
    if ids:
        marks = ",".join("?" * len(ids))
        con.execute(f"DELETE FROM questions WHERE chapter_id IN ({marks})", ids)
        con.execute(f"DELETE FROM chapter_status WHERE chapter_id IN ({marks})", ids)
        logging.getLogger(__name__).info("Removed the old maths questions of %d chapter(s); they will be "
                                         "rewritten with the maths question types", len(ids))


def term_of(pdf_path: str | Path) -> str:
    """The term folder a chapter PDF belongs to: <root>/<term>/<subject>/<chapter>.pdf -> <term>.
    (Libraries without term folders get the root folder's name, e.g. 'Std-4'.)"""
    return Path(pdf_path).parent.parent.name


def _backfill_terms(con: sqlite3.Connection) -> None:
    """Fill in the term of questions banked before the term column existed, from each chapter's cache."""
    for (cid,) in con.execute("SELECT DISTINCT chapter_id FROM questions WHERE term=''").fetchall():
        try:
            src = json.loads((CACHE_DIR / "chapters" / cid / "data.json").read_text(encoding="utf-8"))["source"]
        except (OSError, ValueError, KeyError):
            continue
        con.execute("UPDATE questions SET term=? WHERE chapter_id=? AND term=''", (term_of(src), cid))


Fps = dict[str, str] | None   # {chapter_id: current PDF fingerprint}; None = don't check


def _fresh(r: sqlite3.Row, fps: Fps) -> bool:
    """False when the question was written from an older version of the chapter's PDF."""
    if not fps or not r["source_fp"]:
        return True
    cur = fps.get(r["chapter_id"])
    return cur is None or cur == r["source_fp"]


def _bank_heading(qtype: str, heading: str) -> str:
    return heading.strip() if qtype == "custom" else ""


def add(chapter_id: str, chapter_title: str, subject: str, language: str, qtype: str, heading: str,
        items: list[dict], source_fp: str = "", term: str = "") -> int:
    now = datetime.now().isoformat(timespec="seconds")
    rows = []
    for it in items:
        it = dict(it)
        pts = it.pop("kp", [])  # key-point numbers (not the differentiate "points" rows)
        it.pop("bank_id", None)
        rows.append((chapter_id, chapter_title, subject, language, qtype, _bank_heading(qtype, heading),
                     json.dumps(it, ensure_ascii=False), json.dumps(pts), now, source_fp, term))
    with closing(_connect()) as con, con:
        con.executemany("INSERT INTO questions (chapter_id, chapter_title, subject, language, qtype, heading, "
                        "item, points, created, source_fp, term) VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
    return len(rows)


def _select(chapter_ids: list[str], language: str, extra: str = "", args: tuple = (),
            term: str | None = None) -> list[sqlite3.Row]:
    """Questions of these chapters; with term, only those banked for that term folder."""
    if not chapter_ids:
        return []
    q = ",".join("?" * len(chapter_ids))
    t_sql, t_arg = ("AND term=? ", [term]) if term is not None else ("", [])
    with closing(_connect()) as con:
        return con.execute(f"SELECT * FROM questions WHERE language=? {t_sql}AND chapter_id IN ({q}) {extra}",
                           [language, *t_arg, *chapter_ids, *args]).fetchall()


def available(chapter_ids: list[str], language: str, qtype: str, heading: str = "", fps: Fps = None,
              term: str | None = None) -> int:
    return len(_rows(chapter_ids, language, qtype, heading, set(), fps, term))


def _rows(chapter_ids: list[str], language: str, qtype: str, heading: str, exclude: set[int],
          fps: Fps = None, term: str | None = None) -> list[sqlite3.Row]:
    rows = _select(chapter_ids, language, "AND qtype=? AND heading=?", (qtype, _bank_heading(qtype, heading)),
                   term)
    return [r for r in rows if r["id"] not in exclude and _fresh(r, fps)]


def summary(fps: dict[str, str], language: str, qtypes: list[tuple[str, str]] | None = None,
            term: str | None = None) -> dict[str, dict]:
    """Per chapter: {"n": usable questions, "stale": questions from an older PDF, "kp": key points tested}.
    qtypes [(qtype, heading)] limits the count to those question types."""
    want = {(t, _bank_heading(t, h)) for t, h in qtypes} if qtypes else None
    out = {cid: {"n": 0, "stale": 0, "kp": set()} for cid in fps}
    for r in _select(list(fps), language, term=term):
        if want is not None and (r["qtype"], r["heading"]) not in want:
            continue
        d = out[r["chapter_id"]]
        if _fresh(r, fps):
            d["n"] += 1
            d["kp"].update(json.loads(r["points"]))
        else:
            d["stale"] += 1
    return out


def remove_stale(fps: dict[str, str], language: str | None = None) -> int:
    """Delete questions written from an older version of each chapter's PDF."""
    removed = 0
    with closing(_connect()) as con, con:
        for cid, fp in fps.items():
            sql = "DELETE FROM questions WHERE chapter_id=? AND source_fp<>'' AND source_fp<>?"
            args: list = [cid, fp]
            if language:
                sql += " AND language=?"
                args.append(language)
            removed += con.execute(sql, args).rowcount
    return removed


def _to_item(r: sqlite3.Row) -> dict:
    it = json.loads(r["item"])
    it["bank_id"] = r["id"]
    it["chapter_id"] = r["chapter_id"]
    it["kp"] = json.loads(r["points"])
    return it


def pick(chapter_ids: list[str], language: str, qtype: str, heading: str, n: int,
         exclude: set[int] = frozenset(), rng: random.Random | None = None, fps: Fps = None,
         term: str | None = None) -> list[dict]:
    """n questions: least-used first, taking turns between chapters, and avoiding two questions
    on the same key point while other points are still available."""
    rng = rng or random.Random()
    rows = _rows(chapter_ids, language, qtype, heading, set(exclude), fps, term)
    rng.shuffle(rows)
    rows.sort(key=lambda r: r["used"])  # stable: random order within the same usage count
    pools: dict[str, list[sqlite3.Row]] = {}
    for r in rows:
        pools.setdefault(r["chapter_id"], []).append(r)
    order = list(pools)
    rng.shuffle(order)
    chosen: list[sqlite3.Row] = []
    seen_points: set[tuple[str, int]] = set()
    while len(chosen) < n and any(pools.values()):
        for cid in order:
            pool = pools[cid]
            if not pool or len(chosen) >= n:
                continue
            fresh = next((r for r in pool if not any((cid, p) in seen_points for p in json.loads(r["points"]))),
                         pool[0])
            pool.remove(fresh)
            chosen.append(fresh)
            seen_points.update((cid, p) for p in json.loads(fresh["points"]))
    return [_to_item(r) for r in chosen]


def pick_covering(chapter_id: str, language: str, sections: list[tuple[str, str]], n_points: int,
                  max_questions: int, rng: random.Random | None = None,
                  fps: Fps = None, term: str | None = None) -> dict[tuple[str, str], list[dict]]:
    """For 'cover the whole chapter': one question per key point (or per group of neighbouring points
    when capped), with the point's question type taken in turns from `sections` [(qtype, heading)]."""
    rng = rng or random.Random()
    pools = {s: _rows([chapter_id], language, s[0], s[1], set(), fps, term) for s in sections}
    for rows in pools.values():
        rng.shuffle(rows)
        rows.sort(key=lambda r: r["used"])
    out: dict[tuple[str, str], list[dict]] = {s: [] for s in sections}
    covered: set[int] = set()
    used_ids: set[int] = set()
    turn = 0
    for p in range(1, n_points + 1):
        if p in covered or sum(len(v) for v in out.values()) >= max_questions:
            continue
        for k in range(len(sections)):
            s = sections[(turn + k) % len(sections)]
            r = next((r for r in pools[s] if r["id"] not in used_ids and p in json.loads(r["points"])), None)
            if r:
                out[s].append(_to_item(r))
                used_ids.add(r["id"])
                covered.update(json.loads(r["points"]))
                turn += 1
                break
    return out


def mark_used(ids: list[int]) -> None:
    if not ids:
        return
    now = datetime.now().isoformat(timespec="seconds")
    with closing(_connect()) as con, con:
        con.executemany("UPDATE questions SET used = used + 1, last_used = ? WHERE id = ?", [(now, i) for i in ids])


def list_questions(chapter_ids: list[str], language: str, fps: Fps = None, term: str | None = None) -> list[dict]:
    """Banked questions; with fps, only those written from the current version of each PDF."""
    rows = _select(chapter_ids, language, "ORDER BY chapter_title, qtype, heading, id", term=term)
    return [dict(r) for r in rows if _fresh(r, fps)]


def delete(ids: list[int]) -> None:
    with closing(_connect()) as con, con:
        con.executemany("DELETE FROM questions WHERE id = ?", [(i,) for i in ids])


def clear(chapter_ids: list[str], language: str, qtype: str | None = None) -> None:
    q = ",".join("?" * len(chapter_ids))
    sql = f"DELETE FROM questions WHERE language=? AND chapter_id IN ({q})"
    args: list = [language, *chapter_ids]
    if qtype:
        sql += " AND qtype=?"
        args.append(qtype)
    with closing(_connect()) as con, con:
        con.execute(sql, args)


def remove_other_types(chapter_id: str, keep: set[str]) -> int:
    """Delete a chapter's questions whose type is not in `keep` (custom sections are kept).
    Used when a subject's question types change, e.g. maths moving to its own types."""
    q = ",".join("?" * len(keep))
    with closing(_connect()) as con, con:
        cur = con.execute(f"DELETE FROM questions WHERE chapter_id=? AND qtype!='custom' AND qtype NOT IN ({q})",
                          (chapter_id, *keep))
        return cur.rowcount


# ---------------------------------------------------------------- section headings per language
# (non-English papers use the heading the LLM wrote in that language when the bank was built)

def save_heading(language: str, qtype: str, text: str) -> None:
    if not text or language == "English":
        return
    with closing(_connect()) as con, con:
        con.execute("INSERT OR REPLACE INTO headings VALUES (?,?,?)", (language, qtype, text))


def get_heading(language: str, qtype: str) -> str:
    with closing(_connect()) as con:
        r = con.execute("SELECT text FROM headings WHERE language=? AND qtype=?", (language, qtype)).fetchone()
    return r["text"] if r else ""


# ---------------------------------------------------------------- question types chosen by hand per chapter

def type_overrides(chapter_ids: list[str]) -> dict[str, list[str]]:
    if not chapter_ids:
        return {}
    q = ",".join("?" * len(chapter_ids))
    with closing(_connect()) as con:
        rows = con.execute(f"SELECT chapter_id, types FROM chapter_types WHERE chapter_id IN ({q})", chapter_ids)
        return {r["chapter_id"]: json.loads(r["types"]) for r in rows}


def set_type_override(chapter_id: str, types: list[str] | None) -> None:
    """Save the question types chosen by hand for a chapter; None goes back to the AI's choice."""
    with closing(_connect()) as con, con:
        if types is None:
            con.execute("DELETE FROM chapter_types WHERE chapter_id=?", (chapter_id,))
        else:
            con.execute("INSERT OR REPLACE INTO chapter_types VALUES (?,?)", (chapter_id, json.dumps(types)))
