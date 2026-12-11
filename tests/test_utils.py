import io

import pytest
from docx import Document

from modules import utils


def test_speed_pitch_volume_strings():
    assert utils.speed_to_rate(1.0) == "+0%"
    assert utils.speed_to_rate(1.25) == "+25%"
    assert utils.speed_to_rate(0.5) == "-50%"
    assert utils.speed_to_rate(2.0) == "+100%"
    assert utils.pitch_to_str(0) == "+0Hz" and utils.pitch_to_str(-10) == "-10Hz"
    assert utils.volume_to_str(15) == "+15%" and utils.volume_to_str(-20) == "-20%"


def test_sanitize_removes_control_chars_and_normalises_newlines():
    assert utils.sanitize_text("a\x00b\x07c\r\nd\re\ufeff") == "abc\nd\ne"


def test_counters_and_formatting():
    assert utils.count_words("one two  three\nfour") == 4
    assert utils.estimate_duration_seconds("word " * 150) == pytest.approx(60.0)
    assert utils.estimate_duration_seconds("word " * 150, speed=2.0) == pytest.approx(30.0)
    assert utils.format_duration(75) == "1m 15s" and utils.format_duration(3725) == "1h 02m 05s"
    assert utils.format_size(1536) == "1.5 KB"


def test_read_txt_utf8_bom_utf16_and_tamil():
    assert utils.read_uploaded_file("a.txt", "வணக்கம் world".encode("utf-8")) == "வணக்கம் world"
    assert utils.read_uploaded_file("a.txt", b"\xef\xbb\xbfhello") == "hello"
    assert utils.read_uploaded_file("a.txt", "தமிழ்".encode("utf-16")) == "தமிழ்"


def _docx_bytes():
    doc = Document()
    doc.add_paragraph("First paragraph.")
    doc.add_paragraph("தமிழ் பத்தி")
    table = doc.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Cell A"
    table.rows[0].cells[1].text = "Cell B"
    doc.add_paragraph("Last paragraph.")
    bio = io.BytesIO()
    doc.save(bio)
    return bio.getvalue()


def test_read_docx_in_document_order():
    text = utils.read_uploaded_file("x.docx", _docx_bytes())
    assert text.index("First") < text.index("தமிழ்") < text.index("Cell A") < text.index("Last")


@pytest.mark.parametrize("name,data", [
    ("x.pdf", b"data"), ("x.txt", b""), ("x.docx", b"not a zip"), ("x.txt", b"   \n  "),
    ("x.txt", b"a" * (utils.MAX_UPLOAD_BYTES + 1)),
])
def test_invalid_uploads_raise_friendly_error(name, data):
    with pytest.raises(ValueError):
        utils.read_uploaded_file(name, data)


def test_zip_that_is_not_docx_is_rejected():
    import zipfile
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w") as z:
        z.writestr("hello.txt", "hi")
    with pytest.raises(ValueError):
        utils.read_uploaded_file("fake.docx", bio.getvalue())


def test_safe_rmtree_refuses_folders_outside_temp(tmp_path):
    victim = tmp_path / "keep"
    victim.mkdir()
    utils.safe_rmtree(victim)
    assert victim.exists()
    session = utils.create_session_dir()
    assert session.exists()
    utils.safe_rmtree(session)
    assert not session.exists()
