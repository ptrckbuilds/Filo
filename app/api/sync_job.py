"""Runs a sync in the background, so that the app never waits for Google Drive."""

import logging
from datetime import datetime, timezone
from threading import Lock, Thread

from .. import pipeline

log = logging.getLogger(__name__)


class SyncJob:
    def __init__(self):
        self._lock = Lock()  # two syncs at once would do the same work twice
        self._status = {"state": "never"}

    def status(self) -> dict:
        return dict(self._status)

    def start(self, connector, store, wait: bool = False) -> bool:
        """Returns False if a sync is already running."""
        if not self._lock.acquire(blocking=False):
            return False
        self._status = {"state": "running", "done": 0, "total": 0, "file": ""}
        if wait:
            self._run(connector, store)
        else:
            Thread(target=self._run, args=(connector, store), daemon=True).start()
        return True

    def _run(self, connector, store) -> None:
        def progress(done, total, name):
            self._status = {"state": "running", "done": done, "total": total, "file": name}

        try:
            counts = pipeline.sync(connector, store, progress)
            self._finish({"state": "finished", **counts})
        except RuntimeError as problem:  # our own errors, with a message for the user
            self._finish({"state": "failed", "detail": str(problem)})
        except Exception:
            log.exception("The sync stopped")
            self._finish({"state": "failed", "detail": "The sync stopped because of an unexpected problem."})
        finally:
            self._lock.release()

    def _finish(self, status: dict) -> None:
        self._status = status | {"at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
