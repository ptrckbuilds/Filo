"""The web server. Start it with: uvicorn app.api.main:app"""

from functools import lru_cache

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ..answering.answer import answer_question
from ..answering.llm import LLMError
from ..config import settings
from ..embedding.encoder import EmbeddingError
from ..search.store import Store

app = FastAPI(title=settings.APP_NAME)


@lru_cache(maxsize=1)
def library() -> Store:
    return Store()


@app.exception_handler(LLMError)
@app.exception_handler(EmbeddingError)
def model_problem(_: Request, problem: RuntimeError):
    return JSONResponse({"detail": str(problem)}, status_code=503)


class Ask(BaseModel):
    query: str = Field(min_length=2, max_length=500, pattern=r"\S",
                       examples=["What is our refund policy?"])


@app.post("/ask")
def ask(body: Ask, store: Store = Depends(library)):
    return answer_question(store, body.query.strip())


@app.get("/documents")
def documents(store: Store = Depends(library)):
    """Every file with its status, so a skipped file is never a surprise."""
    hidden = {"text_hash", "archived"}
    return [{k: v for k, v in d.items() if k not in hidden} for d in store.documents()]
