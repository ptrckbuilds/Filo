"""What every place that holds files (a folder now, Google Drive next) must offer."""

from dataclasses import dataclass


@dataclass
class RemoteFile:
    doc_id: str
    name: str
    folder: str  # path of the folder, such as "HR" or "Policies/2026"
    source: str  # "gdrive" or "local"
    modified: str = ""
