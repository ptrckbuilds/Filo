"""Searches two ways, by meaning and by exact words, and joins the two lists."""

import re

from ..config import settings
from ..embedding import encoder

POOL = 30  # how many results each search may suggest
RANK_CONSTANT = 60  # usual value for joining ranked lists (reciprocal rank fusion)

COMMON = set(
    "a an and are as at be by can could do does for from has have how i if in is it many me my "
    "much of on or our s should tell that the their there this to us was we what when where "
    "which who will with you your about get company".split()
)
OLD_VERSION = re.compile(
    r"\b(old|older|oldest|previous|previously|earlier|former|archived?|outdated|history|"
    r"used to|version 1(\.0)?|20[01]\d|202[0-5])\b", re.IGNORECASE)


def key_terms(question: str) -> list[str]:
    """The words worth matching exactly. A code such as SOP-SEC-014 stays in one piece."""
    words = re.findall(r"[\w]+(?:[-/][\w]+)*", question.lower())
    return list(dict.fromkeys(w for w in words if w not in COMMON))


def wants_old_version(question: str) -> bool:
    return bool(OLD_VERSION.search(question))


def search(store, question: str, k: int = None) -> tuple[list[dict], float]:
    """Return the best chunks and the highest similarity among usable chunks."""
    meaning = store.by_meaning(encoder.encode_question(question), POOL)
    words = store.by_words(key_terms(question), POOL)
    if not meaning:
        return [], 0.0

    points = {}
    for ranked in ([chunk_id for chunk_id, _ in meaning], words):
        for position, chunk_id in enumerate(ranked):
            points[chunk_id] = points.get(chunk_id, 0) + 1 / (RANK_CONSTANT + position + 1)

    found = store.chunks(list(points))
    if not wants_old_version(question):
        found = {i: c for i, c in found.items() if not c["archived"]}
    similarity = dict(meaning)
    best = sorted(found, key=lambda i: -points[i])[: k or settings.TOP_K]
    if best:
        # Weak matches make a small model mix up two policies, so they are left out.
        # The best exact-word match always stays, because meaning can miss a code.
        lowest = (similarity.get(best[0]) or 0.0) - settings.MAX_GAP
        best = [i for i in best
                if i == best[0] or i in words[:1] or similarity.get(i, 0.0) >= lowest]
    top = max((similarity.get(i, 0.0) for i in found), default=0.0)
    return [{**found[i], "similarity": similarity.get(i)} for i in best], top
