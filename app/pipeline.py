"""Files -> library. Only what changed is processed, and one bad file never stops the rest."""

import hashlib
import logging
from collections import Counter

from .config import settings
from .connectors.base import ConnectorError, RemoteFile
from .embedding import encoder
from .processing import chunker, clean, parsers
from .search.store import Store, embed_text

log = logging.getLogger(__name__)


def _in_folder(file: RemoteFile, names: str) -> bool:
    special = {name.strip().lower() for name in names.split(",")}
    return any(part.lower() in special for part in file.folder.split("/"))


def _fingerprint(file: RemoteFile) -> str:
    """Changes when the content changes, or when our own settings make old chunks outdated."""
    parts = (file.fingerprint, file.file_type,
             _in_folder(file, settings.ARCHIVE_FOLDERS), _in_folder(file, settings.RESTRICTED_FOLDERS),
             settings.EMBED_MODEL, settings.CHUNK_WORDS, settings.OVERLAP_WORDS)
    return "|".join(map(str, parts))


def _text_hash(chunks: list[dict]) -> str:
    text = "\n".join(c["title"] + c["section"] + c["text"] for c in chunks)
    return hashlib.sha256(text.lower().encode()).hexdigest()


def sync(connector, store: Store, progress=lambda done, total, name: None) -> dict:
    """Make the library match the files. Returns how many files were added, updated and so on.

    progress is called before each file, so that a page can show how far the work is.
    """
    files = connector.list_files()  # if this fails, nothing in the library is touched
    # Current files first, so that of two identical files the archived one is the copy.
    files.sort(key=lambda f: (_in_folder(f, settings.ARCHIVE_FOLDERS), f.folder, f.name))
    known = {d["doc_id"]: d for d in store.documents()}
    counts = Counter(added=0, updated=0, renamed=0, unchanged=0, removed=0)

    for doc_id in known.keys() - {f.doc_id for f in files}:
        store.delete_document(doc_id)
        counts["removed"] += 1

    owner_of_text = {}  # text hash -> name of the file that holds its chunks
    for number, file in enumerate(files):
        progress(number, len(files), file.name)
        old = known.get(file.doc_id)
        same = old and old["fingerprint"] == _fingerprint(file) and old["status"] != "failed"
        text_hash = old["text_hash"] if old else ""
        if same and (old["status"] == "skipped"
                     or (old["status"] == "ready") == (text_hash not in owner_of_text)):
            moved = (old["file_name"], old["folder"]) != (file.name, file.folder)
            if moved:
                store.rename_document(file)
            if old["status"] == "ready":
                owner_of_text[text_hash] = file.name
            elif old["status"] == "duplicate":
                store.set_note(file.doc_id, f"Same text as {owner_of_text[text_hash]}.")
            counts["renamed" if moved else "unchanged"] += 1
            continue
        _process(file, connector, store, owner_of_text)
        counts["updated" if old else "added"] += 1
    return dict(counts)


def _process(file: RemoteFile, connector, store: Store, owner_of_text: dict) -> None:
    archived = _in_folder(file, settings.ARCHIVE_FOLDERS)
    known = {"archived": archived, "fingerprint": _fingerprint(file)}
    if _in_folder(file, settings.RESTRICTED_FOLDERS):
        store.save_document(file, "skipped", "In a restricted folder, so it was not read.", **known)
        return
    try:
        blocks, notes = clean.clean(parsers.parse(file.file_type, connector.download(file)))
        chunks = chunker.chunk(blocks)
        if not chunks:
            raise parsers.CannotRead("No readable text was found.")
    except parsers.CannotRead as problem:
        store.save_document(file, "skipped", str(problem), **known)
        return
    except Exception as problem:
        log.exception("Could not read %s", file.name)
        note = str(problem) if isinstance(problem, ConnectorError) else "Unexpected problem while reading."
        # An answer from an outdated file would be wrong, so its old text is removed too.
        store.save_document(file, "failed", f"{note} It is tried again at the next sync.", **known)
        return

    text_hash = _text_hash(chunks)
    if text_hash in owner_of_text:
        store.save_document(file, "duplicate", f"Same text as {owner_of_text[text_hash]}.",
                            text_hash=text_hash, **known)
        return
    vectors = encoder.encode_passages(chunks[0]["title"], [embed_text(file.name, c) for c in chunks])
    store.save_document(file, "ready", " ".join(notes), text_hash=text_hash,
                        chunks=chunks, vectors=vectors, **known)
    owner_of_text[text_hash] = file.name
