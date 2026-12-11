# Test results

Run in a Linux sandbox (Python 3.12, Streamlit 1.67, edge-tts 7.4.2, FFmpeg available):
`python -m pytest -q tests` → **74 passed**.

## Actually tested (automated)
| Area | What was verified |
|---|---|
| Chunking | 100 / 1,000 / 5,000 / 10,000 / 20,000 / 50,000-character texts × chunk sizes 1,000/2,500/4,000: every chunk ≤ limit, no text lost or duplicated, original order preserved (numbered-sentence check) |
| Chunking | Tamil, English, mixed Tamil+English, Hindi danda, numbers/abbreviations (`Rs. 1,250.50`), special chars/emoji, CRLF, empty/whitespace text, paragraph-based text, long single paragraph (sentence split), no-punctuation text (word split), one 7,001-char word (hard split), Tamil vowel-sign clusters not cut |
| Voices | Parsing, language labels, gender filter, availability check, failure → friendly error, unverified fallback list (using a faked voice list) |
| Settings | Speed/pitch/volume string conversion; same settings used for every chunk |
| Engine | Retry then success (3 attempts), permanent failure (stops after max retries, other chunks unaffected), retry of *only* failed chunks, empty audio treated as failure, invalid setting not retried, punctuation-only chunk skipped, random completion order still merged in correct order, failing UI callback harmless |
| Audio | FFmpeg merge of real MP3s → one playable MP3 with summed duration; byte-concat fallback order; WAV conversion; merge error handling; 10k and 50k character pipelines end-to-end with real MP3 files |
| Sound quality | All three presets produce playable 44.1 kHz MP3s; treble level relative to overall level measured with FFmpeg: Bright > Natural by >1.5 dB and Crisp > Bright by >1 dB (on pink noise, not speech); preview enhancement |
| Uploads | TXT (UTF-8, BOM, UTF-16, Tamil), DOCX (paragraph + table order), wrong type, empty, oversize, fake docx, corrupt zip |
| UI (Streamlit AppTest) | App loads without exceptions; male voice selected by default; empty-text error; ~11,500-character generation → audio player + merged file; failed chunk → error + retry-only-failed → completes |

## NOT tested
- **Real Edge-TTS network synthesis and live voice discovery.** The sandbox had no access to Microsoft's speech service
  (DNS failure), so all speech generation in tests used a fake synthesizer that writes real MP3 tones. Please do a first
  real run on your PC: click *Sample text → Generate* and then try a 10,000+ character text.
- `run.bat` on Windows (written carefully but not executed here), and Windows 10/11 / Python 3.11 specifically.
- **How the presets actually sound on real speech** (measured only on synthetic noise/tones; tune by ear with *Preview voice*),
- Actual audio quality, Tamil pronunciation quality, browser download click, and DOCX files from unusual Word versions.
- Behaviour of the Streamlit "interrupt by clicking" path in a real browser (logic exists; only simulated).
