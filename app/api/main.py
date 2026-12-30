"""The web server. Start it with: uvicorn app.api.main:app"""

from functools import lru_cache
from threading import Lock

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .. import pipeline
from ..answering.answer import answer_question
from ..answering.llm import LLMError
from ..config import settings
from ..connectors.base import ConnectorError
from ..connectors.google_drive import GoogleDrive
from ..embedding.encoder import EmbeddingError
from ..search.store import Store

app = FastAPI(title=settings.APP_NAME)


@lru_cache(maxsize=1)
def library() -> Store:
    return Store()


def drive() -> GoogleDrive:
    return GoogleDrive(settings.GOOGLE_KEY_FILE, settings.DRIVE_FOLDER)


@app.exception_handler(ConnectorError)
def drive_problem(_: Request, problem: ConnectorError):
    return JSONResponse({"detail": str(problem)}, status_code=502)


@app.exception_handler(LLMError)
@app.exception_handler(EmbeddingError)
def model_problem(_: Request, problem: RuntimeError):
    return JSONResponse({"detail": str(problem)}, status_code=503)


class Ask(BaseModel):
    query: str = Field(min_length=2, max_length=500, pattern=r"\S",
                       examples=["What is our refund policy?"])


syncing = Lock()  # two syncs at once would do the same work twice


@app.post("/sync-drive")
def sync_drive(store: Store = Depends(library), connector: GoogleDrive = Depends(drive)):
    """Read what is new or changed in the Google Drive folder."""
    if not syncing.acquire(blocking=False):
        raise HTTPException(409, "A sync is already running.")
    try:
        return pipeline.sync(connector, store) | {"files": documents(store)}
    finally:
        syncing.release()


@app.post("/ask")
def ask(body: Ask, store: Store = Depends(library)):
    return answer_question(store, body.query.strip())


@app.get("/documents")
def documents(store: Store = Depends(library)):
    """Every file with its status, so a skipped file is never a surprise."""
    hidden = {"text_hash", "archived", "fingerprint"}
    return [{k: v for k, v in d.items() if k not in hidden} for d in store.documents()]
