"""App settings, stored in settings.json next to app.py and editable from the UI."""
from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
# In Docker these point at mounted volumes (see Dockerfile / docker-compose.yml).
DATA_DIR = Path(os.environ.get("QG_DATA_DIR", APP_DIR))
SETTINGS_FILE = DATA_DIR / "settings.json"
CACHE_DIR = DATA_DIR / "cache"
OUTPUT_DIR = Path(os.environ.get("QG_OUTPUT_DIR", DATA_DIR / "output"))


def _env(name: str, default: str) -> str:
    return os.environ.get(name) or default


@dataclass
class Settings:
    root: str = field(default_factory=lambda: _env("QG_ROOT", r"D:\WisdomWorldSchool\Aardra\Std-4"))
    base_url: str = field(default_factory=lambda: _env("QG_BASE_URL", "http://localhost:3001/v1"))
    api_key: str = ""          # optional: the hub's unified key, if the hub asks for one
    model: str = field(default_factory=lambda: _env("QG_MODEL", "auto"))  # "auto" lets the hub route
    vision_model: str = field(default_factory=lambda: _env("QG_VISION_MODEL", "auto"))
    school_name: str = field(default_factory=lambda: _env("QG_SCHOOL_NAME", ""))
    term: str = field(default_factory=lambda: _env("QG_TERM", ""))  # default term folder; "" = the first
    # background writer (qgapp/worker.py)
    auto_build: bool = True        # keep reading chapters and filling the question bank
    bank_per_point: int = 3        # aim for this many questions per key point, per question type
    bank_max_per_type: int = 40    # ...but at most this many per type, per chapter

    def save(self) -> None:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    @property
    def std(self) -> str:
        """Class number guessed from the root folder name, e.g. 'Std-4' -> '4'."""
        m = re.search(r"(?:std|class|grade)[\s._-]*(\d{1,2})", self.root, re.I)
        return m.group(1) if m else ""


def load_settings() -> Settings:
    s = Settings()
    if SETTINGS_FILE.exists():
        try:
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            for k, v in data.items():
                if hasattr(s, k):
                    setattr(s, k, v)
        except (OSError, ValueError):
            pass
    if not s.api_key:
        s.api_key = os.environ.get("FREELLMAPI_KEY", "")
    return s
