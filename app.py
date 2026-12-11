"""AI TEXT TO SPEECH - Streamlit front-end."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from pathlib import Path

import streamlit as st

from modules import text_chunker as tc
from modules import utils
from modules import voice_manager as vm
from modules.audio_merger import (
    CLARITY_PRESETS, AudioMergeError, convert_to_wav, enhance_file, get_duration, merge_audio,
)
from modules.speech_generator import (
    DONE, FAILED, PENDING, RUNNING, SKIPPED,
    SpeechGenerator, SpeechSettings, create_job, edge_synthesize, friendly_error,
)

st.set_page_config(page_title="AI Text to Speech", page_icon="🎙️", layout="wide")
utils.setup_logging()
log = logging.getLogger("tts.app")
S = st.session_state

SAMPLE_TEXT = (
    "Welcome to AI Text to Speech. Paste an article, a script or study notes, choose a voice, "
    "and this app will turn the whole text into one natural-sounding audio file you can download.\n\n"
    "Long texts are split automatically into small chunks, converted one by one, and merged back "
    "in the original order, so you never have to cut your text by hand.\n\n"
    "வணக்கம்! இது உரையை இயல்பான குரலாக மாற்றும் ஒரு பயன்பாடு. நீங்கள் தமிழ் மற்றும் ஆங்கில உரையை "
    "ஒட்டி, ஒரே ஒலிக்கோப்பாகப் பதிவிறக்கம் செய்யலாம்."
)
PREVIEW_SAMPLES = {
    "en": "Hello! This is a preview of the selected voice.",
    "ta": "வணக்கம்! இது தேர்ந்தெடுக்கப்பட்ட குரலின் முன்னோட்டம்.",
    "hi": "नमस्ते! यह चुनी हुई आवाज़ का पूर्वावलोकन है।",
    "te": "నమస్కారం! ఇది ఎంచుకున్న స్వరం యొక్క ప్రివ్యూ.",
    "kn": "ನಮಸ್ಕಾರ! ಇದು ಆಯ್ಕೆ ಮಾಡಿದ ಧ್ವನಿಯ ಮುನ್ನೋಟ.",
    "ml": "നമസ്കാരം! ഇത് തിരഞ്ഞെടുത്ത ശബ്ദത്തിന്റെ പ്രിവ്യൂ ആണ്.",
}

CSS = """
<style>
.block-container {padding-top: 1.6rem; max-width: 1300px;}
.hero {background: linear-gradient(120deg,#5b43d6 0%,#7c5cff 45%,#18b7c9 100%); color:#fff;
       padding: 1.6rem 2rem; border-radius: 20px; margin-bottom: 1.2rem;
       box-shadow: 0 10px 30px rgba(91,67,214,.28);}
.hero h1 {margin:0; font-size: 2.1rem; letter-spacing:.06em; color:#fff;}
.hero p {margin:.3rem 0 0 0; font-size:1.05rem; opacity:.92; color:#fff;}
div[data-testid="stVerticalBlockBorderWrapper"] {border-radius: 16px;}
div[data-testid="stMetric"] {background: rgba(128,128,128,.10); padding:.6rem .9rem; border-radius: 12px;}
div.stButton > button[kind="primary"], div.stDownloadButton > button[kind="primary"] {
    background: linear-gradient(120deg,#6c5ce7,#18b7c9); border: 0; border-radius: 12px;
    font-weight: 700; letter-spacing:.05em; padding:.7rem 1rem;}
div.stButton > button, div.stDownloadButton > button {border-radius: 12px;}
.small-note {opacity:.7; font-size:.85rem;}
</style>
"""


# ----------------------------------------------------------------------------- state & helpers
def _init_state() -> None:
    for key, default in {
        "text_input": "", "session_dir": None, "job": None, "final": None, "busy": False,
        "last_upload_id": None, "preview": None,
    }.items():
        S.setdefault(key, default)


@st.cache_resource(show_spinner=False)
def _startup() -> int:
    return utils.cleanup_stale_dirs()


@st.cache_data(ttl=3600, show_spinner=False)
def _load_voices() -> list[vm.Voice]:
    return vm.fetch_voices()


def get_voices() -> tuple[list[vm.Voice], bool, str]:
    try:
        return _load_voices(), True, ""
    except vm.VoiceFetchError as exc:
        return vm.fallback_voices(), False, str(exc)


def _session_dir() -> Path:
    d = S.session_dir
    if not d or not Path(d).exists():
        S.session_dir = str(utils.create_session_dir())
    return Path(S.session_dir)


def _clear_text() -> None:
    S.text_input = ""


def _load_sample() -> None:
    S.text_input = SAMPLE_TEXT


def _new_conversion() -> None:
    utils.safe_rmtree(Path(S.session_dir) if S.session_dir else None)
    S.session_dir, S.job, S.final = None, None, None


# ----------------------------------------------------------------------------- generation
def _execute(job, indices, max_retries: int, concurrency: int) -> None:
    if S.busy:
        st.warning("A conversion is already running.")
        return
    S.busy = True
    total = len(job.chunks)
    bar = st.progress(job.finished_count() / total, text=f"Starting… 0 of {total} chunks")
    info = st.empty()

    def on_progress(j, _chunk) -> None:
        fin = j.finished_count()
        bar.progress(fin / total, text=f"Chunk {fin} of {total} complete · {int(fin / total * 100)}%")
        running = [str(c.index + 1) for c in j.chunks if c.status == RUNNING]
        info.markdown(
            f"⏳ Working on chunk **{', '.join(running) or '—'}** · ✅ {j.count(DONE)} done · "
            f"⚠️ {j.count(FAILED)} failed · 🔁 retries up to {max_retries}"
        )

    gen = SpeechGenerator(max_retries=max_retries, concurrency=concurrency)
    t0 = time.time()
    try:
        gen.run_sync(job, indices, on_progress)
        log.info("Run finished in %.1fs: %d done, %d failed", time.time() - t0, job.count(DONE), job.count(FAILED))
    except Exception:
        log.exception("Unexpected error during generation")
        st.error("Something went wrong during conversion. Completed chunks are kept — use Retry below.")
    finally:
        S.busy = False
    info.empty()


def _finalize(job, clarity: str = "bright") -> None:
    out = job.work_dir / "final.mp3"
    try:
        with st.spinner("Merging audio chunks…"):
            res = merge_audio(job.audio_paths(), out, clarity=clarity)
        duration = get_duration(out)
    except AudioMergeError as exc:
        log.error("Merge failed: %s", exc)
        st.error(f"Merging failed: {exc} Your converted chunks are kept; press “Merge audio again”.")
        return
    voice = job.settings.voice
    S.final = {
        "path": str(out), "duration": duration, "size": out.stat().st_size, "chunks": len(job.chunks),
        "voice": voice, "warning": res.warning, "wav": None, "clarity": clarity,
        "filename": f"speech_{voice}_{time.strftime('%Y%m%d_%H%M%S')}.mp3",
    }
    # Chunk files are kept until "New conversion" so the sound preset can be changed without re-generating.


def _make_preview(voice: vm.Voice, settings: SpeechSettings, user_text: str, clarity: str) -> bytes:
    text = tc.chunk_text(user_text, 200)[0] if user_text.strip() else PREVIEW_SAMPLES.get(
        voice.language_code, PREVIEW_SAMPLES["en"])
    out = _session_dir() / "preview.mp3"
    asyncio.run(edge_synthesize(text, settings, out, 30.0))
    if not out.exists() or out.stat().st_size < 200:
        raise RuntimeError("empty preview")
    out = enhance_file(out, out.with_name("preview_enhanced.mp3"), clarity)
    return out.read_bytes()


# ----------------------------------------------------------------------------- UI
_init_state()
_startup()
st.markdown(CSS, unsafe_allow_html=True)
st.markdown(
    '<div class="hero"><h1>🎙️ AI TEXT TO SPEECH</h1>'
    "<p>Transform your text into natural-sounding speech.</p></div>",
    unsafe_allow_html=True,
)
if utils.find_ffmpeg() is None:
    st.warning("FFmpeg was not found. Conversion still works, but WAV export is disabled and merging uses a basic "
               "method. See README → Installation → FFmpeg.")

voices, voices_verified, voices_msg = get_voices()
left, right = st.columns([1.65, 1], gap="large")
with right:
    voice_box = st.container(border=True)
    settings_box = st.container(border=True)

# ---- settings (filled first so every other widget can use the values)
with settings_box:
    st.markdown("#### 🎚️ Speech settings")
    speed = st.slider("Speed", 0.5, 2.0, 1.0, 0.05, key="speed", format="%.2fx")
    st.caption("Slow" if speed < 0.9 else "Normal" if speed <= 1.1 else "Fast")
    pitch = st.slider("Pitch (Hz)", -50, 50, 0, 5, key="pitch")
    volume = st.slider("Volume (%)", -50, 50, 0, 5, key="volume")
    clarity = st.selectbox("Sound quality", list(CLARITY_PRESETS), format_func=CLARITY_PRESETS.get, key="clarity",
                           help="Boosts presence and treble, evens out loudness and saves at 44.1 kHz / 128 kbps.")
    with st.expander("Advanced"):
        chunk_size = st.slider("Chunk size (characters)", 1000, 4000, tc.DEFAULT_CHUNK_SIZE, 250, key="chunk_size")
        max_retries = st.slider("Retries per chunk", 0, 6, 3, key="max_retries")
        concurrency = st.slider("Parallel requests", 1, 5, 3, key="concurrency")

# ---- voice
selected_voice = None
with voice_box:
    st.markdown("#### 🎧 Voice")
    if not voices_verified:
        st.warning(f"{voices_msg} Showing a small **unverified** starter list; a voice may fail if unavailable.")
    languages = vm.language_labels(voices)
    default_lang = languages.index("English – India") if "English – India" in languages else 0
    language = st.selectbox("Language", languages, index=default_lang, key="language")
    genders = ["Any"] + vm.genders_for(voices, language)
    gender_idx = genders.index("Male") if "Male" in genders else 0   # male voice by default
    gender = st.selectbox("Gender", genders, index=gender_idx, key=f"gender_{language}")
    options = vm.filter_voices(voices, language, gender)
    if not options:
        st.error("No voices available for this selection. Please choose another language or gender.")
    else:
        by_name = {v.short_name: v for v in options}
        choice = st.selectbox("Voice", list(by_name), format_func=lambda n: by_name[n].label,
                              key=f"voice_{language}_{gender}")
        selected_voice = by_name[choice]
        st.caption(f"`{selected_voice.short_name}` · {selected_voice.locale} · {selected_voice.gender}")

    settings = SpeechSettings(
        voice=selected_voice.short_name if selected_voice else "",
        rate=utils.speed_to_rate(speed), pitch=utils.pitch_to_str(pitch), volume=utils.volume_to_str(volume),
    )
    if st.button("▶ Preview voice", disabled=selected_voice is None, use_container_width=True):
        with st.spinner("Generating preview…"):
            try:
                S.preview = _make_preview(selected_voice, settings, utils.sanitize_text(S.text_input), clarity)
            except Exception as exc:
                log.warning("Preview failed: %s", type(exc).__name__)
                S.preview = None
                st.error(f"Preview failed: {friendly_error(exc)} Try another voice.")
    if S.preview:
        st.audio(S.preview, format="audio/mp3")

# ---- text input
with left:
    with st.container(border=True):
        st.markdown("#### 📝 Your text")
        up = st.file_uploader("Upload a .txt or .docx file (text appears below so you can edit it)",
                              type=utils.ALLOWED_UPLOAD_TYPES, key="uploader")
        if up is not None:
            uid = getattr(up, "file_id", None) or f"{up.name}:{up.size}"
            if S.last_upload_id != uid:
                S.last_upload_id = uid
                try:
                    S.text_input = utils.read_uploaded_file(up.name, up.getvalue())
                    st.success(f"Loaded “{up.name}”.")
                except ValueError as exc:
                    st.error(str(exc))
        else:
            S.last_upload_id = None

        st.text_area("Text", key="text_input", height=340, label_visibility="collapsed",
                     placeholder="Paste or type your text here… (10,000+ characters are fine; press Ctrl+Enter to update counters)")
        text = utils.sanitize_text(S.text_input)
        chunks = tc.chunk_text(text, chunk_size) if text.strip() else []
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Characters", f"{len(text):,}")
        m2.metric("Words", f"{utils.count_words(text):,}")
        m3.metric("Est. duration", utils.format_duration(utils.estimate_duration_seconds(text, speed)))
        m4.metric("Chunks", f"{len(chunks):,}")
        if len(text) > utils.MAX_CHARS:
            st.error(f"The text has {len(text):,} characters; the limit is {utils.MAX_CHARS:,}. Please shorten it.")
        b1, b2, _ = st.columns([1, 1, 2])
        b1.button("✨ Sample text", on_click=_load_sample, use_container_width=True)
        b2.button("🗑️ Clear text", on_click=_clear_text, use_container_width=True)

# ---- generate section
with st.container(border=True):
    st.markdown("#### 🚀 Generate")
    gen_clicked = st.button("GENERATE SPEECH", type="primary", use_container_width=True)
    job = S.job
    retry_clicked = merge_clicked = False
    if job is not None and not gen_clicked and not S.busy:
        if not job.is_complete():
            n_fail, n_wait = job.count(FAILED), len(job.pending_indices()) - job.count(FAILED)
            st.error(f"{n_fail} chunk(s) failed and {max(n_wait, 0)} are unfinished. Finished chunks are kept.")
            with st.expander("Chunk details", expanded=True):
                st.dataframe([{"Chunk": c.index + 1, "Characters": len(c.text), "Status": c.status,
                               "Attempts": c.attempts, "Message": c.error} for c in job.chunks
                              if c.status in (FAILED, PENDING, RUNNING)], use_container_width=True, hide_index=True)
            retry_clicked = st.button(f"🔁 Retry failed / unfinished chunks ({len(job.pending_indices())})")
            st.caption("Retries reuse the voice and speech settings of the original conversion.")
        elif S.final is None:
            merge_clicked = st.button("🧩 Merge audio again")

    if gen_clicked:
        raw = utils.sanitize_text(S.text_input)
        if not raw.strip():
            st.error("Please enter some text first.")
        elif len(raw) > utils.MAX_CHARS:
            st.error(f"Text is too long ({len(raw):,} characters). The limit is {utils.MAX_CHARS:,}.")
        elif selected_voice is None:
            st.error("Please select a voice.")
        elif voices_verified and not vm.voice_available(voices, selected_voice.short_name):
            st.error("This voice is no longer available. Please select another voice.")
        elif S.busy:
            st.warning("A conversion is already running.")
        else:
            sig = hashlib.sha256("|".join([raw, str(settings), str(chunk_size)]).encode("utf-8")).hexdigest()
            if S.job is not None and S.job.signature == sig and S.job.is_complete() and S.final:
                chunks_on_disk = all(Path(c.path).exists() for c in S.job.chunks if c.status == DONE and c.path)
                if S.final.get("clarity") != clarity and chunks_on_disk:
                    _finalize(S.job, clarity)            # only re-merge with the new sound preset
                else:
                    st.info("This text was already converted with these settings — your audio is below.")
            else:
                if S.job is not None and S.job.signature == sig and not S.job.is_complete():
                    job = S.job                          # resume instead of starting over
                else:
                    _new_conversion()
                    job = create_job(chunks, settings, _session_dir(), sig)
                    S.job = job
                    log.info("New job: %d chars, %d chunks, voice=%s", len(raw), len(chunks), settings.voice)
                _execute(job, job.pending_indices(), max_retries, concurrency)
                if job.is_complete():
                    _finalize(job, clarity)
                else:
                    st.rerun()
    elif retry_clicked:
        _execute(job, job.pending_indices(), max_retries, concurrency)
        if job.is_complete():
            _finalize(job, clarity)
        st.rerun()
    elif merge_clicked:
        _finalize(job, clarity)
        st.rerun()

# ---- results
final = S.final
if final and Path(final["path"]).exists():
    with st.container(border=True):
        st.markdown("#### ✅ Your audio is ready")
        data = Path(final["path"]).read_bytes()
        st.audio(data, format="audio/mp3")
        r1, r2, r3, r4 = st.columns(4)
        r1.metric("Duration", utils.format_duration(final["duration"]))
        r2.metric("File size", utils.format_size(final["size"]))
        r3.metric("Chunks merged", final["chunks"])
        r4.metric("Voice", final["voice"].split("-")[-1].replace("Neural", ""))
        st.caption(f"Sound: {CLARITY_PRESETS.get(final.get('clarity'), 'Natural')} · 44.1 kHz · 128 kbps")
        if final["warning"]:
            st.warning(final["warning"])
        st.download_button("⬇️ DOWNLOAD MP3", data, file_name=final["filename"], mime="audio/mpeg",
                           type="primary", use_container_width=True, on_click="ignore")
        if utils.find_ffmpeg():
            with st.expander("Need WAV instead?"):
                st.caption("WAV files are large (roughly 170 MB per hour of speech).")
                if st.button("Prepare WAV"):
                    try:
                        with st.spinner("Converting to WAV…"):
                            wav = convert_to_wav(Path(final["path"]), Path(final["path"]).with_suffix(".wav"))
                        final["wav"] = str(wav)
                    except AudioMergeError as exc:
                        st.error(str(exc))
                if final.get("wav") and Path(final["wav"]).exists():
                    st.download_button("⬇️ Download WAV", Path(final["wav"]).read_bytes(),
                                       file_name=final["filename"].replace(".mp3", ".wav"), mime="audio/wav",
                                       on_click="ignore")
        if S.job is not None:
            with st.expander("Conversion summary"):
                st.dataframe([{"Chunk": c.index + 1, "Characters": len(c.text), "Status": c.status,
                               "Attempts": c.attempts, "Note": c.error} for c in S.job.chunks],
                             use_container_width=True, hide_index=True)
        st.button("🆕 New conversion (deletes temporary audio)", on_click=_new_conversion)

st.markdown(
    '<p class="small-note">🔒 No accounts, no analytics, no ads. Your text is sent to Microsoft’s online speech '
    "service (via Edge-TTS) only to generate audio; this app stores nothing permanently and deletes temporary "
    "files when you start a new conversion.</p>",
    unsafe_allow_html=True,
)
