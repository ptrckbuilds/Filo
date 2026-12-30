"""The library: every file, its chunks and their vectors, in one SQLite database file.

documents   one row per file, including files that were skipped and why
chunks      the passages, each with its vector
chunk_words the same passages, indexed for searching by exact words (SQLite FTS5)
answers     answers already given, emptied whenever any file changes
"""

import json
import os
import sqlite3

import faiss
import numpy as np

from ..config import settings

LAYOUT = 2  # raise this when the tables change: old libraries are then emptied and synced again

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    doc_id TEXT PRIMARY KEY, file_name TEXT, folder TEXT, source TEXT, modified TEXT,
    status TEXT, note TEXT, archived INTEGER, text_hash TEXT, fingerprint TEXT,
    file_type TEXT
);
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY, doc_id TEXT, title TEXT, section TEXT, pages TEXT,
    text TEXT, vector BLOB
);
CREATE INDEX IF NOT EXISTS chunks_doc ON chunks(doc_id);
CREATE VIRTUAL TABLE IF NOT EXISTS chunk_words USING fts5(words, tokenize='porter unicode61');
CREATE TABLE IF NOT EXISTS answers (question TEXT PRIMARY KEY, result TEXT);
CREATE TABLE IF NOT EXISTS state (name TEXT PRIMARY KEY, value INTEGER);
INSERT OR IGNORE INTO state VALUES ('version', 0);
"""


def embed_text(file_name: str, chunk: dict) -> str:
    """The file name and headings give a short passage its topic."""
    name = file_name.rsplit(".", 1)[0].replace("_", " ")
    parts = [name, chunk["title"], chunk["section"], chunk["text"]]
    return ". ".join(part for part in parts if part)


class Store:
    def __init__(self, path: str = None):
        path = path or settings.DB_PATH
        if os.path.dirname(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
        self.path = path
        self._index, self._index_version = None, -1  # the FAISS index and the version it was built for
        with self._connect() as db:
            if db.execute("PRAGMA user_version").fetchone()[0] != LAYOUT:
                for table in ("documents", "chunks", "chunk_words", "answers", "state"):
                    db.execute(f"DROP TABLE IF EXISTS {table}")
                db.execute(f"PRAGMA user_version = {LAYOUT}")
            db.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        return db

    # ---------- writing ----------

    def _changed(self, db) -> None:
        """Call in every change: old answers and the old FAISS index may now be wrong."""
        db.execute("DELETE FROM answers")
        db.execute("UPDATE state SET value = value + 1 WHERE name = 'version'")

    def save_document(self, file, status: str, note: str = "", archived: bool = False,
                      text_hash: str = "", fingerprint: str = "", chunks: list[dict] = (), vectors=()) -> None:
        """Replace everything known about one file, in one step."""
        with self._connect() as db:
            self._delete(db, file.doc_id)
            self._changed(db)
            db.execute(
                "INSERT INTO documents VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (file.doc_id, file.name, file.folder, file.source, file.modified,
                 status, note, int(archived), text_hash, fingerprint, file.file_type),
            )
            for chunk, vector in zip(chunks, vectors, strict=True):
                row = db.execute(
                    "INSERT INTO chunks (doc_id, title, section, pages, text, vector) "
                    "VALUES (?,?,?,?,?,?)",
                    (file.doc_id, chunk["title"], chunk["section"], json.dumps(chunk["pages"]),
                     chunk["text"], np.asarray(vector, dtype="float32").tobytes()),
                )
                db.execute("INSERT INTO chunk_words (rowid, words) VALUES (?,?)",
                           (row.lastrowid, embed_text(file.name, chunk)))

    def rename_document(self, file) -> None:
        """The content is the same, so the chunks and vectors stay. Only the labels change."""
        with self._connect() as db:
            db.execute("UPDATE documents SET file_name = ?, folder = ?, modified = ? "
                       "WHERE doc_id = ?", (file.name, file.folder, file.modified, file.doc_id))
            for row in db.execute("SELECT * FROM chunks WHERE doc_id = ?", (file.doc_id,)).fetchall():
                db.execute("UPDATE chunk_words SET words = ? WHERE rowid = ?",
                           (embed_text(file.name, dict(row)), row["id"]))
            self._changed(db)

    def set_note(self, doc_id: str, note: str) -> None:
        with self._connect() as db:
            db.execute("UPDATE documents SET note = ? WHERE doc_id = ?", (note, doc_id))

    def delete_document(self, doc_id: str) -> None:
        with self._connect() as db:
            self._delete(db, doc_id)
            self._changed(db)

    @staticmethod
    def _delete(db, doc_id: str) -> None:
        db.execute("DELETE FROM chunk_words WHERE rowid IN "
                   "(SELECT id FROM chunks WHERE doc_id = ?)", (doc_id,))
        db.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
        db.execute("DELETE FROM documents WHERE doc_id = ?", (doc_id,))

    # ---------- saved answers ----------

    def version(self) -> int:
        """Goes up with every change in the library."""
        with self._connect() as db:
            return db.execute("SELECT value FROM state WHERE name = 'version'").fetchone()[0]

    def saved_answer(self, key: str) -> dict | None:
        with self._connect() as db:
            row = db.execute("SELECT result FROM answers WHERE question = ?", (key,)).fetchone()
        return json.loads(row["result"]) if row else None

    def save_answer(self, key: str, result: dict, version: int) -> None:
        """Saved only if no file changed while the answer was being written."""
        with self._connect() as db:
            db.execute("INSERT OR REPLACE INTO answers SELECT ?, ? FROM state "
                       "WHERE name = 'version' AND value = ?", (key, json.dumps(result), version))

    # ---------- reading ----------

    def documents(self) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT d.*, (SELECT COUNT(*) FROM chunks c WHERE c.doc_id = d.doc_id) AS chunks "
                "FROM documents d ORDER BY folder, file_name").fetchall()
        return [dict(row) for row in rows]

    def allowed_chunks(self, folder: str = "", file_type: str = "", archived: bool = False) -> set[int]:
        """The chunks a question may use. Filtering comes before the search, so that a good
        match is not pushed out of the results by files the person did not ask about."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT c.id, d.folder FROM chunks c JOIN documents d USING (doc_id) "
                "WHERE (? OR NOT d.archived) AND (? = '' OR d.file_type = ?)",
                (archived, file_type, file_type)).fetchall()
        inside = folder.strip("/").lower()
        return {row["id"] for row in rows
                if not inside or (row["folder"].lower() + "/").startswith(inside + "/")}

    def by_meaning(self, vector: np.ndarray, count: int, allowed: set[int]) -> list[tuple[int, float]]:
        """Closest allowed chunks by vector. Returns (chunk id, similarity)."""
        index = self._current_index()
        if index.ntotal == 0 or not allowed:
            return []
        chosen = faiss.IDSelectorBatch(np.array(sorted(allowed), dtype="int64"))
        scores, ids = index.search(vector.reshape(1, -1).astype("float32"), min(count, index.ntotal),
                                   params=faiss.SearchParameters(sel=chosen))
        return [(int(i), float(s)) for i, s in zip(ids[0], scores[0]) if i >= 0]

    def _current_index(self):
        version = self.version()
        if self._index is None or self._index_version != version:
            with self._connect() as db:
                rows = db.execute("SELECT id, vector FROM chunks").fetchall()
            size = len(rows[0]["vector"]) // 4 if rows else 1
            index = faiss.IndexIDMap2(faiss.IndexFlatIP(size))
            if rows:
                vectors = np.stack([np.frombuffer(r["vector"], dtype="float32") for r in rows])
                index.add_with_ids(vectors, np.array([r["id"] for r in rows], dtype="int64"))
            self._index, self._index_version = index, version
        return self._index

    def by_words(self, terms: list[str], count: int, allowed: set[int]) -> list[int]:
        """Best allowed chunks by exact words (BM25). Rare words such as "G7" count the most."""
        if not terms:
            return []
        query = " OR ".join('"' + term.replace('"', "") + '"' for term in terms)
        with self._connect() as db:
            rows = db.execute("SELECT rowid FROM chunk_words WHERE chunk_words MATCH ? "
                              "ORDER BY bm25(chunk_words)", (query,)).fetchall()
        return [row["rowid"] for row in rows if row["rowid"] in allowed][:count]

    def chunks(self, ids: list[int]) -> dict[int, dict]:
        marks = ",".join("?" * len(ids))
        with self._connect() as db:
            rows = db.execute(
                "SELECT c.id, c.title, c.section, c.pages, c.text, d.doc_id, d.file_name, "
                "d.folder, d.source, d.archived FROM chunks c JOIN documents d USING (doc_id) "
                f"WHERE c.id IN ({marks})", ids).fetchall()
        return {row["id"]: {**dict(row), "pages": json.loads(row["pages"])} for row in rows}
