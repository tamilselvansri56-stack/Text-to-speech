# 🎙️ AI TEXT TO SPEECH

Transform your text into natural-sounding speech. A free Streamlit app built on **Edge-TTS** that converts
10,000+ characters (tested logic up to 50,000+) into **one combined, downloadable MP3** — no API keys,
no accounts, no paid services.

## Features
- Paste text or upload **.txt / .docx** (text is shown in the editor so you can edit it first)
- Live characters, words, estimated duration and chunk count
- **Automatic chunking**: paragraphs → sentences → words → characters (configurable 1,000–4,000 chars, default 2,500).
  Never loses, duplicates or reorders text. Handles Tamil, Hindi, mixed Tamil/English, numbers, special characters
- **Dynamic voice discovery** from Edge-TTS (language + gender filters, voice preview). **Male voices are selected by default.**
  If the voice list cannot be fetched, a small starter list is shown clearly marked *unverified*
- Speed, pitch and volume applied identically to every chunk
- Parallel conversion (default 3 requests), progress bar, per-chunk retry with back-off,
  **“Retry failed chunks”** without redoing finished ones, resume after interruption
- **Sound quality presets** — *Bright & sharp* (default), *Extra crisp*, *Natural*: EQ for presence and treble, light compression,
  loudness normalisation, saved at 44.1 kHz / 128 kbps. Changing the preset after generating re-merges instantly (no new network calls)
- One merged MP3 (FFmpeg), in-browser player, download button, duration, file size, summary; optional WAV on demand
- Session-specific temp folders, automatic cleanup, no analytics, no ads, no permanent text storage

## Requirements
- Windows 10/11 (also runs on macOS/Linux), **Python 3.10+ (3.11 recommended)**, internet connection
- **FFmpeg**: installed automatically as the `imageio-ffmpeg` Python package. If you already have FFmpeg on your PATH, that one is used.
  Without any FFmpeg the app still works (basic merge) but WAV export is disabled.

## Quick start (Windows)
1. Install Python 3.11 from https://www.python.org/downloads/ — tick **“Add python.exe to PATH”**.
2. Extract the ZIP, then double-click **`run.bat`**.
   It checks Python, creates `.venv`, installs dependencies (first run only) and opens the app in your browser.

## Manual installation
```bat
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```
macOS/Linux: `source .venv/bin/activate` instead of the activate line above.

Optional system FFmpeg: `winget install Gyan.FFmpeg` (then reopen the terminal).

## Using the app
1. Paste text (or **Sample text**, or upload a file). Press **Ctrl+Enter** in the box to refresh the counters.
2. Choose language → gender → voice (use **Preview voice**). Adjust speed/pitch/volume.
3. Click **GENERATE SPEECH**. Watch chunk progress.
4. Play the result and click **DOWNLOAD MP3**.
5. If a chunk fails after all retries, press **Retry failed / unfinished chunks** — finished chunks are kept.

## Project structure
```
app.py                    Streamlit UI
modules/text_chunker.py   chunking engine
modules/voice_manager.py  voice discovery, filters, unverified fallback
modules/speech_generator.py  async synthesis, retries, resumable jobs
modules/audio_merger.py   FFmpeg merge, WAV export, duration/playability checks
modules/utils.py          logging, upload reading, sanitising, temp folders, FFmpeg lookup
tests/                    pytest suite (74 tests)
run.bat  requirements.txt  .streamlit/config.toml
temp/                     session folders (auto-deleted)      logs/app.log  developer log (never contains your text)
```

## Design notes
- **Pydub**: not used. Merging uses FFmpeg's concat demuxer directly (lower memory for hour-long audio, no extra
  dependency issues on Python 3.13). If FFmpeg fails or is missing, MP3 chunks are byte-concatenated as a fallback.
- **Duration** is read from the merged file with FFmpeg; the estimate shown before generation assumes ~150 words/minute.
- **Interruption**: if you click something mid-conversion, finished chunks stay in the session; click Generate again
  with the same text/settings to resume.

## Privacy
Edge-TTS sends your text to Microsoft's online speech service to generate the audio, so an internet connection is required
and the text leaves your computer. This app itself stores nothing permanently, has no analytics and deletes temporary
audio when you start a new conversion (abandoned folders are removed after 24 h). Edge-TTS is an unofficial client for a
Microsoft service, so availability or voices may change without notice.

## Troubleshooting
| Problem | Fix |
|---|---|
| `Python was not found` | Reinstall Python and tick “Add python.exe to PATH”; reopen the window. |
| Dependency install fails | Check internet/proxy; run `python -m pip install -r requirements.txt` manually to see the error. |
| “Could not retrieve the voice list” | Internet/firewall problem. The unverified starter list is used; voices may fail. Reload the page when online. |
| Chunks fail with “could not reach the speech service” | Network issue — press **Retry failed chunks**; lower *Parallel requests* in Advanced. |
| “returned no audio” | Voice unavailable or text has nothing speakable — pick another voice. |
| FFmpeg warning | Run `pip install imageio-ffmpeg` in the venv or install FFmpeg and add it to PATH. |
| Port 8501 busy | `python -m streamlit run app.py --server.port 8502` |
| `No space left on device` | Free disk space (≥2 GB), run `pip cache purge`, or move the folder to another drive and set `TEMP`/`TMP` there before installing. |
| Voice still not bright enough | Pick **Extra crisp**, try another male voice with *Preview voice*, or raise Pitch slightly (+5 to +10 Hz). |
| Odd errors | Open `logs/app.log`. |

## Running the tests
```bat
.venv\Scripts\activate
python -m pip install -r requirements-dev.txt
python -m pytest -q tests
```
See `TEST_RESULTS.md` for what was and was not tested.


