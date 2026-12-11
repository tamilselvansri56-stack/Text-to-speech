"""Dynamic voice discovery from Edge-TTS, with filtering helpers and an honest offline fallback."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Iterable, Optional

import edge_tts

log = logging.getLogger("tts.voices")

LANGUAGE_NAMES = {
    "en": "English", "ta": "Tamil", "hi": "Hindi", "te": "Telugu", "kn": "Kannada", "ml": "Malayalam",
    "bn": "Bengali", "mr": "Marathi", "gu": "Gujarati", "pa": "Punjabi", "ur": "Urdu", "ne": "Nepali",
    "si": "Sinhala", "fr": "French", "de": "German", "es": "Spanish", "it": "Italian", "pt": "Portuguese",
    "ru": "Russian", "ja": "Japanese", "ko": "Korean", "zh": "Chinese", "ar": "Arabic", "tr": "Turkish",
    "id": "Indonesian", "ms": "Malay", "th": "Thai", "vi": "Vietnamese", "nl": "Dutch", "pl": "Polish",
    "sv": "Swedish", "fil": "Filipino", "uk": "Ukrainian", "he": "Hebrew", "fa": "Persian", "el": "Greek",
    "cs": "Czech", "da": "Danish", "fi": "Finnish", "hu": "Hungarian", "nb": "Norwegian", "ro": "Romanian",
    "sk": "Slovak", "bg": "Bulgarian", "ca": "Catalan", "hr": "Croatian", "sl": "Slovenian", "sw": "Swahili",
    "af": "Afrikaans", "az": "Azerbaijani", "bs": "Bosnian", "cy": "Welsh", "et": "Estonian", "ga": "Irish",
    "gl": "Galician", "is": "Icelandic", "jv": "Javanese", "ka": "Georgian", "kk": "Kazakh", "km": "Khmer",
    "lo": "Lao", "lt": "Lithuanian", "lv": "Latvian", "mk": "Macedonian", "mn": "Mongolian", "mt": "Maltese",
    "my": "Burmese", "ps": "Pashto", "so": "Somali", "sq": "Albanian", "sr": "Serbian", "su": "Sundanese",
    "uz": "Uzbek", "zu": "Zulu", "am": "Amharic",
}
COUNTRY_NAMES = {
    "IN": "India", "US": "United States", "GB": "United Kingdom", "AU": "Australia", "CA": "Canada",
    "IE": "Ireland", "NZ": "New Zealand", "ZA": "South Africa", "SG": "Singapore", "LK": "Sri Lanka",
    "MY": "Malaysia", "PK": "Pakistan", "BD": "Bangladesh", "NP": "Nepal", "HK": "Hong Kong",
    "PH": "Philippines", "KE": "Kenya", "NG": "Nigeria", "TZ": "Tanzania", "FR": "France", "DE": "Germany",
    "ES": "Spain", "MX": "Mexico", "IT": "Italy", "BR": "Brazil", "PT": "Portugal", "RU": "Russia",
    "JP": "Japan", "KR": "Korea", "CN": "China", "TW": "Taiwan", "SA": "Saudi Arabia", "AE": "UAE",
    "EG": "Egypt", "TR": "Turkey", "ID": "Indonesia", "TH": "Thailand", "VN": "Vietnam", "NL": "Netherlands",
    "PL": "Poland", "SE": "Sweden", "UA": "Ukraine", "AT": "Austria", "CH": "Switzerland", "BE": "Belgium",
    "AR": "Argentina", "CO": "Colombia", "CL": "Chile", "PE": "Peru", "GR": "Greece", "IL": "Israel",
}
# Shown first in the language list, in this order (when the provider offers them).
PRIORITY_LANGUAGES = [
    "English – India", "English – United States", "English – United Kingdom",
    "Tamil – India", "Tamil – Sri Lanka", "Tamil – Singapore", "Tamil – Malaysia",
    "Hindi – India", "Telugu – India", "Kannada – India", "Malayalam – India",
]


class VoiceFetchError(Exception):
    """Raised when the voice list cannot be retrieved from the provider."""


@dataclass(frozen=True)
class Voice:
    short_name: str
    locale: str
    gender: str
    language_code: str
    language_label: str
    name: str
    verified: bool = True

    @property
    def label(self) -> str:
        return f"{self.name} ({self.gender}) · {self.locale}"


def language_label(locale: str) -> str:
    lang, _, country = locale.partition("-")
    lang_name = LANGUAGE_NAMES.get(lang.lower(), lang)
    if not country:
        return lang_name
    return f"{lang_name} – {COUNTRY_NAMES.get(country.upper(), country.upper())}"


def parse_voice(raw: dict, verified: bool = True) -> Voice:
    short = raw["ShortName"]
    locale = raw.get("Locale") or "-".join(short.split("-")[:2])
    name = short[len(locale) + 1:] if short.startswith(locale + "-") else short
    if name.endswith("Neural"):
        name = name[: -len("Neural")]
    return Voice(
        short_name=short,
        locale=locale,
        gender=raw.get("Gender", "Unknown") or "Unknown",
        language_code=locale.split("-")[0].lower(),
        language_label=language_label(locale),
        name=name or short,
        verified=verified,
    )


async def _fetch_async(timeout: float) -> list[dict]:
    return await asyncio.wait_for(edge_tts.list_voices(), timeout=timeout)


def fetch_voices(timeout: float = 20.0) -> list[Voice]:
    """Retrieve the live voice list. Raises VoiceFetchError if the provider cannot be reached."""
    try:
        raw = asyncio.run(_fetch_async(timeout))
    except Exception as exc:
        log.warning("Voice list retrieval failed: %s", type(exc).__name__)
        raise VoiceFetchError(
            "Could not retrieve the voice list from the speech service (check your internet connection)."
        ) from exc
    voices = [parse_voice(v) for v in raw if "ShortName" in v]
    if not voices:
        raise VoiceFetchError("The speech service returned an empty voice list.")
    return sorted(voices, key=lambda v: (v.language_label, v.gender, v.name))


# Names below are widely documented Edge neural voices, but they are NOT verified at runtime.
_FALLBACK = [
    ("en-IN-NeerjaNeural", "en-IN", "Female"), ("en-IN-PrabhatNeural", "en-IN", "Male"),
    ("en-US-AriaNeural", "en-US", "Female"), ("en-US-GuyNeural", "en-US", "Male"),
    ("en-GB-SoniaNeural", "en-GB", "Female"), ("en-GB-RyanNeural", "en-GB", "Male"),
    ("ta-IN-PallaviNeural", "ta-IN", "Female"), ("ta-IN-ValluvarNeural", "ta-IN", "Male"),
    ("hi-IN-SwaraNeural", "hi-IN", "Female"), ("hi-IN-MadhurNeural", "hi-IN", "Male"),
    ("te-IN-ShrutiNeural", "te-IN", "Female"), ("te-IN-MohanNeural", "te-IN", "Male"),
    ("kn-IN-SapnaNeural", "kn-IN", "Female"), ("kn-IN-GaganNeural", "kn-IN", "Male"),
    ("ml-IN-SobhanaNeural", "ml-IN", "Female"), ("ml-IN-MidhunNeural", "ml-IN", "Male"),
]


def fallback_voices() -> list[Voice]:
    """Unverified starter list used only when live discovery fails. Every entry is flagged verified=False."""
    return [parse_voice({"ShortName": s, "Locale": loc, "Gender": g}, verified=False) for s, loc, g in _FALLBACK]


def language_labels(voices: Iterable[Voice]) -> list[str]:
    labels = {v.language_label for v in voices}
    first = [p for p in PRIORITY_LANGUAGES if p in labels]
    rest = sorted(labels - set(first))
    return first + rest


def genders_for(voices: Iterable[Voice], language: str) -> list[str]:
    return sorted({v.gender for v in voices if v.language_label == language and v.gender != "Unknown"})


def filter_voices(voices: Iterable[Voice], language: str, gender: Optional[str] = None) -> list[Voice]:
    out = [v for v in voices if v.language_label == language]
    if gender and gender != "Any":
        out = [v for v in out if v.gender == gender]
    return sorted(out, key=lambda v: (v.gender, v.name))


def voice_available(voices: Iterable[Voice], short_name: str) -> bool:
    return any(v.short_name == short_name for v in voices)
