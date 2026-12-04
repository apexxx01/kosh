# Kosh

**Google for your own files. Private, offline, and it shows its work.**

Kosh searches a folder of notes, emails and documents. Type a word or phrase and it ranks the files that talk about it most, shows the best matching passage with every match highlighted, and explains exactly why each file ranked where it did. Messy folders don't break it: empty files, unreadable files, wrong encodings, named pipes and symlink loops are all reported in a Health Report instead of crashing the app.

Pure Python standard library: no installs, no internet, nothing leaves your computer.

## Quick start

Needs Python 3.9 or newer (macOS already has it: run `python3 --version`). Nothing to download.

**Fastest, no install** (from the project folder):

```bash
PYTHONPATH=src python3 -m kosh serve          # the bundled demo notes
PYTHONPATH=src python3 -m kosh serve ~/notes  # ...or your own folder
```

**Or install the `kosh` command** (in a virtual environment, as macOS's Homebrew Python requires):

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install .
kosh serve
```

You should see `Kosh is running at http://127.0.0.1:8765/` and a browser tab with a search box over a student's semester folder (if 8765 is busy it picks the next free port). Type `recursion`, click **Why this rank?** on the first result, press `?` for shortcuts, and `Ctrl+C` in the terminal to stop. Your files are only ever read, never changed.

## Try it in 60 seconds

The bundled demo is a fictional student's messy semester folder (notes, a 52-email mailbox, Word docs, saved web pages) at `src/kosh/demo/semester`.

```bash
kosh search src/kosh/demo/semester recursion --why   # ranked results + the score receipt
kosh search src/kosh/demo/semester recurion          # typo: auto-corrected
kosh chaos ./chaos_folder                            # build a folder of nasty files...
kosh doctor ./chaos_folder                           # ...and see the Health Report instead of a crash
```

In the app: click the folder chip (or press `F`) and choose **Chaos folder** to do the same thing visually, or paste the path of any folder on your computer.

Query syntax: `"exact phrase"`, `-exclude`, `invoice OR bill`, `recur*`, `type:email`, `in:lectures`, `filename:budget`, `after:2024-09-01`.

## How it works

`Source → Extractor → Tokenizer → Positional index → Query parser → Ranker (BM25) → Snippets → UI / CLI / JSON API`

- **Reading**: every file goes through a safe reader (never opens pipes, caps size, sniffs disguised binaries, decodes UTF-8 / UTF-16 / Windows-1252). Extractors turn `.txt .md .eml .mbox .docx .xlsx .pptx .html .pdf` (and 30 more text formats) into searchable text, all with the standard library.
- **Indexing**: words are normalised (Unicode, case, accents, light stemming so *searching* finds *search*) and stored with their positions.
- **Ranking**: BM25 (the same family of formula as Elasticsearch and Lucene). Rare words count more, repeats count less and less, long files don't win just by being long. Words in the file name or title get extra weight; files containing all your words, close together or as an exact phrase, get a bonus. Every result has a "Why this rank?" receipt showing the arithmetic.
- **Measured relevance**: `PYTHONPATH=src python3 -m kosh.relevance` runs a hand-judged set of queries over the demo folder and reports how often the expected file comes first. It's our own test set, used as a regression guard; the number is in `receipts.json`.
- **Previews**: the densest window of your words, trimmed to whole words, with line numbers.
- **Related files** (press `R` on a result): takes the file's 16 most distinctive words (by the same BM25 weight), runs them as a weighted query over every other file, and keeps files that share at least two of them. Each result says which words it shares. Deterministic, no AI, about a millisecond on the demo folder.
- **Folder X-ray** (the home screen): the words that best split the folder into topics (in several files but not most, and repeated inside the files that use them), each one click from a search, plus the newest files.
- **The night sky** (the default look; `T` switches to a plain light or dark look): every star behind the page is a real word from the folder's index, and typing lights up the words you ask about. The home page scrolls through a topic constellation (topics joined when they share files), the six steps of a search with this folder's numbers, and proof charts read from `receipts.json`. `Cmd/Ctrl+K` opens a command palette with every action, topic and file; the search box suggests words from the folder's own vocabulary with document counts.
- **First-run tour**: six short slides on first open, built from the open folder's own data (a real search, its real receipt, real related files, real health counts). The **Tour** button brings it back.
- **Plug-ins**: sources, file extractors, rankers and index stores are looked up by name in registries. Add one without touching the engine:

  ```bash
  kosh serve ~/notes --plugin examples/plugins/rtf_extractor.py   # adds Rich Text (.rtf) files
  kosh search ~/notes "client memo" --plugin examples/plugins/bm25_strict.py --ranker bm25_strict
  ```

  A plug-in is a normal Python file, so it runs with your permissions; it is only loaded when you name it.
- **PDF**: built in, standard library only (`src/kosh/ext_pdf.py`): compressed streams and object streams, page order, embedded-font Unicode maps, tables. Tested on PDFs from Chrome's Save as PDF and macOS Print to PDF. Password-protected and scanned (image-only) PDFs are listed in the Health Report with the reason, never silently ignored; reading scans needs OCR, which is on the roadmap. If the optional `pypdf` package is installed (`pip install ".[pdf]"`), it is used as a second opinion when the built-in reader finds no text.
- **Scale**: `kosh bench` generates synthetic notes and measures indexing, search latency and memory; results go to `receipts.json`. The index is held in memory (peak memory while indexing 50,000 short notes was about 1.2 GB), so a disk-backed store is the next step for bigger folders.

## Tests

```bash
python3 -m unittest discover -s tests
```
