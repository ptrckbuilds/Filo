"""Settings. Every value can be overridden by an environment variable with the same name."""

import os
from dataclasses import dataclass, fields

from dotenv import load_dotenv

load_dotenv()  # reads the .env file, if there is one


@dataclass(frozen=True)
class Settings:
    APP_NAME: str = "Filo"

    # Google Drive
    DRIVE_FOLDER: str = ""  # the folder's link
    GOOGLE_KEY_FILE: str = "secrets/google-key.json"

    # models
    OLLAMA_URL: str = "http://localhost:11434"
    EMBED_MODEL: str = "embeddinggemma"
    PASSAGE_FORMAT: str = "title: {title} | text: {text}"  # the wording this model was trained on
    QUESTION_FORMAT: str = "task: search result | query: {text}"
    LLM_MODEL: str = "gemma3:4b"

    # chunking, in words
    CHUNK_WORDS: int = 140
    OVERLAP_WORDS: int = 30

    # search
    TOP_K: int = 4
    MIN_SIMILARITY: float = 0.28  # best passage below this: the answer is not in the files
    MAX_GAP: float = 0.15  # passages this much weaker than the best one are dropped

    # folders with a special meaning, separated by commas
    RESTRICTED_FOLDERS: str = "restricted"  # never read
    ARCHIVE_FOLDERS: str = "archive"  # used only when someone asks about old versions

    DB_PATH: str = "data/library.db"


settings = Settings(
    **{f.name: type(f.default)(os.environ[f.name]) for f in fields(Settings) if f.name in os.environ}
)
