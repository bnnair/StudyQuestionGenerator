"""Background question writer.

Runs as its own process (started by the app, or by the Docker container) and keeps going while the app
is up: it walks every term > subject > chapter PDF under the root folder, reads each chapter once,
then fills the question bank with every question type, in passes:

  pass 0   read every chapter (text, pictures, OCR of scanned pages)
  pass 1   about 1 question per key point per type, for every chapter  (every chapter usable quickly)
  pass 2.. more questions per key point, up to settings.bank_per_point / bank_max_per_type

Progress is kept in the bank database (tables chapter_status, worker, queue), so the app can show it
and the writer carries on where it stopped after a restart. A chapter whose PDF changes starts again.
When everything is done it re-checks the folders every few minutes for new or changed PDFs.

Run by hand:  python -m qgapp.worker
"""
from __future__ import annotations

import logging
import os
import random
import subprocess
import sys
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import bank, logs
from .generator import PaperOptions, SectionPlan, build_bank
from .ingest import ChapterData, _chapter_dir, check_types, fingerprint, ingest, load_cached, needs_types
from .library import Chapter, Subject, active_group, list_groups, list_subjects
from .llm import LLM, LLMError
from .qtypes import QType, default_language, types_for
from .settings import APP_DIR, DATA_DIR, SETTINGS_FILE, Settings, load_settings

log = logging.getLogger("qg.worker")
LOCK_FILE = DATA_DIR / "worker.lock"
IDLE_RECHECK = 60           # seconds between folder re-checks (for new or changed PDFs) once everything is done
HUB_WAIT = (300, 600)       # when the AI fails 3 times in a row: wait 5–10 minutes, then try again
PAUSE_BETWEEN_JOBS = 2
RETRY_DELAYS = [600, 1800, 3600, 4 * 3600]   # after a chapter fails 1, 2, 3, 4+ times


# ---------------------------------------------------------------- single-instance lock

def _lock(f) -> bool:
    try:
        f.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _unlock(f) -> None:
    try:
        f.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


def is_running() -> bool:
    """True while a writer process holds the lock."""
    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(LOCK_FILE, "a+") as f:
        if _lock(f):
            _unlock(f)
            return False
        return True


def start() -> bool:
    """Start the writer in the background unless one is already running. It shares the app's console,
    so stopping the app (Ctrl+C / closing the window / stopping the container) stops it too."""
    if is_running():
        return False
    logs.LOG_DIR.mkdir(parents=True, exist_ok=True)
    out = open(logs.LOG_DIR / "writer-startup.log", "ab")   # only crashes before logging starts land here
    env = {**os.environ, "QG_WORKER_SPAWNED": "1"}
    subprocess.Popen([sys.executable, "-m", "qgapp.worker"], cwd=APP_DIR, stdin=subprocess.DEVNULL,
                     stdout=out, stderr=subprocess.STDOUT, env=env)
    return True


# ---------------------------------------------------------------- shared state (read by the app)

def set_state(state: str, message: str, chapter_id: str = "", done: int = 0, total: int = 0) -> None:
    with closing(bank._connect()) as con, con:
        con.execute("INSERT OR REPLACE INTO worker VALUES (1,?,?,?,?,?,?)",
                    (time.time(), state, message, chapter_id, done, total))


def get_state() -> dict:
    """{"state": starting|working|waiting|idle|paused|error|stopped, "message", "chapter_id", "done",
    "total", "heartbeat", "running"}"""
    with closing(bank._connect()) as con:
        r = con.execute("SELECT * FROM worker WHERE id=1").fetchone()
    d = dict(r) if r else {"state": "stopped", "message": "", "chapter_id": "", "done": 0, "total": 0,
                           "heartbeat": 0}
    d["running"] = is_running()
    if not d["running"]:
        d["state"], d["chapter_id"] = "stopped", ""
    return d


def chapter_states(ids: list[str]) -> dict[str, dict]:
    if not ids:
        return {}
    q = ",".join("?" * len(ids))
    with closing(bank._connect()) as con:
        rows = con.execute(f"SELECT * FROM chapter_status WHERE chapter_id IN ({q})", ids).fetchall()
    return {r["chapter_id"]: dict(r) for r in rows}


def level(row: dict | None, fp: str) -> int:
    """How far a chapter's bank has been filled (questions per key point) for this PDF version."""
    return row["depth"] if row and row["fp"] == fp else 0


def _mark(cid: str, language: str, fp: str, **fields) -> None:
    with closing(bank._connect()) as con, con:
        r = con.execute("SELECT * FROM chapter_status WHERE chapter_id=?", (cid,)).fetchone()
        row = dict(r) if r and r["fp"] == fp and r["language"] == language else \
            {"depth": 0, "error": "", "fails": 0, "retry_after": 0}
        row.update(fields)
        con.execute("INSERT OR REPLACE INTO chapter_status VALUES (?,?,?,?,?,?,?,?)",
                    (cid, language, fp, row["depth"], row["error"], row["fails"], row["retry_after"],
                     datetime.now().isoformat(timespec="seconds")))


def reset_chapters(ids: list[str]) -> None:
    """Forget the writer's progress for these chapters, so it fills them again."""
    if ids:
        with closing(bank._connect()) as con, con:
            con.executemany("DELETE FROM chapter_status WHERE chapter_id=?", [(i,) for i in ids])


def queue_add(ids: list[str]) -> None:
    """Ask the writer to do these chapters next (fully), before anything else."""
    with closing(bank._connect()) as con, con:
        con.executemany("INSERT OR IGNORE INTO queue VALUES (?,?)", [(i, time.time()) for i in ids])
        con.executemany("UPDATE chapter_status SET retry_after=0 WHERE chapter_id=?", [(i,) for i in ids])


def queued() -> list[str]:
    with closing(bank._connect()) as con:
        return [r["chapter_id"] for r in con.execute("SELECT chapter_id FROM queue ORDER BY added")]


def _unqueue(cid: str) -> None:
    with closing(bank._connect()) as con, con:
        con.execute("DELETE FROM queue WHERE chapter_id=?", (cid,))


# ---------------------------------------------------------------- choosing the next job

@dataclass
class Job:
    subject: Subject
    chapter: Chapter
    fp: str
    depth: int          # 0 = just read the chapter; n = fill the bank to n questions per key point


def library(root: str, term: str = "") -> list[tuple[Subject, Chapter]]:
    """Every chapter of the default term folder (the one chosen in the app's sidebar)."""
    r = Path(root)
    groups = list_groups(r)
    if not groups:
        return []
    out = []
    for s in list_subjects(r, active_group(groups, term)):
        overrides = bank.type_overrides([c.id for c in s.chapters])
        for c in s.chapters:
            d = load_cached(c)
            if d and d.ignored_because:      # e.g. a composition or comprehension worksheet
                _drop_ignored(s, c, d.ignored_because)
                continue
            _drop_other_types(s, c, chapter_types(s.name, d, overrides.get(c.id)))
            out.append((s, c))
    return out


def chapter_types(subject: str, data: ChapterData | None, override: list[str] | None = None) -> list[QType]:
    """The question types used for one PDF: the ones chosen by hand in the app, else the ones the AI chose
    when it read the PDF, else (not checked yet) all of the subject's types."""
    every = types_for(subject)
    if override is not None:
        chosen = set(override)
    elif data is not None and data.qtypes:
        chosen = set(data.qtypes)
        if data.images:            # whether a picture can be labelled is checked when the diagram is made
            chosen.add("label_diagram")
    else:
        return list(every)
    return [t for t in every if t.key in chosen] or list(every)


def types_by_chapter(subject: str, chapters: list[Chapter]) -> dict[str, list[QType]]:
    overrides = bank.type_overrides([c.id for c in chapters])
    return {c.id: chapter_types(subject, load_cached(c), overrides.get(c.id)) for c in chapters}


def _drop_other_types(s: Subject, c: Chapter, keep: list[QType]) -> None:
    """Remove a chapter's questions of types it no longer uses (the subject's list changed, the AI chose
    the PDF's types, or they were changed by hand), and let the writer fill it again with the right ones."""
    removed = bank.remove_other_types(c.id, {t.key for t in keep})
    if removed:
        with closing(bank._connect()) as con, con:
            con.execute("UPDATE chapter_status SET depth=0 WHERE chapter_id=?", (c.id,))
        log.info("%s › %s: removed %d questions of types this PDF does not use; uses: %s", s.name,
                 c.display_name, removed, ", ".join(t.label for t in keep))


def _drop_ignored(s: Subject, c: Chapter, word: str) -> None:
    """Remove questions banked before the chapter was found to be ignored (logged once)."""
    language = default_language(s.name)
    if bank.list_questions([c.id], language):
        bank.clear([c.id], language)
        log.info("Ignoring %s › %s (its heading says '%s'); removed its questions", s.name, c.display_name, word)


def next_job(items: list[tuple[Subject, Chapter]], depth: int) -> tuple[Job | None, int]:
    """The most useful thing to do next, and how many chapters are complete."""
    now = time.time()
    fps = {c.id: fingerprint(c.path) for _, c in items}
    states = chapter_states(list(fps))
    done = sum(1 for _, c in items if level(states.get(c.id), fps[c.id]) >= depth)
    by_id = {c.id: (s, c) for s, c in items}

    for cid in queued():                                   # asked for from the app
        if cid not in by_id:
            _unqueue(cid)
            continue
        if level(states.get(cid), fps[cid]) >= depth:
            _unqueue(cid)
            continue
        s, c = by_id[cid]
        return Job(s, c, fps[cid], depth), done

    def waiting(c: Chapter) -> bool:
        r = states.get(c.id)
        return bool(r and r["fp"] == fps[c.id] and r["retry_after"] > now)

    for s, c in items:                 # read everything first (and choose each PDF's question types)
        if not waiting(c):
            d = load_cached(c)
            if d is None or needs_types(d, s.name):
                return Job(s, c, fps[c.id], 0), done
    for d in range(1, depth + 1):                          # then fill the bank, a level at a time
        for s, c in items:
            if not waiting(c) and level(states.get(c.id), fps[c.id]) < d:
                return Job(s, c, fps[c.id], d), done
    return None, done


# ---------------------------------------------------------------- doing a job

def bank_types(types: list[QType]) -> list[SectionPlan]:
    return [SectionPlan(t.key, t.key, "", t.count, float(t.marks), t.lines) for t in types]


def run_job(job: Job, settings: Settings, llm: LLM, done: int, total: int) -> None:
    s, c = job.subject, job.chapter
    language = default_language(s.name)
    where = f"{s.name} › {c.display_name}"

    def progress(msg: str) -> None:
        set_state("working", f"{where}: {msg}", c.id, done, total)

    def fails() -> int:
        row = chapter_states([c.id]).get(c.id)
        return row["fails"] if row and row["fp"] == job.fp else 0

    data = load_cached(c)
    if data is None:
        progress("reading the PDF…")
        log.info("Reading %s", where)
        llm.failures = 0
        data = ingest(c, llm, progress)
        if llm.failures and fails() < 2:
            # scanned pages or the title could not be read by the AI: read it again later
            (_chapter_dir(c) / "data.json").unlink(missing_ok=True)
            raise LLMError(f"{llm.failures} AI call(s) failed while reading the PDF")
        _log_types(where, s.name, data)
    if not data.ignored_because and needs_types(data, s.name):
        progress("choosing its question types…")
        log.info("Choosing the question types of %s", where)
        data = check_types(data, s.name, llm)
        _log_types(where, s.name, data)
    if data.ignored_because:
        log.info("Ignoring %s: its heading says '%s', so no questions are made from it", where,
                 data.ignored_because)
        _mark(c.id, language, job.fp, error="", fails=0, retry_after=0)
        return
    if job.depth == 0:
        _mark(c.id, language, job.fp, error="", fails=0, retry_after=0)
        return
    removed = bank.remove_stale({c.id: job.fp}, language)
    if removed:
        log.info("%s: the PDF has changed, removed %d old questions", where, removed)
    opts = PaperOptions(subject=s.name, std=settings.std, language=language, difficulty="Medium",
                        title=s.name)
    log.info("%s: writing questions (pass %d: up to %d per key point, per type)", where, job.depth, job.depth)
    llm.failures = 0
    types = chapter_types(s.name, data, bank.type_overrides([c.id]).get(c.id))
    added = build_bank(llm, data, s.name, s.image_files(), bank_types(types), settings.bank_max_per_type, opts,
                       progress, per_point=job.depth)
    log.info("%s: added %s", where, ", ".join(f"{v} {k}" for k, v in added.items() if v) or "nothing (already full)")
    if llm.failures and fails() < 2:
        # some AI calls gave up part-way: keep what was written and top up later (accepted on the 3rd try)
        raise LLMError(f"{llm.failures} AI call(s) failed while writing questions; the rest will be "
                       "added on the next try")
    _mark(c.id, language, job.fp, depth=job.depth, error="", fails=0, retry_after=0)


def _log_types(where: str, subject: str, data: ChapterData) -> None:
    if data.ignored_because or not data.types_sig:
        return
    names = [t.label for t in chapter_types(subject, data)]
    log.info("%s: question types: %s", where, ", ".join(names) if data.qtypes else "all (the AI chose none)")
    if data.other_styles:
        log.info("%s: the PDF also has question styles that are not on the %s list: %s", where, subject,
                 "; ".join(data.other_styles))


def _fail(job: Job, err: Exception) -> None:
    language = default_language(job.subject.name)
    row = chapter_states([job.chapter.id]).get(job.chapter.id)
    fails = (row["fails"] if row and row["fp"] == job.fp else 0) + 1
    delay = RETRY_DELAYS[min(fails, len(RETRY_DELAYS)) - 1]
    _mark(job.chapter.id, language, job.fp, error=str(err)[:300], fails=fails, retry_after=time.time() + delay)
    _unqueue(job.chapter.id)
    log.warning("%s › %s failed (time %d): %s. Will try this chapter again in %d min.", job.subject.name,
                job.chapter.display_name, fails, err, delay // 60)


# ---------------------------------------------------------------- main loop

def _sleep(seconds: float, wake_on_queue: bool = False) -> None:
    """Sleep, but wake up early when the settings change or (optionally) chapters are queued."""
    mtime = SETTINGS_FILE.stat().st_mtime if SETTINGS_FILE.exists() else 0
    end = time.time() + seconds
    while time.time() < end:
        time.sleep(min(5, max(0.1, end - time.time())))
        if (SETTINGS_FILE.stat().st_mtime if SETTINGS_FILE.exists() else 0) != mtime:
            return
        if wake_on_queue and queued():
            return


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    logs.setup("writer", console=not os.environ.get("QG_WORKER_SPAWNED"))
    lock = open(LOCK_FILE, "a+")
    for _ in range(5):                    # the app may be peeking at the lock for a moment
        if _lock(lock):
            break
        time.sleep(1)
    else:
        log.info("Another background writer is already running, so this one is not needed.")
        return
    log.info("Background writer started (process %d)", os.getpid())
    set_state("starting", "Starting…")
    hub_ok = False
    status = {"done": 0, "total": 0}

    def hub_wait(msg: str) -> None:
        wait = random.randint(*HUB_WAIT)
        log.warning("%s Waiting %d min before trying again.", msg, wait // 60)
        set_state("waiting", f"{msg} Trying again at {datetime.fromtimestamp(time.time() + wait):%H:%M}.",
                  "", status["done"], status["total"])
        _sleep(wait)

    while True:
        try:
            settings = load_settings()
            if not settings.auto_build:
                if (get_state() or {}).get("state") != "paused":
                    log.info("Paused from the app")
                set_state("paused", "Paused. Turn it on again in the app's sidebar.")
                _sleep(30)
                continue
            items = library(settings.root, settings.term)
            folder = Path(settings.root) / active_group(list_groups(Path(settings.root)), settings.term)
            if str(folder) != getattr(main, "folder", None):
                main.folder = str(folder)  # type: ignore[attr-defined]
                log.info("Working on the folder %s (%d chapter PDFs)", folder, len(items))
            if not items:
                set_state("idle", f"No chapter PDFs found in {folder}")
                _sleep(IDLE_RECHECK, wake_on_queue=True)
                continue
            depth = max(1, int(settings.bank_per_point))
            job, done = next_job(items, depth)
            status.update(done=done, total=len(items))
            if job is None:
                set_state("idle", f"All {len(items)} chapters in {folder.name} are done. Checking for new or changed PDFs "
                                  f"every {IDLE_RECHECK // 60} minutes.", "", done, len(items))
                _sleep(IDLE_RECHECK, wake_on_queue=True)
                continue
            where = f"{job.subject.name} › {job.chapter.display_name}"
            llm = LLM(settings.base_url, settings.api_key, settings.model, settings.vision_model,
                      cooldown=HUB_WAIT,
                      on_wait=lambda m, w=where, c=job.chapter.id: set_state("waiting", f"{w}: {m}", c, done,
                                                                                len(items)),
                      should_stop=lambda: not load_settings().auto_build)
            if not hub_ok:
                state, msg = llm.check()
                if state != "ok":
                    hub_wait(f"The LLM hub is not ready: {msg}")
                    continue
                hub_ok = True
                log.info("Connected to the LLM hub at %s", settings.base_url)
            try:
                run_job(job, settings, llm, done, len(items))
            except LLMError as e:
                state, msg = llm.check()            # the hub, or this chapter?
                if state != "ok":
                    hub_ok = False
                    hub_wait(f"The LLM hub stopped answering: {msg}")
                    continue
                _fail(job, e)
            except Exception as e:  # noqa: BLE001  (a broken PDF must not stop the others)
                log.exception("Unexpected problem with %s", where)
                _fail(job, e)
            time.sleep(PAUSE_BETWEEN_JOBS)
        except KeyboardInterrupt:
            break
        except Exception as e:  # noqa: BLE001
            log.exception("The background writer hit a problem; it will carry on in a minute")
            set_state("error", f"Error: {e}")
            time.sleep(60)
    log.info("Background writer stopped")
    set_state("stopped", "Stopped")
    _unlock(lock)


if __name__ == "__main__":
    main()
