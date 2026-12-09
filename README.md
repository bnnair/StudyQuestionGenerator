# Question Paper Generator

A Streamlit web app that turns chapter PDFs into **printable question papers** that students answer on
the same sheet, with a separate **answer key**.

A background writer reads every chapter PDF in the default term folder and fills a **question bank**. Making a paper
then takes a second: pick chapters, tick question types, print.

- **Question types per subject**, following the styles in each subject's own worksheets, smart sheets,
  recaps and answer keys (see the table below). Every subject page lists only its own types, and custom
  sections such as *Write the opposites* can be added to any paper.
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
while the app is up. It looks at the folder again before every job, and every minute once it has finished,
so a PDF pasted into the folder is noticed within a minute or so (no restart needed). New PDFs are read
before anything else. The writer knows a PDF by its file size and modified time: if a PDF changes, that
chapter's old questions are dropped and it is done again. A PDF that can't be read is
retried later, with growing delays, without holding up the others.

If the AI doesn't answer after 3 tries, the writer waits 5–10 minutes and then tries again. It keeps
doing this until the hub answers, so a hub outage leaves no gaps in the bank. The sidebar shows the
countdown. In the app itself, where someone is waiting, a failing AI call gives up after 3 tries and
shows the error.

## Question types per subject

Taken from the question styles in each subject's PDFs. The subject is recognised by its folder name; a folder
with any other name gets the general list. **Bold** types are ticked by default.

| Subject (folder names) | Question types |
|---|---|
| Maths (`Math`, `Maths`, `Mathematics`) | **Mental maths** (½ mark), **MCQ**, **fill in the blanks**, match, **write as directed** (number names, expanded form, Roman numerals, factors…), **solve with working**, round off and estimate, **word problems** |
| Science | **MCQ**, **fill in the blanks**, **true/false**, match, **name the following**, **give reasons**, **differentiate**, **label the diagram**, think and answer, **answer the questions**, answer in detail, define |
| SST (`SST`, `Social Studies`, `Social Science`) | **MCQ**, **fill in the blanks**, **true/false**, match, **name the following**, explain the terms, **state the difference**, **label the picture / map**, think and answer (HOTS), **answer the questions**, answer in detail, give reasons |
| Computers | **MCQ**, **fill in the blanks**, true/false, **keyboard shortcuts**, **answer in one or two lines**, define, answer with steps / lists, differentiate, label the picture |
| English | **Read the extract and answer**, **MCQ** and **fill in the blanks** on the lesson, **answer the questions**, **message of the lesson**, character trait, **word meanings**, opposites, **grammar MCQ**, **grammar fill in the blanks** |
| Hindi | **सही उत्तर चुनिए**, **रिक्त स्थान**, **प्रश्नों के उत्तर**, पढ़कर उत्तर लिखिए, **पर्यायवाची**, **विलोम**, **वचन**, लिंग, **व्याकरण** (MCQ), शब्दार्थ, मुहावरे (अर्थ और वाक्य), पाठ से सीख |
| Marathi | **योग्य पर्याय**, **रिकाम्या जागी**, **प्रश्नांची उत्तरे**, उतारा, **समानार्थी**, **विरुद्धार्थी**, **लिंग**, **वचन**, **व्याकरण** (सर्वनाम, विशेषण, क्रियापद, क्रियाविशेषण), काळ बदला, म्हण, शब्दसमूहाबद्दल एक शब्द, इंग्रजी शब्दांचे मराठी अर्थ, शिकवण |

Maths answer keys show the working; Hindi and Marathi sections are printed with the school's own headings.
The lists live in `qgapp/qtypes.py`.

**Each PDF gets only the types that suit it.** When a PDF is read, the AI is shown the subject's list and
chooses the types the PDF uses or suits (a grammar worksheet gets the grammar types, a story gets questions
on the story and its words, a sheet of sums gets sums). The writer banks only those. PDFs read before this
existed are checked once in the background.

- The chapter table's **Question types** column shows how many types each PDF uses (✋ = chosen by hand).
- To change them, select one chapter and open **More options → Question types for this PDF**. Saving
  removes the questions of types you took out and writes the ones you added; **Use the AI's choice** undoes it.
- When making a paper, the sections the selected chapters use are ticked.
- If the AI finds a question style in a PDF that is not on the subject's list, it is noted in the writer's log
  and on the subject page. New types are added to `qgapp/qtypes.py` by hand, since each needs its own print
  layout.

When a subject's list or a PDF's types change, the writer removes the questions of types no longer used and
writes the new ones.

## Library layout

```
Std-4/                      ← root folder (changeable in Settings)
  FirstHalf/                ← optional term level; the one chosen in the sidebar is the default folder
    Science/                ← subject folder
      Plants.pdf            ← one PDF per chapter; the file name is the chapter name
      images/               ← optional extra diagrams for "Label the diagram"
    Hindi/
      ...
```

Subject folders can also sit directly under the root, with no term level.

**Ignored PDFs.** A PDF is not used when its file name, its title or the first lines of its first page
contain *composition* or *comprehension*. A matching file name means the PDF is never read. Otherwise the
heading is checked once the PDF has been read: no questions are made from it, any it already had are
removed, and the subject page lists it under *Not used*. The words are in `IGNORE_WORDS` in
`qgapp/library.py`.

**Default term folder.** The *Term / folder* chosen in the sidebar is saved as the default. The background
writer works only on that term's chapters. Choose another term and the writer switches to it within a
few seconds. Every banked question is stored with its term, and papers, counts and the bank browser
only use questions of the default term. Questions written for other terms stay in the bank, ready for
when you switch back.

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
- Settings, cache, question bank and log files are kept in the `qg-data` volume. The logs are in
  `/data/logs`.
- Saved papers appear in `./output`.

### On Windows without Docker

```bat
run_app.bat
```

This creates `.venv` with Python 3.12 the first time, then starts the writer and the app on
http://localhost:5701. Closing the window stops both. Log files are written to `logs/`.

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
| **Sidebar → 📜 Logs** | What the background writer and the app have been doing, newest first and refreshed every 5 seconds. You can search, show only warnings and errors, or download the files. |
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

## Logs

There are two plain-text log files in `logs/` (`/data/logs` in Docker):

| File | What it records |
|---|---|
| `writer.log` | The background writer: chapters read, questions added per type, AI failures and waits, chapters that failed and when they will be retried. |
| `app.log` | The web app: papers made (from the bank or the AI), PDFs saved, sections rewritten, bank deletions, settings changes (the API key is never logged), errors. |

Each line reads like this:

```
2026-12-08 21:40:29 | INFO    | writer    | Science › Plants: added 16 mcq, 16 fill_blank, 8 differentiate
2026-12-08 21:57:34 | WARNING | AI        | The AI did not answer after 3 tries (timed out). Waiting 7 min 12 s before trying again (pause 1).
```

The files rotate at 2 MB, keeping 3 old copies. `writer-startup.log` only records crashes that happen
before logging has started.

## Settings

Change these in the app (sidebar → ⚙️ Settings). They are saved to `settings.json` in the data folder.
Some can also be set as environment variables.

| Setting | Env var | Default |
|---|---|---|
| Root folder | `QG_ROOT` | `D:\WisdomWorldSchool\Aardra\Std-4` (`/library/Std-4` in Docker) |
| Default term folder (sidebar) | `QG_TERM` | the first term folder |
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
  qtypes.py           question types (general and maths) and their JSON formats
  generator.py        key points, question writing, coverage, bank building, papers from the bank
  bank.py             SQLite question bank and the writer's progress tables
  worker.py           background writer (python -m qgapp.worker)
  logs.py             log files (logs/app.log, logs/writer.log) and reading them for the Logs page
  render.py           paper and answer key as printable A4 HTML
  pdf.py              HTML → PDF with headless Chrome or Edge
Dockerfile, docker-compose.yml, run_app.bat
```

Only `app.py`, `qgapp/`, `requirements.txt` and `.streamlit/` go into the Docker image.

## Troubleshooting

- **The writer says "Waiting for the LLM hub".** Check that the hub container is running and that the
  key is set in `.env` or Settings. If the `auto` model hangs, use `auto:fast`.
- **The writer is "Not running".** Press ▶️ *Start it* in the sidebar. The app also restarts it
  automatically, within 30 seconds of a page view.
- **A chapter shows ❌.** The message gives the reason. The chapter is retried after 10 minutes, then 30,
  then 1 hour, then every 4 hours. Use ⏩ to retry it now.
- **Logs:** use the 📜 Logs page, or run `docker exec questiongenerator tail -f /data/logs/writer.log`
  (`logs\writer.log` locally).

## Secrets

`.env`, `settings.json` and `models/data/secrets.yaml` hold keys. They are git-ignored and kept out of
the Docker image by `.dockerignore`.
