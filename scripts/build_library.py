"""python -m scripts.build_library FOLDER   Read a folder into the library."""

import sys

from app import pipeline
from app.connectors.local_folder import LocalFolder
from app.search.store import Store

for d in pipeline.build(LocalFolder(sys.argv[1]), Store()):
    print(f"{d['status']:10} {d['chunks']:3} chunks  {d['folder']}/{d['file_name']}  {d['note']}")
