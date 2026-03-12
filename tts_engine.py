"""
AGVS TTS Engine — Synthesizes human-like speech from transcript text.
Uses gTTS (online) with pyttsx3 fallback (offline).
"""
import os
import io
import base64
import tempfile
import logging

logger = logging.getLogger(__name__)

# Language code mapping
LANGUAGE_MAP = {
    "en-US": "en",
    "en-GB": "en",
    "en-AU": "en",
    "en-IN": "en",
    "fr-FR": "fr",
    "de-DE": "de",
    "es-ES": "es",
    "ja-JP": "ja",
    "zh-CN": "zh-CN",
}


def synthesize(transcript: str, language: str = "en-US", output_dir: str = "/tmp",
               slide_index: int = 0) -> dict:
    """
    Synthesize speech from transcript.

    Returns:
    {
        "audio_base64_mp3": "<base64 string>",
        "audio_path": "<absolute file path>",
        "engine": "gtts" | "pyttsx3" | "error"
    }
    """
    lang_code = LANGUAGE_MAP.get(language, "en")
    filename = f"slide_{slide_index:03d}_audio.mp3"
    out_path = os.path.join(output_dir, filename)

    # --- Attempt gTTS ---
    result = _try_gtts(transcript, lang_code, out_path)
    if result:
        return result

    # --- Fallback: pyttsx3 ---
    result = _try_pyttsx3(transcript, out_path)
    if result:
        return result

    # --- Fallback: return empty ---
    logger.error("Both TTS engines failed for slide %d", slide_index)
    return {
        "audio_base64_mp3": None,
        "audio_path": None,
        "engine": "error"
    }


def _try_gtts(transcript: str, lang_code: str, out_path: str) -> dict | None:
    """Try gTTS synthesis."""
    try:
        from gtts import gTTS
        tts = gTTS(text=transcript, lang=lang_code, slow=False)
        tts.save(out_path)

        with open(out_path, "rb") as f:
            audio_bytes = f.read()

        return {
            "audio_base64_mp3": base64.b64encode(audio_bytes).decode("utf-8"),
            "audio_path": out_path,
            "engine": "gtts"
        }
    except Exception as e:
        logger.warning("gTTS failed: %s", e)
        return None


def _try_pyttsx3(transcript: str, out_path: str) -> dict | None:
    """Try pyttsx3 offline synthesis (saves WAV, converts to base64)."""
    try:
        import pyttsx3
        engine = pyttsx3.init()
        engine.setProperty("rate", 160)   # ~160 wpm — human natural pace
        engine.setProperty("volume", 0.9)

        # Pick a female voice if available
        voices = engine.getProperty("voices")
        for v in voices:
            if "female" in v.name.lower() or "zira" in v.name.lower() or "hazel" in v.name.lower():
                engine.setProperty("voice", v.id)
                break

        # pyttsx3 only saves as .wav on Windows
        wav_path = out_path.replace(".mp3", ".wav")
        engine.save_to_file(transcript, wav_path)
        engine.runAndWait()
        engine.stop()

        with open(wav_path, "rb") as f:
            audio_bytes = f.read()

        # For base64 we return the wav
        return {
            "audio_base64_mp3": base64.b64encode(audio_bytes).decode("utf-8"),
            "audio_path": wav_path,
            "engine": "pyttsx3"
        }
    except Exception as e:
        logger.warning("pyttsx3 failed: %s", e)
        return None
