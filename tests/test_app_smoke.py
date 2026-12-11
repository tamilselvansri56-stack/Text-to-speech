"""UI smoke tests using Streamlit's AppTest. Speech synthesis is replaced by a fake (no network)."""
from pathlib import Path

import edge_tts
import pytest
from streamlit.testing.v1 import AppTest

from conftest import make_tone_mp3

APP = str(Path(__file__).resolve().parent.parent / "app.py")

RAW = [
    {"ShortName": "en-IN-NeerjaNeural", "Locale": "en-IN", "Gender": "Female"},
    {"ShortName": "en-IN-PrabhatNeural", "Locale": "en-IN", "Gender": "Male"},
    {"ShortName": "ta-IN-PallaviNeural", "Locale": "ta-IN", "Gender": "Female"},
    {"ShortName": "ta-IN-ValluvarNeural", "Locale": "ta-IN", "Gender": "Male"},
]


@pytest.fixture(autouse=True)
def fake_backend(monkeypatch):
    async def fake_list():
        return RAW
    monkeypatch.setattr(edge_tts, "list_voices", fake_list)
    monkeypatch.setattr("modules.speech_generator.edge_synthesize", fake_synth(), raising=True)


def fake_synth(fail_text=None):
    async def synth(text, settings, out_path, timeout=0):
        if fail_text and fail_text in text:
            raise ConnectionError("down")
        make_tone_mp3(Path(out_path), 0.4)
    return synth


def new_app():
    from app import _load_voices  # noqa: F401  (ensures cache clear below works)
    return AppTest.from_file(APP, default_timeout=120)


def test_app_loads_without_exceptions_and_defaults_to_male_voice(needs_ffmpeg):
    import streamlit as st
    st.cache_data.clear()
    at = AppTest.from_file(APP, default_timeout=120).run()
    assert not at.exception
    assert at.selectbox(key="language").value == "English – India"
    gender = [s for s in at.selectbox if s.key and s.key.startswith("gender_")][0]
    assert gender.value == "Male"
    voice = [s for s in at.selectbox if s.key and s.key.startswith("voice_")][0]
    assert voice.value == "en-IN-PrabhatNeural"


def test_empty_text_shows_error(needs_ffmpeg):
    at = AppTest.from_file(APP, default_timeout=120).run()
    at.button[[b.label for b in at.button].index("GENERATE SPEECH")].click().run()
    assert any("enter some text" in e.value.lower() for e in at.error)


def test_generate_long_text_end_to_end(needs_ffmpeg):
    at = AppTest.from_file(APP, default_timeout=180).run()
    para = "This is a test sentence for the long conversion workflow. " * 8
    long_text = "\n\n".join(para for _ in range(25))          # ~ 11,500 characters
    assert len(long_text) > 10_000
    at.text_area(key="text_input").set_value(long_text).run()
    at.button[[b.label for b in at.button].index("GENERATE SPEECH")].click().run()
    assert not at.exception, at.exception
    assert any("audio is ready" in m.value.lower() for m in at.markdown)
    assert len(at.get("audio")) >= 1
    assert at.session_state["final"]["chunks"] >= 4
    assert Path(at.session_state["final"]["path"]).exists()


def test_failed_chunk_then_retry_only_failed(needs_ffmpeg, monkeypatch):
    monkeypatch.setattr("modules.speech_generator.edge_synthesize", fake_synth(fail_text="POISON"))
    at = AppTest.from_file(APP, default_timeout=180).run()
    text = "Good paragraph one. " * 60 + "\n\n" + "POISON paragraph. " * 60 + "\n\n" + "Good paragraph three. " * 60
    at.slider(key="chunk_size").set_value(1250)
    at.slider(key="max_retries").set_value(0)
    at.text_area(key="text_input").set_value(text).run()
    at.button[[b.label for b in at.button].index("GENERATE SPEECH")].click().run()
    job = at.session_state["job"]
    assert job.failed_indices() and not job.is_complete()
    assert at.session_state["final"] is None
    assert any("failed" in e.value.lower() for e in at.error)
    # service recovers -> retry only the failed chunks
    monkeypatch.setattr("modules.speech_generator.edge_synthesize", fake_synth())
    retry = [b for b in at.button if b.label.startswith("🔁 Retry")][0]
    retry.click().run()
    assert at.session_state["job"].is_complete() and at.session_state["final"] is not None
