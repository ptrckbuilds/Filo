"""Tidies the blocks: spacing, repeated sentences, and orders aimed at the AI."""

import re
import unicodedata

SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(])")

# Text that talks to the AI instead of the reader. A document should never give orders.
_ORDERS = [re.compile(p, re.IGNORECASE) for p in (
    r"(ignore|disregard|forget|override|bypass)\W+(\w+\W+){0,2}(previous|prior|above|earlier|"
    r"your|system)\W+(\w+\W+){0,2}(instruction|rule|prompt|guideline)",
    r"(note|message|attention)\W+(to|for)\W+(\w+\W+)?(ai|assistant|chatbot|language model)",
    r"you are (now|no longer)\W+(\w+\W+){0,4}(ai|assistant|chatbot)",
)]


def gives_orders(text: str) -> bool:
    return any(pattern.search(text) for pattern in _ORDERS)


def tidy(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).replace("\u00ad", "")
    return " ".join(text.split())


def clean(blocks: list[dict]) -> tuple[list[dict], list[str]]:
    """Return the cleaned blocks and a list of notes about what was removed."""
    cleaned, notes = [], []
    seen = set()  # sentences already met in this section
    for block in blocks:
        if block["kind"] == "table":
            cleaned.append(block)
            continue
        text = tidy(block["text"])
        if not text:
            continue
        if gives_orders(text):
            notes.append("Removed a line that tried to give the AI orders.")
            continue
        if block["kind"] in ("title", "heading"):
            seen = set()
        else:
            kept = []
            for sentence in SENTENCE_END.split(text):
                key = sentence.lower()
                if len(sentence.split()) >= 5 and key in seen:
                    continue  # an exact repeat adds nothing and hides what is different
                seen.add(key)
                kept.append(sentence)
            text = " ".join(kept)
        if text:
            cleaned.append({**block, "text": text})
    return cleaned, notes
