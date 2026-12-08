# Question Paper Generator

A Streamlit web app that turns chapter PDFs into **printable question papers** that students answer on
the same sheet, with a separate **answer key**.

A background writer reads every chapter PDF in the library and fills a **question bank**. Making a paper
then takes a second: pick chapters, tick question types, print.

- **Question types:** multiple choice, fill in the blanks, true/false, one-word answers, match the
  following, differentiate between, label the diagram, short and long answers, plus custom sections such
  as *Write the opposites*.
- **Whole-chapter coverage:** the AI lists every key point in a chapter, and a paper can be made with
  one question for each point.
- **Diagrams:** pictures are taken from the PDFs (and from an `images` folder). The printed labels are
  hidden, and numbered leader lines and a word bank are added.
- **Languages:** English, Hindi and Marathi. Devanagari prints correctly.
- **Output:** A4 PDFs (question paper and answer key) or HTML.

## How it works

```
Library folder ──► background writer (qgapp/worker.py) ──► question bank (SQLite) ──► paper ──► PDF
  PDFs per            reads each PDF, lists key points,      thousands of questions     picked in
  subject             writes every question type             with key-point tags        a second
                            │
                            ▼
                 LLM hub (OpenAI-compatible, e.g. FreeLLMAPI)
```

1. **Read.** Each chapter's text and pictures are extracted once with PyMuPDF. Scanned pages are read by
   the vision model. The results are cached.
2. **Fill the bank.** For every chapter, the writer lists the key points and then writes questions of
   every type, spread over those points. It works in passes so that every chapter becomes usable
   quickly:
   - Pass 1: about one question per key point per type, for all chapters.
   - Pass 2 onwards: more per key point, up to the limits in Settings.
3. **Make a paper.** Questions are picked at random, least-used first, spread across key points and
   chapters. **New AI questions** can also write a fresh paper on demand.

The writer starts when the app starts, picks up where it stopped after a restart, and keeps running
while the app is up. When it has finished, it checks the folders every 5 minutes for new PDFs. If a PDF
changes, that chapter's old questions are dropped and it is done again. A PDF that can't be read is
retried later, with growing delays, without holding up the others.

## Library layout

```
Std-4/                      ← root folder (changeable in Settings)
  Term1/                    ← optional term level
    Science/                ← subject folder
      Plants.pdf            ← one PDF per chapter; the file name is the chapter name
      images/               ← optional extra diagrams for "Label the diagram"
    Hindi/
      ...
```

Subject folders can also sit directly under the root, with no term level.

## Running

### With Docker (recommended)

You need the LLM hub running in Docker on the network `freellmapi-main_default`.

```bash
cp .env.example .env          # set FREELLMAPI_KEY and LIBRARY_DIR
docker compose up -d --build
```

- Open http://localhost:5701, or http://papers.localhost through the separate
  [localproxy](../../localproxy).
- The library is mounted read-only at `/library`.
- Settings, cache, question bank and the writer's log are kept in the `qg-data` volume, at
  `/data/worker.log`.
- Saved papers appear in `./output`.

### On Windows without Docker

```bat
run_app.bat
```

This creates `.venv` with Python 3.12 the first time, then starts the writer and the app on
http://localhost:5701. Closing the window stops both. The writer's log is `worker.log`.

PDF export uses Chrome or Edge in headless mode. Without either, download the HTML and print it from a
browser.

## Using the app

| Where | What |
|---|---|
| **Sidebar → Background question writer** | What it is working on now, how many chapters are complete, and a switch to pause it. |
| **Home page** | A card per subject showing how many chapters have questions. |
| **Subject page → chapter table** | Each chapter's status (see below), number of questions and key points tested. Select chapters to make a paper. |
| **Sections table** | Tick question types, how many of each and the marks. Turn on *Cover the whole chapter* to get one question per key point. |
| **More options** | New AI questions instead of the bank, difficulty and extra instructions, diagram options, ⏩ *write these chapters next*, ♻️ *delete and rewrite*, browse or delete banked questions. |
| **Paper** | PDF and answer-key downloads, *Save to output folder*, 🎲 *pick different questions*, 🔁 *rewrite a section*, and editing the questions as JSON. |

**Chapter status:**

| Status | Meaning |
|---|---|
| 🕓 | Waiting to be read, or read with questions still to come. |
| ⏳ | Being worked on now. |
| 🟢 | Ready to use, with more questions coming. |
| ✅ | Complete. |
| 🔄 | The PDF changed; the chapter will be redone. |
| ❌ | Failed; it will be retried, and the message shows why. |

The writer works in each subject's default language: Hindi and Marathi subjects in that language, the
rest in English. For another language, use *New AI questions*.

## Settings

Change these in the app (sidebar → ⚙️ Settings). They are saved to `settings.json` in the data folder.
Some can also be set as environment variables.

| Setting | Env var | Default |
|---|---|---|
| Root folder | `QG_ROOT` | `D:\WisdomWorldSchool\Aardra\Std-4` (`/library/Std-4` in Docker) |
| LLM hub URL | `QG_BASE_URL` | `http://localhost:3001/v1` (`http://freellmapi:3001/v1` in Docker) |
| Hub API key | `FREELLMAPI_KEY` | — |
| Text model / vision model | `QG_MODEL`, `QG_VISION_MODEL` | `auto` (`auto:fast` in Docker) |
| School name on the paper | `QG_SCHOOL_NAME` | — |
| Questions per key point, per type | — | 3 |
| Maximum questions per type, per chapter | — | 40 (long answers 10, differentiate 8, diagrams 3) |
| Data folder | `QG_DATA_DIR` | the project folder (`/data` in Docker) |
| Output folder | `QG_OUTPUT_DIR` | `<data>/output` |

## Project layout

```
app.py                Streamlit UI
qgapp/
  settings.py         settings and data folders
  library.py          finds terms, subjects and chapter PDFs
  ingest.py           PDF text and picture extraction, OCR of scanned pages, picture captions
  llm.py              OpenAI-compatible client for the hub (retries, JSON parsing)
  qtypes.py           question types and their JSON formats
  generator.py        key points, question writing, coverage, bank building, papers from the bank
  bank.py             SQLite question bank and the writer's progress tables
  worker.py           background writer (python -m qgapp.worker)
  render.py           paper and answer key as printable A4 HTML
  pdf.py              HTML → PDF with headless Chrome or Edge
Dockerfile, docker-compose.yml, run_app.bat
```

Only `app.py`, `qgapp/`, `requirements.txt` and `.streamlit/` go into the Docker image. `main.py`,
`temp.py`, `services/` and `utils/` are an earlier prototype that the app doesn't use.

## Troubleshooting

- **The writer says "Waiting for the LLM hub".** Check that the hub container is running and that the
  key is set in `.env` or Settings. If the `auto` model hangs, use `auto:fast`.
- **The writer is "Not running".** Press ▶️ *Start it* in the sidebar. The app also restarts it
  automatically, within 30 seconds of a page view.
- **A chapter shows ❌.** The message gives the reason. The chapter is retried after 10 minutes, then 30,
  then 1 hour, then every 4 hours. Use ⏩ to retry it now.
- **Writer log:** `docker exec questiongenerator tail -f /data/worker.log`, or `worker.log` locally.

## Secrets

`.env`, `settings.json` and `models/data/secrets.yaml` hold keys. They are git-ignored and kept out of
the Docker image by `.dockerignore`.
