"""Clean blocks -> chunks: small passages that each cover about one idea.

A short document stays whole. A longer one is cut at its headings, and a long section is
cut again at sentence ends. Every table row carries its column names.
"""

from ..config import settings
from .clean import SENTENCE_END


def _words(text: str) -> int:
    return len(text.split())


def _table_lines(rows: list[list[str]]) -> list[str]:
    """["G7, Tier 2", "6400"] -> "Grade and city tier: G7, Tier 2; Hotel (INR): 6400" """
    if len(rows) < 2:
        return [" | ".join(row) for row in rows]
    header = rows[0]
    return ["; ".join(f"{name}: {cell}" for name, cell in zip(header, row) if cell)
            for row in rows[1:]]


def _sections(blocks: list[dict]) -> tuple[str, list[dict]]:
    """Return the document title and its sections, each with short pieces of text."""
    title, section = "", {"heading": "", "pieces": []}
    sections = [section]
    for block in blocks:
        if block["kind"] == "title" and not title:
            title = block["text"]
        elif block["kind"] in ("title", "heading"):
            section = {"heading": block["text"], "pieces": []}
            sections.append(section)
        elif block["kind"] == "table":
            pages = block.get("row_pages") or [block["page"]] * len(block["rows"])
            lines = _table_lines(block["rows"])
            for line, page in zip(lines, pages[-len(lines):]):  # the header row has no line
                section["pieces"].append({"text": line, "page": page, "row": True, "new_line": True})
        else:
            for i, sentence in enumerate(SENTENCE_END.split(block["text"])):
                section["pieces"].append({"text": sentence, "page": block["page"],
                                          "row": False, "new_line": i == 0})
    return title, [s for s in sections if s["pieces"]]


def _join(pieces: list[dict]) -> str:
    """Rows and paragraphs start on a new line. Sentences flow together."""
    text = ""
    for piece in pieces:
        text += ("\n" if piece["new_line"] and text else " " if text else "") + piece["text"]
    return text


def _split_long(pieces: list[dict], limit: int, overlap: int) -> list[list[dict]]:
    groups, current = [], []
    for piece in pieces:
        if current and sum(_words(p["text"]) for p in current) + _words(piece["text"]) > limit:
            groups.append(current)
            tail, size = [], 0
            if not piece["row"]:  # a table row makes sense alone, so it needs no overlap
                for p in reversed(current):
                    size += _words(p["text"])
                    if size > overlap or p["row"]:
                        break
                    tail.insert(0, p)
            current = tail
        current = current + [piece]
    if current:
        groups.append(current)
    return groups


def chunk(blocks: list[dict], limit: int = None, overlap: int = None) -> list[dict]:
    limit = limit or settings.CHUNK_WORDS
    overlap = settings.OVERLAP_WORDS if overlap is None else overlap
    title, sections = _sections(blocks)

    whole = "\n".join(
        (f"{s['heading']}: " if s["heading"] else "") + _join(s["pieces"]) for s in sections
    )
    if _words(whole) <= limit:
        pages = sorted({p["page"] for s in sections for p in s["pieces"] if p["page"]})
        return [{"title": title, "section": "", "pages": pages, "text": whole}] if whole else []

    chunks = []
    for section in sections:
        for group in _split_long(section["pieces"], limit, overlap):
            chunks.append({
                "title": title,
                "section": section["heading"],
                "pages": sorted({p["page"] for p in group if p["page"]}),
                "text": _join(group),
            })
    return chunks
