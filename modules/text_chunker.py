"""Robust text chunking: paragraphs -> sentences -> words -> characters.

Guarantees (checked by the test-suite):
* no text is lost or duplicated (ignoring whitespace normalisation at split points)
* the original order is preserved
* every chunk is <= max_chars
"""
from __future__ import annotations

import re
import unicodedata

DEFAULT_CHUNK_SIZE = 2500
MIN_CHUNK_SIZE = 200

_PARA_SPLIT = re.compile(r"\n\s*\n")
# Sentence ends: . ! ? … and the Devanagari danda/double danda, optionally followed by a closing quote/bracket.
_SENT_SPLIT = re.compile(
    r"(?:(?<=[.!?…।॥])|(?<=[.!?…।॥][\"'”’)\]]))\s+"
)

_PARA_SEP = "\n\n"
_SENT_SEP = " "


def chunk_text(text: str, max_chars: int = DEFAULT_CHUNK_SIZE) -> list[str]:
    """Split ``text`` into ordered chunks of at most ``max_chars`` characters."""
    max_chars = max(MIN_CHUNK_SIZE, int(max_chars))
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    units: list[tuple[str, str]] = []  # (piece, separator placed before it when joined)
    for para in _PARA_SPLIT.split(text):
        para = para.strip()
        if not para:
            continue
        if len(para) <= max_chars:
            units.append((para, _PARA_SEP))
            continue
        for i, piece in enumerate(_split_long_paragraph(para, max_chars)):
            units.append((piece, _PARA_SEP if i == 0 else _SENT_SEP))

    chunks: list[str] = []
    current = ""
    for piece, sep in units:
        if not current:
            current = piece
        elif len(current) + len(sep) + len(piece) <= max_chars:
            current += sep + piece
        else:
            chunks.append(current)
            current = piece
    if current:
        chunks.append(current)
    return chunks


def _split_long_paragraph(paragraph: str, max_chars: int) -> list[str]:
    pieces: list[str] = []
    for sentence in _SENT_SPLIT.split(paragraph):
        sentence = sentence.strip()
        if not sentence:
            continue
        if len(sentence) <= max_chars:
            pieces.append(sentence)
        else:
            pieces.extend(_split_by_words(sentence, max_chars))
    return pieces


def _split_by_words(sentence: str, max_chars: int) -> list[str]:
    out: list[str] = []
    current = ""
    for word in sentence.split():
        if len(word) > max_chars:
            if current:
                out.append(current)
                current = ""
            out.extend(_hard_split(word, max_chars))
            continue
        candidate = word if not current else f"{current} {word}"
        if len(candidate) <= max_chars:
            current = candidate
        else:
            out.append(current)
            current = word
    if current:
        out.append(current)
    return out


def _hard_split(word: str, max_chars: int) -> list[str]:
    """Split one enormous 'word' without cutting inside a combining-mark cluster (e.g. Tamil vowel signs)."""
    parts: list[str] = []
    start = 0
    n = len(word)
    while start < n:
        end = min(start + max_chars, n)
        while end < n and end - start > 1 and unicodedata.category(word[end]).startswith("M"):
            end -= 1
        parts.append(word[start:end])
        start = end
    return parts


def normalize_for_compare(text: str) -> str:
    """Whitespace-insensitive form used to verify that chunking neither loses nor duplicates text."""
    return "".join(text.split())


def verify_chunks(original: str, chunks: list[str]) -> bool:
    """True when the chunks, joined in order, contain exactly the original characters."""
    return normalize_for_compare(original) == normalize_for_compare("".join(chunks))
