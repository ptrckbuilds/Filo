"""Files -> library. Reads every file, and never lets one bad file stop the rest."""

import hashlib
import logging

from .config import settings
from .connectors.base import RemoteFile
from .embedding import encoder
from .processing import chunker, clean, parsers
from .search.store import Store, embed_text

log = logging.getLogger(__name__)


def _in_folder(file: RemoteFile, names: str) -> bool:
    special = {name.strip().lower() for name in names.split(",")}
    return any(part.lower() in special for part in file.folder.split("/"))


def _text_hash(chunks: list[dict]) -> str:
    text = "\n".join(c["title"] + c["section"] + c["text"] for c in chunks)
    return hashlib.sha256(text.lower().encode()).hexdigest()


def build(connector, store: Store) -> list[dict]:
    """Read all files again and return the status of each one."""
    files = connector.list_files()
    # Current files first, so that of two identical files the archived one is the copy.
    files.sort(key=lambda f: (_in_folder(f, settings.ARCHIVE_FOLDERS), f.folder, f.name))
    first_with_text = {}

    for file in files:
        archived = _in_folder(file, settings.ARCHIVE_FOLDERS)
        if _in_folder(file, settings.RESTRICTED_FOLDERS):
            store.save_document(file, "skipped", "In a restricted folder, so it was not read.")
            continue
        try:
            blocks, notes = clean.clean(parsers.parse(file.name, connector.download(file)))
            chunks = chunker.chunk(blocks)
            if not chunks:
                raise parsers.CannotRead("No readable text was found.")
        except parsers.CannotRead as problem:
            store.save_document(file, "skipped", str(problem), archived)
            continue
        except Exception:
            log.exception("Could not read %s", file.name)
            store.save_document(file, "failed", "Unexpected problem while reading the file.", archived)
            continue

        text_hash = _text_hash(chunks)
        if text_hash in first_with_text:
            store.save_document(file, "duplicate", f"Same text as {first_with_text[text_hash]}.",
                                archived, text_hash)
            continue
        vectors = encoder.encode_passages(chunks[0]["title"], [embed_text(file.name, c) for c in chunks])
        store.save_document(file, "ready", " ".join(notes), archived, text_hash, chunks, vectors)
        first_with_text[text_hash] = file.name

    listed = {file.doc_id for file in files}
    for document in store.documents():
        if document["doc_id"] not in listed:
            store.delete_document(document["doc_id"])
    return store.documents()
