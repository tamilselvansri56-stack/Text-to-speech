import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from modules.utils import find_ffmpeg  # noqa: E402


def make_tone_mp3(path: Path, seconds: float = 1.0, freq: int = 440) -> Path:
    """Create a real MP3 file (sine tone) for tests."""
    ff = find_ffmpeg()
    subprocess.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={seconds}",
                    "-ar", "24000", "-ac", "1", "-c:a", "libmp3lame", "-b:a", "48k", "-f", "mp3", str(path)], check=True)
    return path


@pytest.fixture
def needs_ffmpeg():
    if not find_ffmpeg():
        pytest.skip("FFmpeg not available")
