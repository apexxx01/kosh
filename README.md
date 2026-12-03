# Kosh

**Google for your own files. Private, offline, and it shows its work.**

Kosh searches a folder of notes, emails and documents. Type a word or phrase and it ranks the files that talk about it most, shows the best matching passage with every match highlighted, and explains exactly why each file ranked where it did. Messy folders don't break it: empty files, unreadable files, wrong encodings, named pipes and symlink loops are all reported in a Health Report instead of crashing the app.

Pure Python standard library: no installs, no internet, nothing leaves your computer.

## Quick start

Needs Python 3.9 or newer (macOS already has it: run `python3 --version`).

```bash
git clone https://github.com/apexxx01/kosh.git
cd kosh
python3 -m venv .venv && source .venv/bin/activate
pip install .                     # gives you the `kosh` command (no dependencies to download)
kosh serve                        # opens the app on the bundled demo notes
kosh serve ~/Documents/notes      # ...or on your own folder
```

Rather not install anything? From the cloned folder: `PYTHONPATH=src python3 -m kosh serve`

The app opens at http://127.0.0.1:8765 (if that port is busy it picks the next free one). Press `?` in the app for keyboard shortcuts.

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

- **Reading**: every file goes through a safe reader (never opens pipes, caps size, sniffs disguised binaries, decodes UTF-8 / UTF-16 / Windows-1252). Extractors turn `.txt .md .eml .mbox .docx .html` (and 30 more text formats) into searchable text.
- **Indexing**: words are normalised (Unicode, case, accents, light stemming so *searching* finds *search*) and stored with their positions.
- **Ranking**: BM25. Rare words count more, repeats count less and less, long files don't win just by being long. Words in the file name or title count double; files containing all your words, close together or as an exact phrase, get a bonus. Every result has a "Why this rank?" receipt showing the arithmetic.
- **Previews**: the densest window of your words, trimmed to whole words, with line numbers.
- **Plugins**: sources, extractors, rankers and stores live in registries, so a new file format or ranking model is one decorated function.

## Tests

```bash
python3 -m unittest discover -s tests
```
