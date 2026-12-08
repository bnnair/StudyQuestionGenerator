"""HTML -> PDF using the Edge or Chrome already installed on Windows (headless print).
Chromium shapes Devanagari text correctly, which ReportLab does not."""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# Chrome first: on some machines headless Edge exits without writing the PDF.
CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def browsers() -> list[str]:
    found = [c for c in CANDIDATES if Path(c).exists()]
    for name in ("chrome", "chromium", "chromium-browser", "google-chrome", "msedge"):
        if (p := shutil.which(name)) and p not in found:
            found.append(p)
    return found


def find_browser() -> str | None:
    b = browsers()
    return b[0] if b else None


def html_to_pdf(html: str, out_pdf: Path) -> Path:
    found = browsers()
    if not found:
        raise RuntimeError("Chrome or Edge is needed to make PDFs. Download the HTML and print it instead.")
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    errors = []
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "paper.html"
        src.write_text(html, encoding="utf-8")
        for i, browser in enumerate(found):
            tmp_pdf = Path(tmp) / f"paper{i}.pdf"
            cmd = [browser, "--headless=new", "--disable-gpu", "--no-first-run", "--no-pdf-header-footer",
                   f"--user-data-dir={Path(tmp) / f'profile{i}'}", f"--print-to-pdf={tmp_pdf}", src.as_uri()]
            if sys.platform.startswith("linux"):  # inside Docker: no sandbox, small /dev/shm
                cmd[1:1] = ["--no-sandbox", "--disable-dev-shm-usage"]
            r = subprocess.run(cmd, capture_output=True, timeout=120)
            if tmp_pdf.exists() and tmp_pdf.stat().st_size > 0:
                shutil.copyfile(tmp_pdf, out_pdf)
                return out_pdf
            errors.append(f"{Path(browser).name}: {r.stderr.decode(errors='ignore')[-200:] or 'no PDF written'}")
    raise RuntimeError("PDF conversion failed. " + " | ".join(errors))
