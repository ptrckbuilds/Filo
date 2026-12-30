"""Reads words from a picture. Loaded only when a scanned page is found."""

from functools import lru_cache


@lru_cache(maxsize=1)
def _engine():
    from rapidocr import RapidOCR

    return RapidOCR()


def read_lines(png: bytes) -> list[str]:
    result = _engine()(png)
    return list(result.txts or [])
