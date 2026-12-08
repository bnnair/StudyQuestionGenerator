"""Human-readable log files, one per process, shown in the app's Logs page.

    logs/app.log       the web app (papers made, AI calls from the app, errors)
    logs/writer.log    the background question writer

Each line:  2026-12-08 21:40:29 | INFO  | writer | Reading Science › Plants
Files rotate at 2 MB (3 old files kept).
"""
from __future__ import annotations

import logging
import re
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .settings import DATA_DIR

LOG_DIR = DATA_DIR / "logs"
FILES = {"writer": LOG_DIR / "writer.log", "app": LOG_DIR / "app.log"}
SEP = " | "

# logger name -> short area shown in the log
AREAS = {"qg.worker": "writer", "qgapp.worker": "writer", "qgapp.llm": "AI", "qgapp.generator": "questions",
         "qgapp.ingest": "reader", "qg.app": "app", "qgapp.bank": "bank", "qgapp.pdf": "pdf"}
NOISY = ("httpx", "httpx2", "httpcore", "httpcore2", "openai", "urllib3", "PIL", "watchdog")


class _Format(logging.Formatter):
    def __init__(self) -> None:
        super().__init__("%(asctime)s" + SEP + "%(levelname)-7s" + SEP + "%(area)-9s" + SEP + "%(message)s",
                         datefmt="%Y-%m-%d %H:%M:%S")

    def format(self, record: logging.LogRecord) -> str:
        record.area = AREAS.get(record.name, record.name.split(".")[-1])
        return super().format(record)


def setup(process: str, console: bool = True) -> Path:
    """Send this process's log messages to logs/<process>.log (safe to call on every Streamlit rerun)."""
    path = FILES[process]
    root = logging.getLogger()
    if any(getattr(h, "_qg", None) == process for h in root.handlers):
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = RotatingFileHandler(path, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(_Format())
    fh._qg = process  # type: ignore[attr-defined]
    root.addHandler(fh)
    if console:
        ch = logging.StreamHandler(sys.stdout)
        ch.setFormatter(_Format())
        ch._qg = process  # type: ignore[attr-defined]
        root.addHandler(ch)
    root.setLevel(logging.INFO)
    for name in NOISY:
        logging.getLogger(name).setLevel(logging.WARNING)
    return path


# ---------------------------------------------------------------- reading (for the Logs page)

_LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) \| (\w+)\s* \| (.*?)\s* \| (.*)$")


def read(process: str, max_lines: int = 500) -> list[dict]:
    """The newest entries first: {"time", "level", "area", "message"}. Tracebacks stay with their entry."""
    path = FILES[process]
    if not path.exists():
        return []
    with open(path, "rb") as f:                      # read only the end of big files
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - max_lines * 400))
        text = f.read().decode("utf-8", errors="replace")
    entries: list[dict] = []
    for line in text.splitlines():
        m = _LINE.match(line)
        if m:
            entries.append({"time": m[1], "level": m[2], "area": m[3], "message": m[4]})
        elif entries and line.strip():
            entries[-1]["message"] += "\n" + line
    return entries[::-1][:max_lines]
