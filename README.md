# Filo: ask questions about your company files

Filo reads a folder of company files and answers questions from them. Every answer names the
files it came from. If the answer is not in the files, Filo says so.

The AI models are free and run on your own computer, so the files are not sent to an AI company.

> **Work in progress.** Reading files, search and `POST /ask` work, using a normal folder.
> The Google Drive connection and `POST /sync-drive` come next.

## Run it

You need Python 3.12 or newer and [Ollama](https://ollama.com/download).

```bash
ollama pull gemma3:4b
ollama pull embeddinggemma

python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python -m scripts.build_library path/to/your/folder
uvicorn app.api.main:app
```

Open http://127.0.0.1:8000/docs to try it in the browser, or use the command line:

```bash
curl -H "Content-Type: application/json" \
     -d '{"query": "What is our refund policy?"}' http://127.0.0.1:8000/ask
```

## Architecture

```mermaid
flowchart LR
    F["Files"] --> P["Read and clean"] --> C["Cut into chunks"] --> E["Embed"] --> L[("Library")]
    Q["Question"] --> S["Search by meaning<br/>and by exact words"]
    L --> S --> M["Chat model answers<br/>from the best chunks"] --> K["Check numbers,<br/>pick sources"] --> A["Answer"]
```

| Folder | Job |
| --- | --- |
| `app/connectors/` | Lists and downloads files. A normal folder now, Google Drive next |
| `app/processing/` | Reads PDF, Word, text and scanned files, cleans the text, cuts it into chunks |
| `app/embedding/` | Turns text into vectors, in batches |
| `app/search/` | Stores everything in SQLite, searches with FAISS and with exact words |
| `app/answering/` | Asks the chat model, checks the reply, finds the sources |
| `app/api/` | The web server |
| `app/pipeline.py` | Runs the steps from file to library |

## Choices and reasons

| Choice | Reason |
| --- | --- |
| A short document stays whole. A long one is cut at its headings, up to 140 words | A policy keeps its conditions together, and a handbook section stays about one topic |
| Every table row is stored with its column names | "6400" alone means nothing. "Grade: G7, Tier 2; Hotel (INR): 6400" does |
| Only the best matching rows of a long table go to the chat model | A small model easily reads the row above or below the right one |
| Search by meaning (FAISS) and by exact words (BM25) | Meaning finds "lost laptop". Exact words find codes such as SOP-SEC-014 |
| The chat model fills in a form: evidence, found, answer | It must look at the files before it answers, and the program gets a clear yes or no |
| An answer with a number that is in no chunk is refused | An invented number is worse than no answer |

## Special files

| Situation | What Filo does |
| --- | --- |
| Password, damaged, empty or unsupported file | Skips it, records the reason, reads the rest |
| Scanned PDF | Reads the words from the picture (OCR) |
| Two files with the same text | Stores the text once |
| `Archive` folder | Used only when the question asks about an old version |
| `Restricted` folder | Never read |
| Text that gives orders to the AI | The line is removed and noted |

`GET /documents` shows the status of every file.

## Tests

```bash
python -m pytest                                      # fast, needs no AI model
python -m scripts.evaluate                            # the 11 sample questions
python -m scripts.evaluate tests/extra_questions.json
python -m scripts.evaluate tests/unseen_questions.json
```
