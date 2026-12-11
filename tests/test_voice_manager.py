import edge_tts
import pytest

from modules import voice_manager as vm

RAW = [
    {"ShortName": "ta-IN-PallaviNeural", "Locale": "ta-IN", "Gender": "Female"},
    {"ShortName": "ta-IN-ValluvarNeural", "Locale": "ta-IN", "Gender": "Male"},
    {"ShortName": "en-IN-PrabhatNeural", "Locale": "en-IN", "Gender": "Male"},
    {"ShortName": "en-US-AriaNeural", "Locale": "en-US", "Gender": "Female"},
    {"ShortName": "fr-FR-HenriNeural", "Locale": "fr-FR", "Gender": "Male"},
    {"ShortName": "zh-CN-liaoning-XiaobeiNeural", "Locale": "zh-CN", "Gender": "Female"},
]


@pytest.fixture
def voices(monkeypatch):
    async def fake():
        return RAW
    monkeypatch.setattr(edge_tts, "list_voices", fake)
    return vm.fetch_voices()


def test_parse_and_labels(voices):
    by = {v.short_name: v for v in voices}
    assert by["ta-IN-ValluvarNeural"].language_label == "Tamil – India"
    assert by["ta-IN-ValluvarNeural"].name == "Valluvar" and by["ta-IN-ValluvarNeural"].gender == "Male"
    assert by["zh-CN-liaoning-XiaobeiNeural"].name == "liaoning-Xiaobei"
    assert by["fr-FR-HenriNeural"].language_label == "French – France"


def test_language_order_puts_priority_languages_first(voices):
    labels = vm.language_labels(voices)
    assert labels[:3] == ["English – India", "English – United States", "Tamil – India"]
    assert "French – France" in labels


def test_gender_filter(voices):
    assert vm.genders_for(voices, "Tamil – India") == ["Female", "Male"]
    male = vm.filter_voices(voices, "Tamil – India", "Male")
    assert [v.short_name for v in male] == ["ta-IN-ValluvarNeural"]
    assert len(vm.filter_voices(voices, "Tamil – India", "Any")) == 2
    assert vm.filter_voices(voices, "English – United States", "Male") == []


def test_voice_available(voices):
    assert vm.voice_available(voices, "ta-IN-ValluvarNeural")
    assert not vm.voice_available(voices, "ta-IN-DoesNotExistNeural")


def test_fetch_failure_raises_friendly_error(monkeypatch):
    async def boom():
        raise OSError("no network")
    monkeypatch.setattr(edge_tts, "list_voices", boom)
    with pytest.raises(vm.VoiceFetchError):
        vm.fetch_voices()


def test_fallback_voices_are_flagged_unverified_and_include_tamil_male():
    fb = vm.fallback_voices()
    assert fb and all(not v.verified for v in fb)
    assert any(v.language_label == "Tamil – India" and v.gender == "Male" for v in fb)
