"""Reads one Google Drive folder, with a service account (a robot Google account).

The robot sees only what is shared with its email address, and may only read.
"""

import re
import time

import requests
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import AuthorizedSession
from google.oauth2 import service_account

from .base import ConnectorError, RemoteFile, type_from_name

API = "https://www.googleapis.com/drive/v3/files"
READ_ONLY = ["https://www.googleapis.com/auth/drive.readonly"]
FOLDER = "application/vnd.google-apps.folder"
GOOGLE_DOC = "application/vnd.google-apps.document"
WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
TYPES = {"application/pdf": "pdf", WORD: "docx", GOOGLE_DOC: "docx", "text/plain": "txt"}
FIELDS = "nextPageToken, files(id, name, mimeType, modifiedTime, md5Checksum)"
TRIES = 4


def folder_id_from(link_or_id: str) -> str:
    """Accepts the folder's link from the browser, or only its id."""
    found = re.search(r"/folders/([\w-]+)", link_or_id)
    return found.group(1) if found else link_or_id.strip()


class GoogleDrive:
    def __init__(self, key_file: str, folder: str, session=None):
        self.folder_id = folder_id_from(folder)
        if not re.fullmatch(r"[\w-]{10,}", self.folder_id):
            raise ConnectorError("Set DRIVE_FOLDER in the .env file to the link of your Drive folder.")
        if session is None:
            try:
                credentials = service_account.Credentials.from_service_account_file(
                    key_file, scopes=READ_ONLY)
            except OSError:
                raise ConnectorError(f"The Google key file is missing or cannot be read: {key_file}")
            except ValueError:
                raise ConnectorError(f"This is not a service account key file: {key_file}")
            session = AuthorizedSession(credentials)
        self.session = session

    def list_files(self) -> list[RemoteFile]:
        """Every file in the folder and its subfolders. Files in the trash are left out."""
        files, waiting, visited = [], [(self.folder_id, "")], set()
        while waiting:
            folder_id, path = waiting.pop()
            if folder_id in visited:
                continue
            visited.add(folder_id)
            for item in self._children(folder_id):
                if item["mimeType"] == FOLDER:
                    waiting.append((item["id"], f"{path}/{item['name']}".strip("/")))
                    continue
                files.append(RemoteFile(
                    doc_id=item["id"],
                    name=item["name"],
                    folder=path,
                    file_type=TYPES.get(item["mimeType"]) or type_from_name(item["name"]),
                    source="gdrive",
                    modified=item["modifiedTime"],
                    # Google Docs have no checksum, so their time of last change is used.
                    fingerprint=item.get("md5Checksum") or item["modifiedTime"],
                ))
        return files

    def download(self, file: RemoteFile) -> bytes:
        details = self._get(f"{API}/{file.doc_id}", fields="mimeType").json()
        if details["mimeType"] == GOOGLE_DOC:  # has no file to download, so ask for a Word copy
            return self._get(f"{API}/{file.doc_id}/export", mimeType=WORD).content
        return self._get(f"{API}/{file.doc_id}", alt="media").content

    def _children(self, folder_id: str):
        page = None
        while True:
            answer = self._get(API, q=f"'{folder_id}' in parents and trashed = false",
                               fields=FIELDS, pageSize=1000, pageToken=page,
                               includeItemsFromAllDrives="true").json()
            yield from answer.get("files", [])
            page = answer.get("nextPageToken")
            if not page:
                return

    def _get(self, url: str, **params) -> requests.Response:
        params = {k: v for k, v in params.items() if v is not None} | {"supportsAllDrives": "true"}
        for attempt in range(1, TRIES + 1):
            try:
                answer = self.session.get(url, params=params, timeout=60)
            except GoogleAuthError as error:
                raise ConnectorError("Google did not accept the key file. Make a new key.") from error
            except requests.RequestException as error:
                if attempt == TRIES:
                    raise ConnectorError("Google Drive cannot be reached. Check the internet.") from error
            else:
                if answer.ok:
                    return answer
                too_fast = answer.status_code == 429 or "ateLimitExceeded" in answer.text
                if not (too_fast or answer.status_code >= 500) or attempt == TRIES:
                    raise ConnectorError(self._explain(answer))
            time.sleep(2 ** (attempt - 1))  # wait 1, 2, then 4 seconds

    @staticmethod
    def _explain(answer) -> str:
        if "accessNotConfigured" in answer.text or "SERVICE_DISABLED" in answer.text:
            return "The Google Drive API is not switched on in your Google Cloud project."
        if answer.status_code == 404:
            return "Google Drive does not show this to Filo. Share the folder with the robot's email."
        return f"Google Drive refused the request (error {answer.status_code})."
