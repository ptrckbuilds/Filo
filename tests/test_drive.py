"""The Google Drive connection and incremental sync, tested with a pretend Google Drive."""

import io
from threading import Event
from time import sleep

import docx
import pytest
from fastapi.testclient import TestClient

from app import pipeline
from app.api.main import app, drive, library, sync_job
from app.api.sync_job import SyncJob
from app.connectors import google_drive
from app.connectors.base import ConnectorError
from app.connectors.google_drive import FOLDER, GOOGLE_DOC, WORD, GoogleDrive
from app.embedding import encoder
from app.search import hybrid
from app.search.store import Store
from tests.test_filo import fake_encode

ROOT = "root-folder-id"


class Reply:
    def __init__(self, status=200, body=None, content=b"", text=""):
        self.status_code, self.body, self.content, self.text = status, body, content, text
        self.ok = status < 400

    def json(self):
        return self.body


class FakeDrive:
    """Answers the same web requests as Google Drive, two files per page."""

    def __init__(self):
        self.items, self.data, self.problems, self.downloads = {}, {}, [], []

    def add(self, id, name, data=b"", parent=ROOT, mime="text/plain"):
        self.items[id] = {"id": id, "name": name, "mimeType": mime, "parent": parent,
                          "modifiedTime": f"t{len(data)}"}
        if mime not in (FOLDER, GOOGLE_DOC):
            self.items[id]["md5Checksum"] = str(hash(data))
        self.data[id] = data

    def get(self, url, params, timeout):
        if self.problems:
            return self.problems.pop(0)
        if url == google_drive.API:
            assert "trashed = false" in params["q"]
            parent = params["q"].split("'")[1]
            inside = [i for i in self.items.values() if i["parent"] == parent]
            start = int(params.get("pageToken", 0))
            body = {"files": inside[start:start + 2]}
            if start + 2 < len(inside):
                body["nextPageToken"] = str(start + 2)
            return Reply(body=body)
        id = url.removeprefix(google_drive.API + "/").split("/")[0]
        if url.endswith("/export"):
            assert self.items[id]["mimeType"] == GOOGLE_DOC and params["mimeType"] == WORD
        elif params.get("alt") != "media":
            return Reply(body=self.items[id])
        else:
            assert self.items[id]["mimeType"] != GOOGLE_DOC  # the real Drive refuses this
        self.downloads.append(id)
        return Reply(content=self.data[id])


def word_file(text):
    document, data = docx.Document(), io.BytesIO()
    document.add_paragraph(text)
    document.save(data)
    return data.getvalue()


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr(encoder, "_encode", fake_encode)
    monkeypatch.setattr(google_drive.time, "sleep", lambda seconds: None)
    drive = FakeDrive()
    drive.add("hr", "HR", mime=FOLDER)
    drive.add("old", "Archive", mime=FOLDER)
    drive.add("refund", "Refund.txt", b"Refund window is 14 days.")
    drive.add("sop", "Security.txt", b"SOP-1: Report a lost laptop.")
    drive.add("copy", "Copy.txt", b"SOP-1: Report a lost laptop.", parent="old")
    drive.add("leave", "Leave_Policy", word_file("Interns get 6 leaves."), parent="hr", mime=GOOGLE_DOC)
    return drive


@pytest.fixture
def sync(fake, tmp_path):
    store = Store(str(tmp_path / "library.db"))

    def run():
        fake.downloads.clear()
        counts = pipeline.sync(GoogleDrive("", ROOT, session=fake), store)
        return counts, {d["doc_id"]: d for d in store.documents()}

    run.store = store
    return run


def test_first_sync_reads_all_folders_and_google_docs(sync):
    counts, documents = sync()
    assert counts["added"] == 4
    assert documents["leave"]["status"] == "ready" and documents["leave"]["folder"] == "HR"
    assert documents["copy"]["status"] == "duplicate"
    assert documents["refund"]["source"] == "gdrive"


def test_second_sync_downloads_nothing(sync, fake):
    sync()
    counts, _ = sync()
    assert counts["unchanged"] == 4 and fake.downloads == []


def test_edited_file_is_read_again(sync, fake):
    sync()
    fake.add("refund", "Refund.txt", b"Refund window is now 10 days.")
    counts, _ = sync()
    assert counts["updated"] == 1 and fake.downloads == ["refund"]
    texts = [c["text"] for c in hybrid.search(sync.store, "refund window")[0]]
    assert "Refund window is now 10 days." in texts and "Refund window is 14 days." not in texts


def test_renamed_file_keeps_its_chunks(sync, fake):
    sync()
    fake.items["sop"]["name"] = "SOP-SEC-014.txt"
    counts, documents = sync()
    assert counts["renamed"] == 1 and fake.downloads == []
    assert hybrid.search(sync.store, "lost laptop")[0][0]["file_name"] == "SOP-SEC-014.txt"
    assert documents["copy"]["note"] == "Same text as SOP-SEC-014.txt."
    assert sync.store.by_words(["sop-sec-014"], 5, sync.store.allowed_chunks())


def test_deleted_file_is_forgotten(sync, fake):
    sync()
    del fake.items["leave"]
    counts, documents = sync()
    assert counts["removed"] == 1 and "leave" not in documents
    assert sync.store.by_words(["interns"], 5, sync.store.allowed_chunks()) == []


def test_copy_takes_over_when_the_original_is_deleted(sync, fake):
    sync()
    del fake.items["sop"]
    _, documents = sync()
    assert documents["copy"]["status"] == "ready" and documents["copy"]["chunks"] == 1


def test_moving_a_file_to_restricted_removes_its_text(sync, fake):
    sync()
    fake.add("secret", "Restricted", mime=FOLDER)
    fake.items["refund"]["parent"] = "secret"
    _, documents = sync()
    assert documents["refund"]["status"] == "skipped" and documents["refund"]["chunks"] == 0


def test_failed_listing_changes_nothing(sync, fake):
    sync()
    fake.problems = [Reply(404)]
    with pytest.raises(ConnectorError, match="Share the folder"):
        sync()
    assert len(sync.store.documents()) == 4


def test_short_problem_is_tried_again(sync, fake):
    fake.problems = [Reply(503), Reply(429)]
    assert sync()[0]["added"] == 4


def test_sync_api_runs_in_the_background(fake, tmp_path):
    store, job = Store(str(tmp_path / "library.db")), SyncJob()
    app.dependency_overrides = {library: lambda: store, sync_job: lambda: job,
                                drive: lambda: GoogleDrive("", ROOT, session=fake)}
    client = TestClient(app)
    try:
        assert client.get("/sync-status").json() == {"state": "never"}
        reading, go_on = Event(), Event()
        original = fake.get

        def slow(*args, **kwargs):
            reading.set()
            go_on.wait(5)
            return original(*args, **kwargs)

        fake.get = slow
        started = client.post("/sync-drive")
        assert started.status_code == 202 and started.json()["state"] == "running"
        assert reading.wait(5)
        assert client.post("/sync-drive").status_code == 409
        go_on.set()
        for _ in range(100):
            if client.get("/sync-status").json()["state"] != "running":
                break
            sleep(0.05)
        assert client.get("/sync-status").json()["added"] == 4

        assert client.post("/sync-drive?wait=true").json()["unchanged"] == 4
        fake.problems = [Reply(404)]
        failed = client.post("/sync-drive?wait=true").json()
        assert failed["state"] == "failed" and "Share the folder" in failed["detail"]
    finally:
        app.dependency_overrides = {}


def test_folder_link_is_accepted():
    link = "https://drive.google.com/drive/folders/1AbC_d-EfGhIjK?usp=sharing"
    assert google_drive.folder_id_from(link) == "1AbC_d-EfGhIjK"


def test_missing_key_file_is_explained():
    with pytest.raises(ConnectorError, match="key file was not found"):
        GoogleDrive("no/such/file.json", ROOT)
