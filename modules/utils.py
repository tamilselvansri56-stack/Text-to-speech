"""Shared helpers: logging, text sanitising, file reading, formatting, FFmpeg lookup."""
from __future__ import annotations

import io
import logging
import logging.handlers
import re
import shutil
import tempfile
import time
import zipfile
from functools import lru_cache
from pathlib import Path
from typing import Optional

APP_ROOT = Path(__file__).resolve().parent.parent
TEMP_ROOT = APP_ROOT / "temp"
LOG_DIR = APP_ROOT / "logs"

MAX_UPLOAD_BYTES = 5 * 1024 * 1024      # 5 MB
MAX_CHARS = 300_000                     # hard limit for one conversion
WORDS_PER_MINUTE = 150                  # used for duration estimates only
ALLOWED_UPLOAD_TYPES = ["txt", "docx"]

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufeff]")


# --------------------------------------------------------------------------- logging
def setup_logging() -> logging.Logger:
    """Configure developer logging once. Logs never contain the user's text."""
    logger = logging.getLogger("tts")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s")
    console = logging.StreamHandler()
    console.setLevel(logging.WARNING)
    console.setFormatter(fmt)
    logger.addHandler(console)
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(
            LOG_DIR / "app.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
        fh.setFormatter(fmt)
        logger.addHandler(fh)
    except OSError:
        pass  # logging to file is optional
    logger.propagate = False
    return logger


# --------------------------------------------------------------------------- text
def sanitize_text(text: str) -> str:
    """Normalise newlines and drop control characters that TTS engines reject."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL_RE.sub("", text)
    return text.replace("\u00a0", " ")


def count_words(text: str) -> int:
    return len(text.split())


def estimate_duration_seconds(text: str, speed: float = 1.0) -> float:
    words = count_words(text)
    if words == 0:
        return 0.0
    return words / WORDS_PER_MINUTE * 60.0 / max(speed, 0.1)


def format_duration(seconds: Optional[float]) -> str:
    if seconds is None:
        return "—"
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h {m:02d}m {s:02d}s"
    if m:
        return f"{m}m {s:02d}s"
    return f"{s}s"


def format_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


# --------------------------------------------------------------------------- speech setting strings
def speed_to_rate(speed: float) -> str:
    """1.0 -> '+0%', 1.25 -> '+25%', 0.8 -> '-20%' (Edge-TTS rate format)."""
    pct = max(-50, min(100, round((speed - 1.0) * 100)))
    return f"{pct:+d}%"


def pitch_to_str(hz: int) -> str:
    return f"{int(hz):+d}Hz"


def volume_to_str(pct: int) -> str:
    return f"{int(pct):+d}%"


# --------------------------------------------------------------------------- uploads
def read_uploaded_file(name: str, data: bytes) -> str:
    """Extract text from an uploaded .txt or .docx. Raises ValueError with a friendly message."""
    ext = Path(name).suffix.lower().lstrip(".")
    if ext not in ALLOWED_UPLOAD_TYPES:
        raise ValueError("Unsupported file type. Please upload a .txt or .docx file.")
    if not data:
        raise ValueError("The uploaded file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError(f"The file is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    text = _read_txt(data) if ext == "txt" else _read_docx(data)
    text = sanitize_text(text).strip()
    if not text:
        raise ValueError("No readable text was found in the file.")
    if len(text) > MAX_CHARS:
        raise ValueError(f"The file contains {len(text):,} characters; the limit is {MAX_CHARS:,}.")
    return text


def _read_txt(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError as exc:
            raise ValueError("The text file could not be decoded (UTF-16).") from exc
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("The text file could not be decoded. Please save it as UTF-8 and try again.")


def _read_docx(data: bytes) -> str:
    bio = io.BytesIO(data)
    if not zipfile.is_zipfile(bio):
        raise ValueError("This is not a valid .docx document.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            if "word/document.xml" not in zf.namelist():
                raise ValueError("This is not a valid .docx document.")
    except zipfile.BadZipFile as exc:
        raise ValueError("This is not a valid .docx document.") from exc
    try:
        from docx import Document
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError as exc:  # pragma: no cover
        raise ValueError("DOCX support requires the 'python-docx' package.") from exc
    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:
        raise ValueError("The .docx file could not be opened. It may be corrupted.") from exc

    parts: list[str] = []
    for child in doc.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            txt = Paragraph(child, doc).text.strip()
            if txt:
                parts.append(txt)
        elif tag == "tbl":
            for row in Table(child, doc).rows:
                cells = [c.text.strip() for c in row.cells if c.text.strip()]
                if cells:
                    parts.append(", ".join(cells))
    return "\n\n".join(parts)


# --------------------------------------------------------------------------- temp folders
def create_session_dir() -> Path:
    TEMP_ROOT.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="session_", dir=TEMP_ROOT))


def safe_rmtree(path: Optional[Path]) -> None:
    """Delete a folder, but only if it lives inside the app's temp folder."""
    if not path:
        return
    try:
        p = Path(path).resolve()
        if TEMP_ROOT.resolve() in p.parents and p.exists():
            shutil.rmtree(p, ignore_errors=True)
    except OSError:
        pass


def cleanup_stale_dirs(max_age_hours: float = 24.0) -> int:
    """Remove abandoned session folders older than max_age_hours. Returns how many were removed."""
    removed = 0
    if not TEMP_ROOT.exists():
        return 0
    cutoff = time.time() - max_age_hours * 3600
    for d in TEMP_ROOT.glob("session_*"):
        try:
            if d.is_dir() and d.stat().st_mtime < cutoff:
                shutil.rmtree(d, ignore_errors=True)
                removed += 1
        except OSError:
            continue
    return removed


# --------------------------------------------------------------------------- FFmpeg
@lru_cache(maxsize=1)
def find_ffmpeg() -> Optional[str]:
    """Locate FFmpeg: system PATH first, then the binary bundled with imageio-ffmpeg."""
    path = shutil.which("ffmpeg")
    if path:
        return path
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return exe
    except Exception:
        pass
    return None
