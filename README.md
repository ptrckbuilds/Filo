# Filo: ask questions about your company files

Filo reads a folder of company files and answers questions from them. Every answer names the
files it came from. If the answer is not in the files, Filo says so.

The AI models are free and run on your own computer, so the files are not sent to an AI company.

## Demo

[![Demo: Filo reads the files, answers questions with sources, and notices a changed file](docs/filo-demo.gif)](docs/filo-demo.mp4)

Click the picture to open the [video](docs/filo-demo.mp4), which you can pause. The answers are real.
It was recorded on a slow test computer with a local copy of the sample files, and the waiting time is
shortened. On a MacBook with 16 GB of memory, an answer took about 5 seconds.

## Run it

You need Python 3.12 or newer and [Ollama](https://ollama.com/download).

```bash
ollama pull gemma3:4b
ollama pull embeddinggemma

python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env               # then fill it in, see below
uvicorn app.api.main:app
```

### Connect Google Drive

1. In [Google Cloud](https://console.cloud.google.com), create a project and switch on the Google Drive API.
2. Create a service account, then a JSON key for it. Save the key as `secrets/google-key.json`.
3. In Google Drive, share your folder with the service account's email address as **Viewer**.
4. Put the folder's link in `.env`.

The key and `.env` are in `.gitignore`, so they are never uploaded. Filo can only read, and it sees
only what is shared with the service account.

Now open http://127.0.0.1:8000, press **Sync Google Drive** and ask a question. Pick a folder on the
left to search only inside it.

To try Filo without Google Drive: `python -m scripts.build_library path/to/your/folder`

The same from the command line (http://127.0.0.1:8000/docs lists every option):

```bash
curl -X POST "http://127.0.0.1:8000/sync-drive?wait=true"
curl -H "Content-Type: application/json" \
     -d '{"query": "What is our refund policy?"}' http://127.0.0.1:8000/ask
```

### Or run it with Docker

Install [Docker Desktop](https://www.docker.com/products/docker-desktop/), open Ollama, pull the two
models, and fill in `.env` and the key as above. Then:

```bash
docker compose up --build
```

Open http://127.0.0.1:8000. The library stays when the container is stopped. The AI models keep
running in Ollama outside Docker, because Docker on a Mac cannot use the graphics chip.

On Linux, Ollama must also accept connections from Docker: start it with `OLLAMA_HOST=0.0.0.0`, and
make sure that a firewall keeps other computers away from port 11434.

## Architecture

```mermaid
flowchart LR
    F["Files"] --> P["Read and clean"] --> C["Cut into chunks"] --> E["Embed"] --> L[("Library")]
    Q["Question"] --> S["Search by meaning<br/>and by exact words"]
    L --> S --> M["Chat model answers<br/>from the best chunks"] --> K["Check numbers,<br/>pick sources"] --> A["Answer"]
```

| Folder | Job |
| --- | --- |
| `app/connectors/` | Lists and downloads files from Google Drive, or from a normal folder |
| `app/processing/` | Reads PDF, Word, text and scanned files, cleans the text, cuts it into chunks |
| `app/embedding/` | Turns text into vectors, in batches |
| `app/search/` | Stores everything in SQLite, searches with FAISS and with exact words |
| `app/answering/` | Asks the chat model, checks the reply, finds the sources |
| `app/api/` | The web server, and the sync that runs in the background |
| `app/pipeline.py` | Runs the steps from file to library |
| `static/` | The web page |

## Choices and reasons

| Choice | Reason |
| --- | --- |
| A short document stays whole. A long one is cut at its headings, up to 140 words | A policy keeps its conditions together, and a handbook section stays about one topic |
| Every table row is stored with its column names | "6400" alone means nothing. "Grade: G7, Tier 2; Hotel (INR): 6400" does |
| Only the best matching rows of a long table go to the chat model | A small model easily reads the row above or below the right one |
| Search by meaning (FAISS) and by exact words (BM25) | Meaning finds "lost laptop". Exact words find codes such as SOP-SEC-014 |
| The chat model fills in a form: evidence, found, answer | It must look at the files before it answers, and the program gets a clear yes or no |
| An answer with a number that is in no chunk is refused | An invented number is worse than no answer |

## Incremental sync

`POST /sync-drive` compares the folder with the library, and does only the work that is needed.

| Change in Google Drive | What Filo does |
| --- | --- |
| Nothing | Downloads nothing |
| File edited | Reads it again and replaces its old chunks |
| File renamed or moved | Updates the name. The chunks and vectors stay |
| File deleted or in the trash | Removes it from the library |
| Google cannot be reached | Changes nothing, and explains the problem |

A file is recognised by its Google id, which stays the same when it is renamed. An edit is noticed by
its checksum, or by the time of the last change for Google Docs, which have no checksum.

## Speed

- **Background sync.** `POST /sync-drive` answers at once and the work goes on in the background, so
  questions can be asked during a sync.
- **Saved answers.** A question that was asked before gets its saved answer at once. When any file is
  added, edited, renamed or removed, all saved answers are dropped, so an old answer is never shown
  for a changed file.
- **Filters first.** `folder` and `file_type` limit the files before the search, not after it, so a
  good match in the chosen folder cannot be pushed out by other folders.

## API

| Endpoint | Send | Get back |
| --- | --- | --- |
| `POST /sync-drive` | nothing, or `?wait=true` to wait until it is finished | the same as `/sync-status` |
| `GET /sync-status` | nothing | `state` (never, running, finished, failed). While running, how many files are done. At the end, how many were added, updated, renamed, unchanged and removed |
| `POST /ask` | `{"query": "..."}`, and if you like `"folder": "HR"` or `"file_type": "pdf"` | `answer`, `sources` (file names), `passages` (the text used) and `cached` |
| `GET /documents` | nothing | every file and its status |

Errors: 422 for an empty or too long question, 409 if a sync is already running, 503 if
the AI model is not available. 502 if the key file or the folder link is missing or
wrong. Other Google Drive problems are reported by `/sync-status`.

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

## Results

| Test | Questions | Right |
| --- | --- | --- |
| `questions.json`: the sample questions that came with the data | 11 | 11 |
| `extra_questions.json`: harder ones, used while improving Filo | 18 | 18 |
| `unseen_questions.json`: written later, also used for the last fixes | 16 | 15 |

Known mistakes:

- "What are the payment terms with Ganga Transport?" There is no such file. Filo should refuse, but
  it gives the terms of Kaveri Logistics (it names that company in the answer).
- "I got a gift worth INR 1,500. Must I declare it?" The rule starts above INR 2,000. Filo said
  no in the last run, but refused to answer in an earlier one.

A question passes when the key facts are in the answer and the right file is named. All sets were
used to improve Filo, so real questions may do a little worse.

## Sample questions and answers

| Question | Filo's answer | Source |
| --- | --- | --- |
| What is our refund policy? | Our refund policy allows customers to request a refund within 14 days of delivery, provided the items are unused and in their original packaging. Approved refunds are paid within 7 working days, and there is no restocking fee. Perishable goods and gift cards are not refundable. | Refund_Policy.pdf |
| What are our company policies on compliance? | Our company policies on compliance include declaring gifts over INR 2,000 within 5 working days, retaining customer invoices for 8 years and CCTV footage for 30 days, reporting suspected violations, and completing annual compliance training by 30 June. | Compliance_Policy.docx |
| How many earned leaves does an intern get? | An intern gets 6 earned leaves. | Leave_Policy.docx |
| What is the hotel limit for grade G7 in a Tier 2 city? | The hotel limit for grade G7 in a Tier 2 city is INR 6400. | Travel_Expense_Policy.pdf |
| What should I do if I lose my laptop? | Report the lost or stolen laptop to the IT helpdesk within 2 hours. IT will then lock the account and remotely wipe the device. Also, file a police report within 24 hours for theft, and if the incident is severity 1, escalate it to the CISO immediately. | IT_Security_SOP.txt |
| What does SOP-SEC-014 cover? | SOP-SEC-014 covers reporting a lost or stolen laptop, remotely locking and wiping the device, password requirements of at least 14 characters with mandatory MFA, filing a police report within 24 hours, and escalating incident severity 1 to the CISO immediately. | IT_Security_SOP.txt |
| What is the annual learning budget? | The annual learning budget is INR 25,000 per employee, unused amounts lapse on 31 March. | Employee_Handbook.pdf |
| What are the payment terms with Kaveri Logistics? | The payment terms with Kaveri Logistics are 45 days from invoice date. | Vendor_Agreement_Scanned.pdf |
| When are supplier deliveries? | Supplier deliveries arrive every Tuesday and Friday. | Supplier_Email.txt |
| What is the CEO's salary? | This is not covered in the documents I can see. | none |
| What is our stock option policy? | This is not covered in the documents I can see. | none |

## Known limits

- The chat model is small, so it can still confuse two similar things. The source is shown so that
  an answer can be checked.
- The rule that finds orders to the AI only knows common wordings.
- A folder counts as restricted by its name. Filo does not check who is asking.
- The embedding model and the chat model together used about 5 GB of memory in testing.
