import asyncio
import random
from pathlib import Path

import pytest

from conftest import make_tone_mp3
from modules.audio_merger import AudioMergeError, convert_to_wav, get_duration, is_playable, merge_audio
from modules.speech_generator import (
    DONE, FAILED, SKIPPED, SpeechGenerator, SpeechSettings, create_job,
)

SETTINGS = SpeechSettings(voice="ta-IN-ValluvarNeural", rate="+10%", pitch="+5Hz", volume="-10%")


async def no_sleep(_):
    return None


def fake_bytes_synth(calls=None, fail=None, delay=False):
    """Writes b'CHUNK-<text>' (>= 200 bytes) so the ordering can be checked on raw bytes."""
    fail = fail or {}

    async def synth(text, settings, out_path, timeout):
        if calls is not None:
            calls.append((text, settings))
        if delay:
            await asyncio.sleep(random.random() * 0.02)
        n = fail.get(text, 0)
        if n:
            fail[text] = n - 1 if n > 0 else n
            raise ConnectionError("temporary network failure")
        Path(out_path).write_bytes((f"CHUNK-{text}|" + "x" * 200).encode())
    return synth


def make_job(tmp_path, n=6):
    return create_job([f"Chunk text number {i}" for i in range(n)], SETTINGS, tmp_path / "job")


def gen(synth, **kw):
    return SpeechGenerator(max_retries=kw.pop("max_retries", 3), concurrency=kw.pop("concurrency", 3),
                           synth=synth, sleep=no_sleep, **kw)


def test_all_chunks_converted_and_merged_in_original_order_despite_random_timing(tmp_path, monkeypatch):
    monkeypatch.setattr("modules.audio_merger.find_ffmpeg", lambda: None)   # force raw byte merge
    job = make_job(tmp_path, 12)
    gen(fake_bytes_synth(delay=True), concurrency=5).run_sync(job)
    assert job.is_complete() and job.count(DONE) == 12
    res = merge_audio(job.audio_paths(), tmp_path / "out.mp3")
    assert res.method == "binary" and res.warning
    data = (tmp_path / "out.mp3").read_bytes().decode()
    positions = [data.index(f"CHUNK-Chunk text number {i}|") for i in range(12)]
    assert positions == sorted(positions)


def test_temporary_failure_is_retried_then_succeeds(tmp_path):
    job = make_job(tmp_path, 4)
    calls = []
    gen(fake_bytes_synth(calls, fail={"Chunk text number 2": 2})).run_sync(job)
    assert job.is_complete()
    assert job.chunks[2].attempts == 3 and job.chunks[0].attempts == 1


def test_permanent_failure_does_not_stop_others_and_only_failed_chunk_is_retried(tmp_path):
    job = make_job(tmp_path, 5)
    calls = []
    g = gen(fake_bytes_synth(calls, fail={"Chunk text number 3": -1}), max_retries=2)   # always fails
    g.run_sync(job)
    assert job.failed_indices() == [3] and job.count(DONE) == 4
    assert job.chunks[3].attempts == 3                       # 1 try + 2 retries (max)
    assert "network" in job.chunks[3].error.lower() or "reach" in job.chunks[3].error.lower()
    assert not job.is_complete()

    calls2 = []
    gen(fake_bytes_synth(calls2)).run_sync(job, job.pending_indices())     # "Retry failed chunks"
    assert [c[0] for c in calls2] == ["Chunk text number 3"]               # nothing else regenerated
    assert job.is_complete()
    assert [p.name for p in job.audio_paths()] == [f"chunk_{i:05d}.mp3" for i in range(5)]


def test_same_settings_used_for_every_chunk(tmp_path):
    job = make_job(tmp_path, 8)
    calls = []
    gen(fake_bytes_synth(calls)).run_sync(job)
    assert len(calls) == 8 and all(s == SETTINGS for _, s in calls)


def test_empty_audio_is_treated_as_failure(tmp_path):
    async def empty_synth(text, settings, out_path, timeout):
        Path(out_path).write_bytes(b"")
    job = make_job(tmp_path, 1)
    gen(empty_synth, max_retries=1).run_sync(job)
    assert job.chunks[0].status == FAILED and job.chunks[0].attempts == 2
    assert "empty" in job.chunks[0].error.lower()


def test_invalid_setting_value_error_is_not_retried(tmp_path):
    async def bad(text, settings, out_path, timeout):
        raise ValueError("Invalid rate '10'")
    job = make_job(tmp_path, 1)
    gen(bad, max_retries=5).run_sync(job)
    assert job.chunks[0].status == FAILED and job.chunks[0].attempts == 1


def test_punctuation_only_chunk_is_skipped_not_failed(tmp_path):
    job = create_job(["Hello world", "----- ***", "வணக்கம்"], SETTINGS, tmp_path / "j")
    calls = []
    gen(fake_bytes_synth(calls)).run_sync(job)
    assert [c.status for c in job.chunks] == [DONE, SKIPPED, DONE]
    assert len(calls) == 2 and job.is_complete()


def test_progress_callback_reports_every_chunk(tmp_path):
    job = make_job(tmp_path, 5)
    seen = []
    gen(fake_bytes_synth()).run_sync(job, progress_cb=lambda j, c: seen.append(j.finished_count()))
    assert seen[-1] == 5 and seen == sorted(seen)


def test_failing_progress_callback_does_not_break_conversion(tmp_path):
    def boom(j, c):
        raise RuntimeError("ui exploded")
    job = make_job(tmp_path, 3)
    gen(fake_bytes_synth()).run_sync(job, progress_cb=boom)
    assert job.is_complete()


# ------------------------------------------------------------------ real FFmpeg merging
def tone_synth(durations):
    async def synth(text, settings, out_path, timeout):
        idx = int(text.rsplit(" ", 1)[1])
        make_tone_mp3(Path(out_path), durations[idx], 300 + 100 * idx)
    return synth


def test_ffmpeg_merge_produces_one_playable_mp3_with_summed_duration(tmp_path, needs_ffmpeg):
    durations = [1.0, 2.0, 0.5, 1.5]
    job = make_job(tmp_path, 4)
    gen(tone_synth(durations)).run_sync(job)
    out = tmp_path / "final.mp3"
    res = merge_audio(job.audio_paths(), out)
    assert res.method == "ffmpeg" and not res.warning
    assert is_playable(out)
    assert get_duration(out) == pytest.approx(sum(durations), abs=0.3)
    assert not (tmp_path / "concat_list.txt").exists()


def test_wav_conversion(tmp_path, needs_ffmpeg):
    mp3 = make_tone_mp3(tmp_path / "a.mp3", 1.0)
    wav = convert_to_wav(mp3, tmp_path / "a.wav")
    assert wav.stat().st_size > 40000 and wav.read_bytes()[:4] == b"RIFF"


def test_merge_errors_are_friendly(tmp_path):
    with pytest.raises(AudioMergeError):
        merge_audio([], tmp_path / "o.mp3")
    with pytest.raises(AudioMergeError):
        merge_audio([tmp_path / "missing.mp3"], tmp_path / "o.mp3")
    empty = tmp_path / "e.mp3"
    empty.write_bytes(b"")
    with pytest.raises(AudioMergeError):
        merge_audio([empty], tmp_path / "o.mp3")


def test_large_pipeline_10000_and_50000_chars_end_to_end(tmp_path, needs_ffmpeg):
    """Chunk -> (fake synth writing real MP3) -> merge for 10k and 50k character texts."""
    from modules.text_chunker import chunk_text
    for target in (10_000, 50_000):
        paras, total, p = [], 0, 0
        while total < target:
            paras.append(" ".join(f"Sentence {p}-{s} is here." for s in range(8)))
            total += len(paras[-1]) + 2
            p += 1
        text = "\n\n".join(paras)
        assert len(text) >= target
        chunks = chunk_text(text, 2500)
        async def synth(t, s, out, timeout):
            make_tone_mp3(Path(out), 0.3, 440)
        job = create_job(chunks, SETTINGS, tmp_path / f"p{target}")
        gen(synth, concurrency=4).run_sync(job)
        assert job.is_complete()
        out = tmp_path / f"final_{target}.mp3"
        merge_audio(job.audio_paths(), out)
        assert is_playable(out)
        assert get_duration(out) == pytest.approx(0.3 * len(chunks), abs=0.5)


# ------------------------------------------------------------------ voice clarity presets
def _noise_mp3(path):
    import subprocess
    from modules.utils import find_ffmpeg
    subprocess.run([find_ffmpeg(), "-y", "-v", "error", "-f", "lavfi", "-i", "anoisesrc=color=pink:duration=3:amplitude=0.3",
                    "-ar", "24000", "-ac", "1", "-c:a", "libmp3lame", "-b:a", "48k", "-f", "mp3", str(path)], check=True)
    return path


def _mean_db(path, band_filter=""):
    import re, subprocess
    from modules.utils import find_ffmpeg
    af = (band_filter + "," if band_filter else "") + "volumedetect"
    r = subprocess.run([find_ffmpeg(), "-hide_banner", "-i", str(path), "-af", af, "-f", "null", "-"],
                       capture_output=True, text=True)
    return float(re.search(r"mean_volume:\s*(-?[\d.]+) dB", r.stderr).group(1))


@pytest.mark.parametrize("preset", ["bright", "crisp", "natural"])
def test_every_clarity_preset_makes_playable_44khz_mp3(tmp_path, needs_ffmpeg, preset):
    src = _noise_mp3(tmp_path / "n.mp3")
    out = tmp_path / f"{preset}.mp3"
    res = merge_audio([src], out, clarity=preset)
    assert res.method == "ffmpeg" and not res.warning
    assert is_playable(out) and get_duration(out) == pytest.approx(3.0, abs=0.3)
    import subprocess
    from modules.utils import find_ffmpeg
    info = subprocess.run([find_ffmpeg(), "-hide_banner", "-i", str(out)], capture_output=True, text=True).stderr
    assert "44100 Hz" in info


def test_bright_and_crisp_raise_treble_relative_to_natural(tmp_path, needs_ffmpeg):
    src = _noise_mp3(tmp_path / "n.mp3")
    share = {}
    for preset in ("natural", "bright", "crisp"):
        out = tmp_path / f"{preset}.mp3"
        merge_audio([src], out, clarity=preset)
        share[preset] = _mean_db(out, "highpass=f=4000") - _mean_db(out)   # treble level relative to overall level
    assert share["bright"] > share["natural"] + 1.5
    assert share["crisp"] > share["bright"] + 1.0


def test_enhance_file_for_preview(tmp_path, needs_ffmpeg):
    from modules.audio_merger import enhance_file
    src = _noise_mp3(tmp_path / "n.mp3")
    out = enhance_file(src, tmp_path / "e.mp3", "bright")
    assert out != src and is_playable(out)
