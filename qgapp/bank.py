"""Question bank: questions written once by the LLM, stored per chapter in SQLite, then picked
at random (least-used first, spread over the chapter's key points) to make papers instantly."""
from __future__ import annotations

import json
import random
import sqlite3
from contextlib import closing
from datetime import datetime

from .settings import DATA_DIR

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
    source_fp     TEXT NOT NULL DEFAULT ''  -- size-mtime of the PDF the question was written from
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
    return con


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
        items: list[dict], source_fp: str = "") -> int:
    now = datetime.now().isoformat(timespec="seconds")
    rows = []
    for it in items:
        it = dict(it)
        pts = it.pop("kp", [])  # key-point numbers (not the differentiate "points" rows)
        it.pop("bank_id", None)
        rows.append((chapter_id, chapter_title, subject, language, qtype, _bank_heading(qtype, heading),
                     json.dumps(it, ensure_ascii=False), json.dumps(pts), now, source_fp))
    with closing(_connect()) as con, con:
        con.executemany("INSERT INTO questions (chapter_id, chapter_title, subject, language, qtype, heading, "
                        "item, points, created, source_fp) VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
    return len(rows)


def _select(chapter_ids: list[str], language: str, extra: str = "", args: tuple = ()) -> list[sqlite3.Row]:
    if not chapter_ids:
        return []
    q = ",".join("?" * len(chapter_ids))
    with closing(_connect()) as con:
        return con.execute(f"SELECT * FROM questions WHERE language=? AND chapter_id IN ({q}) {extra}",
                           [language, *chapter_ids, *args]).fetchall()


def available(chapter_ids: list[str], language: str, qtype: str, heading: str = "", fps: Fps = None) -> int:
    return len(_rows(chapter_ids, language, qtype, heading, set(), fps))


def _rows(chapter_ids: list[str], language: str, qtype: str, heading: str, exclude: set[int],
          fps: Fps = None) -> list[sqlite3.Row]:
    rows = _select(chapter_ids, language, "AND qtype=? AND heading=?", (qtype, _bank_heading(qtype, heading)))
    return [r for r in rows if r["id"] not in exclude and _fresh(r, fps)]


def summary(fps: dict[str, str], language: str, qtypes: list[tuple[str, str]] | None = None) -> dict[str, dict]:
    """Per chapter: {"n": usable questions, "stale": questions from an older PDF, "kp": key points tested}.
    qtypes [(qtype, heading)] limits the count to those question types."""
    want = {(t, _bank_heading(t, h)) for t, h in qtypes} if qtypes else None
    out = {cid: {"n": 0, "stale": 0, "kp": set()} for cid in fps}
    for r in _select(list(fps), language):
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
         exclude: set[int] = frozenset(), rng: random.Random | None = None, fps: Fps = None) -> list[dict]:
    """n questions: least-used first, taking turns between chapters, and avoiding two questions
    on the same key point while other points are still available."""
    rng = rng or random.Random()
    rows = _rows(chapter_ids, language, qtype, heading, set(exclude), fps)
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
                  fps: Fps = None) -> dict[tuple[str, str], list[dict]]:
    """For 'cover the whole chapter': one question per key point (or per group of neighbouring points
    when capped), with the point's question type taken in turns from `sections` [(qtype, heading)]."""
    rng = rng or random.Random()
    pools = {s: _rows([chapter_id], language, s[0], s[1], set(), fps) for s in sections}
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


def list_questions(chapter_ids: list[str], language: str, fps: Fps = None) -> list[dict]:
    """Banked questions; with fps, only those written from the current version of each PDF."""
    rows = _select(chapter_ids, language, "ORDER BY chapter_title, qtype, heading, id")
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
