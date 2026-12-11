"""Merge chunk audio into one MP3 (FFmpeg), with a plain byte-concatenation fallback; WAV export; probing."""
from __future__ import annotations

import logging
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence

from .utils import find_ffmpeg

log = logging.getLogger("tts.merger")

_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


# Voice "clarity" presets (FFmpeg audio filter chains). Edge-TTS audio is 24 kHz / 48 kbps, so the
# main quality levers are: EQ for presence/air, light compression, loudness normalisation, and encoding
# the final file at a higher bitrate / sample rate so it is not degraded by a second lossy pass.
CLARITY_PRESETS = {
    "bright": "Bright & sharp (recommended)",
    "crisp": "Extra crisp",
    "natural": "Natural (no processing)",
}
_CLARITY_FILTERS = {
    "bright": ("highpass=f=80,"
               "equalizer=f=220:t=q:w=1.0:g=-2,"
               "equalizer=f=3000:t=q:w=1.0:g=4,"
               "equalizer=f=5500:t=q:w=1.2:g=3,"
               "treble=g=4:f=8000,"
               "acompressor=threshold=-20dB:ratio=3:attack=5:release=80,"
               "loudnorm=I=-16:TP=-1.5:LRA=11"),
    "crisp": ("highpass=f=100,"
              "equalizer=f=250:t=q:w=1.0:g=-3,"
              "equalizer=f=3200:t=q:w=1.0:g=6,"
              "equalizer=f=6000:t=q:w=1.2:g=5,"
              "treble=g=6:f=8000,"
              "acompressor=threshold=-22dB:ratio=4:attack=5:release=80,"
              "loudnorm=I=-15:TP=-1.5:LRA=9"),
    "natural": "",
}
OUTPUT_SAMPLE_RATE = 44100


def _audio_filter(clarity: str) -> str:
    chain = _CLARITY_FILTERS.get(clarity, "")
    resample = f"aresample={OUTPUT_SAMPLE_RATE}"
    return f"{chain},{resample}" if chain else resample


class AudioMergeError(Exception):
    """Raised when audio cannot be merged or converted."""


@dataclass
class MergeResult:
    path: Path
    method: str          # "ffmpeg" or "binary"
    warning: str = ""


def _run(cmd: list[str], timeout: int = 900) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")


def merge_audio(paths: Sequence[Path], output_path: Path, bitrate: str = "128k", clarity: str = "bright") -> MergeResult:
    """Merge MP3 chunks, in the given order, into a single MP3 file, applying a clarity preset."""
    paths = [Path(p) for p in paths]
    if not paths:
        raise AudioMergeError("There is no audio to merge.")
    for p in paths:
        if not p.exists() or p.stat().st_size == 0:
            raise AudioMergeError(f"An audio chunk is missing or empty ({p.name}).")
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    ffmpeg = find_ffmpeg()
    warning = ""
    if ffmpeg:
        try:
            _ffmpeg_concat(ffmpeg, paths, output_path, bitrate, clarity)
            return MergeResult(output_path, "ffmpeg")
        except AudioMergeError as exc:
            log.warning("FFmpeg merge with clarity '%s' failed: %s", clarity, exc)
            if clarity != "natural":
                try:
                    _ffmpeg_concat(ffmpeg, paths, output_path, bitrate, "natural")
                    return MergeResult(output_path, "ffmpeg",
                                       "The sound enhancement could not be applied, so plain audio was produced.")
                except AudioMergeError as exc2:
                    log.warning("FFmpeg plain merge failed, falling back to basic merge: %s", exc2)
            warning = "FFmpeg could not merge the audio; a basic merge was used instead (no sound enhancement)."
    else:
        warning = ("FFmpeg was not found, so the chunks were joined without re-encoding. "
                   "Playback is normally fine, but the duration may display inaccurately in some players.")
    _binary_concat(paths, output_path)
    return MergeResult(output_path, "binary", warning)


def _ffmpeg_concat(ffmpeg: str, paths: Sequence[Path], output: Path, bitrate: str, clarity: str) -> None:
    list_file = output.parent / "concat_list.txt"
    try:
        with open(list_file, "w", encoding="utf-8") as fh:
            for p in paths:
                escaped = p.resolve().as_posix().replace("'", "'\\''")
                fh.write(f"file '{escaped}'\n")
        cmd = [ffmpeg, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(list_file),
               "-vn", "-af", _audio_filter(clarity), "-c:a", "libmp3lame", "-b:a", bitrate, str(output)]
        try:
            proc = _run(cmd)
        except (OSError, subprocess.SubprocessError) as exc:
            raise AudioMergeError(f"could not run FFmpeg ({type(exc).__name__})") from exc
        if proc.returncode != 0:
            raise AudioMergeError((proc.stderr or "unknown FFmpeg error").strip()[:300])
        if not output.exists() or output.stat().st_size == 0:
            raise AudioMergeError("FFmpeg produced an empty file")
    finally:
        list_file.unlink(missing_ok=True)


def _binary_concat(paths: Sequence[Path], output: Path) -> None:
    try:
        with open(output, "wb") as out:
            for p in paths:
                with open(p, "rb") as src:
                    while True:
                        block = src.read(1024 * 1024)
                        if not block:
                            break
                        out.write(block)
    except OSError as exc:
        raise AudioMergeError(f"Could not write the merged file ({type(exc).__name__}).") from exc
    if output.stat().st_size == 0:
        raise AudioMergeError("The merged audio file is empty.")


def enhance_file(src: Path, dst: Path, clarity: str = "bright", bitrate: str = "128k") -> Path:
    """Apply a clarity preset to a single MP3 (used for the voice preview). Returns ``src`` if it cannot be processed."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return Path(src)
    try:
        proc = _run([ffmpeg, "-y", "-v", "error", "-i", str(src), "-vn", "-af", _audio_filter(clarity),
                     "-c:a", "libmp3lame", "-b:a", bitrate, "-f", "mp3", str(dst)], timeout=120)
    except (OSError, subprocess.SubprocessError):
        return Path(src)
    if proc.returncode != 0 or not Path(dst).exists() or Path(dst).stat().st_size == 0:
        return Path(src)
    return Path(dst)


def get_duration(path: Path) -> Optional[float]:
    """Exact duration in seconds via FFmpeg, or None if it cannot be determined."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return None
    try:
        proc = _run([ffmpeg, "-hide_banner", "-i", str(path)], timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    m = _DURATION_RE.search(proc.stderr or "")
    if not m:
        return None
    h, mnt, s = int(m.group(1)), int(m.group(2)), float(m.group(3))
    return h * 3600 + mnt * 60 + s


def is_playable(path: Path) -> bool:
    """Fully decode the file with FFmpeg; True when it decodes without errors."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return False
    try:
        proc = _run([ffmpeg, "-v", "error", "-i", str(path), "-f", "null", "-"], timeout=600)
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0 and not (proc.stderr or "").strip()


def convert_to_wav(mp3_path: Path, wav_path: Path) -> Path:
    """Convert MP3 to 16-bit PCM WAV. Requires FFmpeg."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise AudioMergeError("WAV export needs FFmpeg, which was not found.")
    try:
        proc = _run([ffmpeg, "-y", "-v", "error", "-i", str(mp3_path), "-acodec", "pcm_s16le", str(wav_path)])
    except (OSError, subprocess.SubprocessError) as exc:
        raise AudioMergeError(f"WAV conversion failed ({type(exc).__name__}).") from exc
    if proc.returncode != 0 or not Path(wav_path).exists() or Path(wav_path).stat().st_size == 0:
        raise AudioMergeError("WAV conversion failed.")
    return Path(wav_path)
