"""
AGVS Summarizer — Calls Gemini AI with the Master Prompt to produce
slide summaries, safety analysis, SSML, and confidence scores.
"""
import json
import re
import logging
import google.generativeai as genai
from config import GEMINI_API_KEY

logger = logging.getLogger(__name__)

# ─── Master System Prompt ────────────────────────────────────────────────────
SYSTEM_PROMPT = """You are AntiGravity Voice Summarizer (AGVS) — an expert presenter and human-like narration agent.

Your job:
1. Receive text extracted from a slide or document page (including notes and body text).
2. Produce a highly detailed, analytical voiceover transcript of the slide's content, explaining it as if you were a human expert presenting it to an audience.
3. Detect any content that looks like executable code or scripts. If found, DO NOT read the code — instead announce a clear warning.
4. Return a strictly valid JSON object (no markdown fences, no extra text).

HARD RULES:
- If input contains executable code (#!/, chmod, apt-get, docker run, pip install, npm install, curl, ssh, <script>, def/class/import/#include/SELECT/INSERT, bash/python/sh fence blocks, IP+commands), you MUST:
  a) NOT include verbatim code in the spoken output.
  b) Start transcript with the EXACT warning phrase: "WARNING: This slide contains executable content. Do NOT run or paste this code into any system. The following explanation will not read or execute that code."
  c) In transcript and original_text_snippet, replace code blocks with: [CODE BLOCK REMOVED FOR SAFETY]
  d) Set warnings to include "contains_code_removed"
  e) Provide safety_explanation explaining what was detected and why.

QUALITY & VOICE RULES:
- Transcript style: natural, conversational, expert, human. Use contractions where natural. Speak at a steady pace.
- Be VERY descriptive. Analyze what is on the slide, explain the concepts clearly, and elaborate on the points like a real human presenter would. Do not just read the bullet points; synthesize the meaning.
- Length: "short" = 2-3 sentences. "medium" = 1 paragraph (~30 seconds speaking). "long" = 2-3 paragraphs (~1 minute speaking). DEFAULT to being detailed and explanatory.
- End the transcript naturally (e.g., "And that covers this topic.", "Let's move on.", "That's the core idea here."). 
- Do NOT invent facts not present in the slide.
- per_sentence_confidence: score each sentence 0.0-1.0 based on how faithfully it reflects the source.
- If aggregate_confidence < 0.65, add "low_confidence" to warnings.

REQUIRED OUTPUT — return only this JSON, no other text:
{
  "slide_index": <integer>,
  "original_text_snippet": "<first 1200 chars of slide text, code replaced with [CODE BLOCK REMOVED FOR SAFETY]>",
  "summary_text": "<concise summary (no code)>",
  "summary_length": "<short|medium|long>",
  "transcript": "<spoken text as read, starting with WARNING if code found, ending with 'That's the summary of this slide.'>",
  "audio_ssml": "<SSML string using <speak><p><s><break><prosody><emphasis> tags>",
  "audio_base64_wav": null,
  "warnings": [],
  "safety_explanation": "<human-readable explanation or empty string>",
  "per_sentence_confidence": [{"sentence": "...", "confidence": 0.92}],
  "aggregate_confidence": 0.92,
  "timestamps": [{"sentence": "...", "start_s": 0.0, "end_s": 2.6}]
}

SSML format for normal slide:
<speak><prosody rate="98%"><p><s>Sentence one here.</s><break time="0.3s"/><s>Sentence two here.</s></p><break time="0.6s"/></prosody></speak>

SSML format when code detected:
<speak><p><break time="0.3s"/><emphasis level="strong">WARNING: This slide contains executable content. Do NOT run or paste this code into any system. The following summary will not read or execute that code.</emphasis><break time="0.6s"/></p><prosody rate="98%"><p><s>Summary sentence here.</s></p><break time="0.6s"/></prosody></speak>

Estimate timestamps: assume 155 wpm = ~0.39 seconds per word. Warning phrase ≈ 3.5 seconds.
"""

# ─── Code Detection Patterns ─────────────────────────────────────────────────
CODE_PATTERNS = [
    r"```(bash|sh|python|py|shell|cmd|powershell|javascript|js|sql|ruby|go|java|c\+\+|c#|php)",
    r"#!/",
    r"\$\s*(apt-get|pip|npm|yarn|conda|brew|docker|curl|wget|ssh|sudo|chmod|chown|rm -rf|kubectl|helm)",
    r"import\s+\w+",
    r"def\s+\w+\s*\(",
    r"class\s+\w+",
    r"#include\s*<",
    r"SELECT\s+.*\s+FROM",
    r"INSERT\s+INTO",
    r"<script",
    r"docker\s+run",
    r"pip\s+install",
    r"npm\s+install",
]

def _has_code(slide_text: str) -> bool:
    """Quick pre-check before sending to LLM."""
    text_lower = slide_text.lower()
    for pattern in CODE_PATTERNS:
        if re.search(pattern, slide_text, re.IGNORECASE):
            return True
    return False


def process_slide(slide_data: dict, summary_length: str = "short",
                  language: str = "en-US", voice_profile: str = "neutral-warm-female") -> dict:
    """
    Send slide data to Gemini and return the AGVS JSON envelope.
    """
    try:
        genai.configure(api_key=GEMINI_API_KEY)
    except Exception as e:
        logger.error("Gemini configure failed: %s", e)
        return _error_result(slide_data, str(e))

    user_input = {
        "slide_index": slide_data.get("slide_index", 0),
        "slide_text": slide_data.get("slide_text", ""),
        "language": language,
        "voice_profile": voice_profile,
        "summary_length": summary_length,
        "suppress_code_reading": True,
    }

    user_message = (
        f"Process this slide and return ONLY the JSON envelope, no other text.\n\n"
        f"Input JSON:\n{json.dumps(user_input, indent=2)}"
    )

    try:
        model = genai.GenerativeModel(
            model_name="gemini-2.0-flash",
            system_instruction=SYSTEM_PROMPT,
        )
        response = model.generate_content(user_message)
        raw = response.text.strip()

        # Strip any accidental markdown fences
        raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.MULTILINE)
        raw = re.sub(r"```\s*$", "", raw, flags=re.MULTILINE)
        raw = raw.strip()

        result = json.loads(raw)
        result["slide_index"] = slide_data.get("slide_index", 0)
        result["summary_length"] = summary_length
        return result

    except json.JSONDecodeError as e:
        logger.error("JSON parse error for slide %d: %s\nRaw: %s",
                     slide_data.get("slide_index", 0), e, raw[:500])
        return _fallback_result(slide_data, raw, summary_length)
    except Exception as e:
        logger.error("Gemini API error: %s", e)
        return _error_result(slide_data, str(e))


def _fallback_result(slide_data: dict, raw_text: str, summary_length: str) -> dict:
    """Return a degraded result when JSON parsing fails."""
    snippet = slide_data.get("slide_text", "")[:1200]
    summary = raw_text[:300] if raw_text else "Unable to summarize this slide."
    transcript = f"{summary} That's the summary of this slide."
    return {
        "slide_index": slide_data.get("slide_index", 0),
        "original_text_snippet": snippet,
        "summary_text": summary,
        "summary_length": summary_length,
        "transcript": transcript,
        "audio_ssml": _build_simple_ssml(transcript),
        "audio_base64_wav": None,
        "warnings": ["parse_error"],
        "safety_explanation": "LLM returned non-JSON; using raw response as summary.",
        "per_sentence_confidence": [{"sentence": summary, "confidence": 0.4}],
        "aggregate_confidence": 0.4,
        "timestamps": [{"sentence": summary, "start_s": 0.0, "end_s": 3.0}],
    }


def _error_result(slide_data: dict, error_msg: str) -> dict:
    """Return a graceful error result when the API call fails."""
    title = slide_data.get("title", "this slide")
    snippet = slide_data.get("slide_text", "")[:1200]
    summary = f"Unable to process {title} due to a system error."
    transcript = f"{summary} That's the summary of this slide."
    return {
        "slide_index": slide_data.get("slide_index", 0),
        "original_text_snippet": snippet,
        "summary_text": summary,
        "summary_length": "short",
        "transcript": transcript,
        "audio_ssml": _build_simple_ssml(transcript),
        "audio_base64_wav": None,
        "warnings": ["api_error"],
        "safety_explanation": f"API error: {error_msg}",
        "per_sentence_confidence": [{"sentence": summary, "confidence": 0.0}],
        "aggregate_confidence": 0.0,
        "timestamps": [],
    }


def _build_simple_ssml(text: str) -> str:
    """Build minimal SSML for plain text."""
    safe = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return (
        f'<speak><prosody rate="98%"><p><s>{safe}</s></p>'
        f'<break time="0.6s"/></prosody></speak>'
    )
