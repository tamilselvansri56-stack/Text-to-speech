"""Speech generation engine: per-chunk synthesis with retries, progress callbacks and resumable jobs."""
from __future__ import annotations

import asyncio
import logging
import os
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable, Iterable, Optional

import edge_tts

log = logging.getLogger("tts.generator")

PENDING, RUNNING, DONE, FAILED, SKIPPED = "pending", "running", "done", "failed", "skipped"
MIN_AUDIO_BYTES = 200


class EmptyAudioError(Exception):
    """The provider produced an empty / truncated audio file."""


@dataclass(frozen=True)
class SpeechSettings:
    voice: str
    rate: str = "+0%"
    pitch: str = "+0Hz"
    volume: str = "+0%"


@dataclass
class ChunkState:
    index: int
    text: str
    status: str = PENDING
    attempts: int = 0
    error: str = ""
    path: Optional[Path] = None


@dataclass
class SpeechJob:
    work_dir: Path
    settings: SpeechSettings
    chunks: list[ChunkState]
    signature: str = ""

    def finished_count(self) -> int:
        return sum(c.status in (DONE, SKIPPED) for c in self.chunks)

    def count(self, status: str) -> int:
        return sum(c.status == status for c in self.chunks)

    def is_complete(self) -> bool:
        return bool(self.chunks) and all(c.status in (DONE, SKIPPED) for c in self.chunks)

    def pending_indices(self) -> list[int]:
        return [c.index for c in self.chunks if c.status in (PENDING, RUNNING, FAILED)]

    def failed_indices(self) -> list[int]:
        return [c.index for c in self.chunks if c.status == FAILED]

    def audio_paths(self) -> list[Path]:
        """Audio files of successful chunks, strictly in the original text order."""
        return [c.path for c in sorted(self.chunks, key=lambda c: c.index) if c.status == DONE and c.path]


def create_job(chunks: Iterable[str], settings: SpeechSettings, work_dir: Path, signature: str = "") -> SpeechJob:
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    return SpeechJob(work_dir, settings, [ChunkState(i, t) for i, t in enumerate(chunks)], signature)


def has_speakable(text: str) -> bool:
    return any(ch.isalnum() for ch in text)


def friendly_error(exc: BaseException) -> str:
    """Translate low-level exceptions into messages a normal user can act on."""
    name = type(exc).__name__
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return "The request timed out. Please check your internet connection and retry."
    if name == "NoAudioReceived":
        return "The speech service returned no audio. The voice may be unavailable or the text has nothing speakable."
    if isinstance(exc, EmptyAudioError):
        return "The speech service returned an empty audio file."
    if name in {"ConnectionClosedBeforeAudio", "IncompleteAudio"}:
        return "The connection closed before all audio arrived. Please retry."
    if name in {"WSServerHandshakeError", "WebSocketError", "UnexpectedResponse", "UnknownResponse",
                "SkewAdjustmentError", "ClientResponseError"}:
        return "The speech service rejected or interrupted the request (usually temporary). Please retry."
    if name in {"ClientConnectorError", "ClientOSError", "ServerDisconnectedError", "ClientConnectionError",
                "ClientConnectorDNSError", "ConnectionError"} or isinstance(exc, ConnectionError):
        return "Could not reach the speech service. Please check your internet connection."
    if isinstance(exc, OSError):
        return "A file or network error occurred while generating audio."
    return f"Unexpected error ({name}). See logs/app.log for details."


async def edge_synthesize(text: str, settings: SpeechSettings, out_path: Path, timeout: float = 120.0) -> None:
    """Synthesize ``text`` with Edge-TTS into ``out_path`` (MP3)."""
    comm = edge_tts.Communicate(
        text, settings.voice, rate=settings.rate, pitch=settings.pitch, volume=settings.volume
    )
    await asyncio.wait_for(comm.save(str(out_path)), timeout=timeout)


ProgressCb = Callable[[SpeechJob, ChunkState], None]


class SpeechGenerator:
    """Converts the chunks of a SpeechJob to audio, with limited concurrency and bounded retries."""

    def __init__(
        self,
        max_retries: int = 3,
        concurrency: int = 3,
        timeout: float = 120.0,
        synth: Optional[Callable[..., Awaitable[None]]] = None,
        backoff_base: float = 1.5,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.max_retries = max(0, int(max_retries))
        self.concurrency = max(1, int(concurrency))
        self.timeout = timeout
        self.synth = synth
        self.backoff_base = backoff_base
        self.sleep = sleep

    # -- public API ---------------------------------------------------------
    async def run(
        self,
        job: SpeechJob,
        indices: Optional[Iterable[int]] = None,
        progress_cb: Optional[ProgressCb] = None,
        cancel: Optional[asyncio.Event] = None,
    ) -> SpeechJob:
        wanted = list(job.pending_indices() if indices is None else indices)
        sem = asyncio.Semaphore(self.concurrency)
        await asyncio.gather(*(self._process(job, job.chunks[i], sem, progress_cb, cancel) for i in wanted))
        return job

    def run_sync(self, job: SpeechJob, indices=None, progress_cb: Optional[ProgressCb] = None) -> SpeechJob:
        return asyncio.run(self.run(job, indices, progress_cb))

    # -- internals ----------------------------------------------------------
    def _notify(self, cb: Optional[ProgressCb], job: SpeechJob, chunk: ChunkState) -> None:
        if cb is None:
            return
        try:
            cb(job, chunk)
        except Exception:  # a UI callback must never break the conversion
            log.exception("Progress callback failed")

    async def _process(self, job, chunk: ChunkState, sem, cb, cancel) -> None:
        async with sem:
            if cancel is not None and cancel.is_set():
                return
            if not has_speakable(chunk.text):
                chunk.status, chunk.error = SKIPPED, "No speakable characters (punctuation/symbols only)."
                self._notify(cb, job, chunk)
                return

            chunk.status, chunk.error = RUNNING, ""
            self._notify(cb, job, chunk)
            out = job.work_dir / f"chunk_{chunk.index:05d}.mp3"
            part = out.with_suffix(".part")
            attempts_allowed = self.max_retries + 1

            for attempt in range(1, attempts_allowed + 1):
                chunk.attempts += 1
                try:
                    synth = self.synth or edge_synthesize
                    await synth(chunk.text, job.settings, part, self.timeout)
                    size = part.stat().st_size if part.exists() else 0
                    if size < MIN_AUDIO_BYTES:
                        raise EmptyAudioError(f"audio file too small ({size} bytes)")
                    os.replace(part, out)
                    chunk.path, chunk.status, chunk.error = out, DONE, ""
                    self._notify(cb, job, chunk)
                    return
                except asyncio.CancelledError:
                    raise
                except ValueError as exc:  # invalid voice/rate/pitch/volume format: retrying cannot help
                    chunk.error = f"Invalid speech setting: {exc}"
                    _unlink(part)
                    break
                except Exception as exc:
                    chunk.error = friendly_error(exc)
                    log.warning("Chunk %d attempt %d/%d failed: %s", chunk.index + 1, attempt,
                                attempts_allowed, type(exc).__name__)
                    _unlink(part)
                    if attempt < attempts_allowed:
                        delay = self.backoff_base * (2 ** (attempt - 1)) + random.uniform(0, 0.5)
                        await self.sleep(delay)

            chunk.status = FAILED
            self._notify(cb, job, chunk)


def _unlink(path: Path) -> None:
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        pass
