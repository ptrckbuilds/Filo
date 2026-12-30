"""What every place that holds files (Google Drive, or a normal folder) must offer."""

from dataclasses import dataclass


class ConnectorError(RuntimeError):
    """The place cannot be reached or refuses access. The message says what to do."""


@dataclass
class RemoteFile:
    doc_id: str  # stays the same when the file is renamed or edited
    name: str
    folder: str  # path of the folder, such as "HR" or "Policies/2026"
    file_type: str  # how to read it: "pdf", "docx", "txt", or something unsupported
    source: str  # "gdrive" or "local"
    modified: str
    fingerprint: str  # changes whenever the content changes


def type_from_name(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""
