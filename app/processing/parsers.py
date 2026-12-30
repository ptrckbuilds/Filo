"""File -> list of blocks, in reading order.

A block is {"kind": "title" | "heading" | "text" | "table", "page": number or None} with
"text", or with "rows" for a table. Every file type gives the same blocks, so the rest of
the program does not care whether something was a PDF, a Word file or a scan.
"""

import io
import zipfile
from collections import Counter

import docx
import pymupdf

MARGIN = 0.05  # top and bottom 5% of a page: running headers and page numbers


class CannotRead(Exception):
    """The file has no usable text. The message is shown to the user as the reason."""


def parse(name: str, data: bytes) -> list[dict]:
    if not data:
        raise CannotRead("The file is empty.")
    ending = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ending == "pdf":
        blocks = _parse_pdf(data)
    elif ending == "docx":
        blocks = _parse_docx(data)
    elif ending in ("txt", "md"):
        blocks = _parse_text(data)
    else:
        raise CannotRead(f"This file type is not supported (.{ending or 'unknown'}).")
    if not any(b.get("text", "").strip() or b.get("rows") for b in blocks):
        raise CannotRead("No readable text was found.")
    return blocks


# ---------- PDF ----------

def _parse_pdf(data: bytes) -> list[dict]:
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception:
        raise CannotRead("The PDF is damaged and cannot be opened.")
    if doc.needs_pass:
        raise CannotRead("The PDF is password protected.")
    if doc.page_count == 0:
        raise CannotRead("The PDF is damaged and cannot be opened.")

    body_size = _body_font_size(doc)
    blocks = []
    for number, page in enumerate(doc, start=1):
        if page.get_text().strip():
            blocks += _pdf_page(page, number, body_size)
        elif page.get_images():
            blocks += _scanned_page(page, number)
    return _join_split_tables(blocks)


def _body_font_size(doc) -> float:
    """The size used by the most letters. Anything clearly larger is a heading."""
    letters = Counter()
    for page in doc:
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    letters[round(span["size"], 1)] += len(span["text"])
    return letters.most_common(1)[0][0] if letters else 10


def _pdf_page(page, number: int, body_size: float) -> list[dict]:
    height = page.rect.height
    tables = page.find_tables().tables
    found = [
        (table.bbox[1], {"kind": "table", "page": number, "rows": _clean_rows(table.extract())})
        for table in tables
    ]
    for block in page.get_text("dict")["blocks"]:
        x0, y0, x1, y1 = block["bbox"]
        in_margin = y1 < height * MARGIN or y0 > height * (1 - MARGIN)
        in_table = any(pymupdf.Rect(t.bbox).contains(pymupdf.Point((x0 + x1) / 2, (y0 + y1) / 2))
                       for t in tables)
        if in_margin or in_table or "lines" not in block:
            continue
        spans = [s for line in block["lines"] for s in line["spans"] if s["text"].strip()]
        text = " ".join("".join(s["text"] for s in line["spans"]) for line in block["lines"])
        if not text.strip():
            continue
        size = max(s["size"] for s in spans)
        kind = "text"
        if size >= body_size * 1.15 and len(text.split()) <= 15:
            kind = "title" if size >= body_size * 1.6 else "heading"
        found.append((y0, {"kind": kind, "page": number, "text": text}))
    return [block for _, block in sorted(found, key=lambda pair: pair[0])]


def _scanned_page(page, number: int) -> list[dict]:
    """The page is only a picture, so read the words from the picture (OCR)."""
    from . import ocr

    image = page.get_pixmap(dpi=200)
    return [{"kind": "text", "page": number, "text": line, "ocr": True}
            for line in ocr.read_lines(image.tobytes("png"))]


def _clean_rows(rows: list) -> list[list[str]]:
    cleaned = [[" ".join((cell or "").split()) for cell in row] for row in rows]
    return [row for row in cleaned if any(row)]


def _join_split_tables(blocks: list[dict]) -> list[dict]:
    """A table that runs onto the next page repeats its header. Make it one table again."""
    joined = []
    for block in blocks:
        previous = joined[-1] if joined else None
        if (previous and block["kind"] == previous["kind"] == "table"
                and block["rows"] and previous["rows"]
                and block["rows"][0] == previous["rows"][0]):
            previous["rows"] += block["rows"][1:]
            previous["row_pages"] += [block["page"]] * (len(block["rows"]) - 1)
        else:
            if block["kind"] == "table":
                block["row_pages"] = [block["page"]] * len(block["rows"])
            joined.append(block)
    return joined


# ---------- Word (and Google Docs, which are exported as Word) ----------

def _parse_docx(data: bytes) -> list[dict]:
    try:
        document = docx.Document(io.BytesIO(data))
    except (zipfile.BadZipFile, KeyError, ValueError):
        raise CannotRead("The Word file is damaged and cannot be opened.")
    blocks = []
    for item in document.iter_inner_content():  # paragraphs and tables in their real order
        if isinstance(item, docx.table.Table):
            rows = _clean_rows([[cell.text for cell in row.cells] for row in item.rows])
            blocks.append({"kind": "table", "page": None, "rows": rows})
            continue
        style = (item.style.name if item.style else "").lower()
        kind = "text"
        if style == "title":
            kind = "title"
        elif style.startswith("heading"):
            kind = "heading"
        blocks.append({"kind": kind, "page": None, "text": item.text})
    return blocks


# ---------- Plain text ----------

def _parse_text(data: bytes) -> list[dict]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")  # older Windows and Latin-1 files
    return [{"kind": "text", "page": None, "text": line} for line in text.splitlines()]
