import re
import unicodedata

import pytest

from modules.text_chunker import chunk_text, verify_chunks

TAMIL = ("வணக்கம்! இது ஒரு சோதனை உரை. தமிழ் மொழி மிகவும் அழகானது. நாம் தினமும் புதிய விஷயங்களைக் கற்றுக்கொள்கிறோம். ")
MIXED = "Today we study கணினி அறிவியல் (Computer Science). இது ஒரு முக்கியமான பாடம்! Dr. Kumar paid Rs. 1,250.50 on 12.03.2025. "


def numbered_text(target_chars: int, para_every: int = 5) -> str:
    out, i, total = [], 0, 0
    while total < target_chars:
        s = f"Sentence number {i:05d} talks about learning, speech and sound."
        out.append(s + ("\n\n" if (i + 1) % para_every == 0 else " "))
        total += len(out[-1])
        i += 1
    return "".join(out).strip()


def sequence(text: str) -> list[int]:
    return [int(n) for n in re.findall(r"number (\d{5})", text)]


@pytest.mark.parametrize("size", [100, 1000, 5000, 10000, 20000, 50000])
@pytest.mark.parametrize("max_chars", [1000, 2500, 4000])
def test_sizes_no_loss_no_duplicates_in_order(size, max_chars):
    text = numbered_text(size)
    chunks = chunk_text(text, max_chars)
    assert chunks and all(0 < len(c) <= max_chars for c in chunks)
    assert verify_chunks(text, chunks)
    seq = sequence("\n".join(chunks))
    assert seq == sequence(text) == list(range(len(seq)))   # same order, no gaps, no duplicates


def test_10000_chars_uses_several_chunks():
    text = numbered_text(10000)
    assert len(text) >= 10000
    assert len(chunk_text(text, 2500)) >= 4


def test_prefers_paragraph_boundaries():
    paras = [("Alpha sentence here. " * 30).strip(), ("Beta sentence here. " * 30).strip()]
    chunks = chunk_text("\n\n".join(paras), 700)
    assert chunks == paras


def test_long_single_paragraph_splits_on_sentences():
    text = " ".join(f"This is sentence {i:04d}." for i in range(400))
    chunks = chunk_text(text, 1000)
    assert all(len(c) <= 1000 for c in chunks) and verify_chunks(text, chunks)
    assert all(c.endswith(".") for c in chunks)          # never cut mid-sentence


def test_long_sentence_without_punctuation_splits_on_words():
    text = " ".join(f"word{i}" for i in range(2000))
    chunks = chunk_text(text, 500)
    assert all(len(c) <= 500 for c in chunks) and verify_chunks(text, chunks)
    assert all(not c.startswith(" ") and not c.endswith(" ") for c in chunks)


def test_single_enormous_word_is_hard_split():
    text = "x" * 7001
    chunks = chunk_text(text, 1000)
    assert all(len(c) <= 1000 for c in chunks) and "".join(chunks) == text


def test_hard_split_does_not_cut_tamil_clusters():
    text = "கு" * 3000                                   # consonant + vowel sign, repeated
    chunks = chunk_text(text, 1001)                       # odd size would cut a cluster if naive
    assert "".join(chunks) == text
    assert all(not unicodedata.category(c[0]).startswith("M") for c in chunks)


def test_tamil_text():
    text = TAMIL * 80
    chunks = chunk_text(text, 1500)
    assert verify_chunks(text, chunks) and all(len(c) <= 1500 for c in chunks)


def test_mixed_tamil_english_numbers_abbreviations():
    text = MIXED * 60
    chunks = chunk_text(text, 1200)
    assert verify_chunks(text, chunks) and all(len(c) <= 1200 for c in chunks)
    joined = " ".join(chunks)
    assert "Rs. 1,250.50" in joined and "12.03.2025" in joined and "கணினி அறிவியல்" in joined


def test_hindi_danda_sentences():
    text = "यह पहला वाक्य है। " * 300
    chunks = chunk_text(text, 800)
    assert verify_chunks(text, chunks) and all(len(c) <= 800 for c in chunks)


def test_special_characters_preserved():
    text = 'Café – “quotes” — emoji 😀 <tag> & ampersand; 100% sure? Yes! (brackets) [x] {y} #hash @at ~tilde'
    assert chunk_text(text, 1000) == [text]


@pytest.mark.parametrize("text", ["", "   ", "\n\n\n", "\r\n \r\n"])
def test_empty_and_whitespace_only(text):
    assert chunk_text(text) == []


def test_empty_lines_and_crlf_handled():
    text = "First paragraph.\r\n\r\n\r\n\r\nSecond paragraph.\r\n  \r\nThird."
    chunks = chunk_text(text, 1000)
    assert verify_chunks(text, chunks) and "\r" not in "".join(chunks)


def test_minimum_chunk_size_is_enforced():
    text = numbered_text(3000)
    assert all(len(c) <= 200 for c in chunk_text(text, 10))
