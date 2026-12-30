"""The web server. Start it with: uvicorn app.api.main:app"""

from functools import lru_cache
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ..answering.answer import answer_question
from ..answering.llm import LLMError
from ..config import settings
from ..connectors.base import ConnectorError
from ..connectors.google_drive import GoogleDrive
from ..embedding.encoder import EmbeddingError
from ..search.store import Store
from .sync_job import SyncJob

STATIC = Path(__file__).parents[2] / "static"

app = FastAPI(title=settings.APP_NAME)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@lru_cache(maxsize=1)
def library() -> Store:
    return Store()


@lru_cache(maxsize=1)
def sync_job() -> SyncJob:
    return SyncJob()


def drive() -> GoogleDrive:
    return GoogleDrive(settings.GOOGLE_KEY_FILE, settings.DRIVE_FOLDER)


@app.exception_handler(ConnectorError)
def drive_problem(_: Request, problem: ConnectorError):
    return JSONResponse({"detail": str(problem)}, status_code=502)


@app.exception_handler(LLMError)
@app.exception_handler(EmbeddingError)
def model_problem(_: Request, problem: RuntimeError):
    return JSONResponse({"detail": str(problem)}, status_code=503)


@app.get("/", include_in_schema=False)
def page():
    return FileResponse(STATIC / "index.html")


@app.post("/sync-drive", status_code=202)
def sync_drive(wait: bool = False, store: Store = Depends(library),
               connector: GoogleDrive = Depends(drive), job: SyncJob = Depends(sync_job)):
    """Start reading what is new or changed in the Google Drive folder.

    Answers at once, and the work goes on in the background. Follow it with GET /sync-status,
    or send wait=true to get the answer when the work is finished.
    """
    if not job.start(connector, store, wait):
        raise HTTPException(409, "A sync is already running.")
    return job.status()


@app.get("/sync-status")
def sync_status(job: SyncJob = Depends(sync_job)):
    return job.status()


class Ask(BaseModel):
    query: str = Field(min_length=2, max_length=500, pattern=r"\S",
                       examples=["What is our refund policy?"])
    folder: str = Field("", max_length=300, description="Only files in this folder, such as HR")
    file_type: str = Field("", pattern="^(pdf|docx|txt|md)?$",
                           description="Only this type. Google Docs count as docx")


@app.post("/ask")
def ask(body: Ask, store: Store = Depends(library)):
    return answer_question(store, body.query.strip(), body.folder, body.file_type)


@app.get("/documents")
def documents(store: Store = Depends(library)):
    """Every file with its status, so a skipped file is never a surprise."""
    hidden = {"text_hash", "archived", "fingerprint"}
    return [{k: v for k, v in d.items() if k not in hidden} for d in store.documents()]
