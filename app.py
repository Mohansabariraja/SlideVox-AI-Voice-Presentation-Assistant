"""
AGVS Flask Server — Main API backend.
Routes:
  POST /api/upload          — Upload PPTX, returns {session_id, slide_count, filename}
  POST /api/process         — Process all slides, returns list of AGVS JSON objects
  GET  /api/download/<sid>  — Download output ZIP
  GET  /api/audio/<fname>   — Serve individual MP3 file
  GET  /                    — Serve main UI
"""
import os
import uuid
import logging
import json
from flask import Flask, request, jsonify, send_file, render_template, abort
from flask_cors import CORS
from werkzeug.utils import secure_filename

import config
from extractor import extract_document
from summarizer import process_slide
from tts_engine import synthesize
from embedder import build_output_package

# ─── App setup ───────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
)
logger = logging.getLogger(__name__)

app = Flask(__name__, template_folder="templates", static_folder="static")
app.config["MAX_CONTENT_LENGTH"] = config.MAX_CONTENT_LENGTH
app.secret_key = config.SECRET_KEY
CORS(app)

ALLOWED_EXTENSIONS = {"pptx", "ppt", "pdf", "docx", "doc"}

# In-memory session store (upload paths + results)
SESSIONS: dict[str, dict] = {}


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


# ─── Routes ──────────────────────────────────────────────────────────────────

@app.errorhandler(413)
def request_entity_too_large(error):
    return jsonify({"error": "File is too large. Maximum size is 500MB."}), 413

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/upload", methods=["POST"])
def upload():
    """Accept a PPTX file, save it, return session_id and slide info."""
    if "file" not in request.files:
        return jsonify({"error": "No file field in request"}), 400

    file = request.files["file"]
    if file.filename == "":
        return jsonify({"error": "No file selected"}), 400

    if not allowed_file(file.filename):
        return jsonify({"error": "Only .pptx files are supported"}), 400

    session_id = str(uuid.uuid4())[:8]
    safe_name = secure_filename(file.filename)
    save_path = os.path.join(config.UPLOAD_FOLDER, f"{session_id}_{safe_name}")
    file.save(save_path)

    # Extract slide count immediately
    try:
        ext = file.filename.rsplit(".", 1)[1].lower()
        slides = extract_document(save_path, ext)
        slide_count = len(slides)
        slide_titles = [s.get("title", f"Slide {i+1}") for i, s in enumerate(slides)]
    except Exception as e:
        logger.error("Extraction failed: %s", e)
        os.remove(save_path)
        return jsonify({"error": f"Failed to read PPTX: {e}"}), 422

    SESSIONS[session_id] = {
        "pptx_path": save_path,
        "original_filename": safe_name,
        "slide_count": slide_count,
        "slide_titles": slide_titles,
        "results": None,
        "zip_path": None,
    }

    logger.info("Upload OK: session=%s slides=%d file=%s", session_id, slide_count, safe_name)
    return jsonify({
        "session_id": session_id,
        "filename": safe_name,
        "slide_count": slide_count,
        "slide_titles": slide_titles,
    })


@app.route("/api/process", methods=["POST"])
def process():
    """
    Process all slides in a session.
    Body JSON: {session_id, summary_length, language, voice_profile}
    Returns: {session_id, results: [...], zip_available: bool}
    """
    body = request.get_json(force=True) or {}
    session_id = body.get("session_id", "")
    summary_length = body.get("summary_length", "short")
    language = body.get("language", "en-US")
    voice_profile = body.get("voice_profile", "neutral-warm-female")

    if session_id not in SESSIONS:
        return jsonify({"error": "Invalid or expired session_id"}), 404

    session = SESSIONS[session_id]
    pptx_path = session["pptx_path"]

    # 1. Extract slides
    try:
        ext = session["original_filename"].rsplit(".", 1)[1].lower()
        slides_data = extract_document(pptx_path, ext)
    except Exception as e:
        return jsonify({"error": f"Extraction failed: {e}"}), 500

    # 2. Per-slide output directory
    slide_output_dir = os.path.join(config.OUTPUT_FOLDER, session_id)
    os.makedirs(slide_output_dir, exist_ok=True)

    all_results = []
    all_audio_paths = []

    for slide_data in slides_data:
        idx = slide_data["slide_index"]
        logger.info("Processing slide %d / %d", idx + 1, len(slides_data))

        # 2a. LLM summarization
        result = process_slide(
            slide_data,
            summary_length=summary_length,
            language=language,
            voice_profile=voice_profile,
        )

        # 2b. TTS synthesis
        transcript = result.get("transcript", "")
        if transcript:
            tts_result = synthesize(
                transcript=transcript,
                language=language,
                output_dir=slide_output_dir,
                slide_index=idx,
            )
            result["audio_base64_mp3"] = tts_result.get("audio_base64_mp3")
            result["tts_engine"] = tts_result.get("engine")
            audio_path = tts_result.get("audio_path")
            if audio_path:
                all_audio_paths.append(audio_path)
                result["audio_filename"] = os.path.basename(audio_path)
        else:
            result["audio_base64_mp3"] = None
            result["tts_engine"] = "none"
            result["audio_filename"] = None

        all_results.append(result)

    # 3. Build ZIP package
    try:
        zip_path = build_output_package(
            source_pptx=pptx_path,
            slides_results=all_results,
            audio_paths=all_audio_paths,
            output_dir=config.OUTPUT_FOLDER,
            session_id=session_id,
        )
        session["zip_path"] = zip_path
        zip_available = True
    except Exception as e:
        logger.error("ZIP build failed: %s", e)
        zip_available = False

    session["results"] = all_results

    # Strip large base64 blobs from JSON response to keep it fast — client already gets audio_base64_mp3
    response_results = []
    for r in all_results:
        r_copy = dict(r)
        # Keep audio_base64_mp3 for inline playback
        response_results.append(r_copy)

    logger.info("Processing complete: session=%s slides=%d", session_id, len(all_results))
    return jsonify({
        "session_id": session_id,
        "results": response_results,
        "zip_available": zip_available,
    })


@app.route("/api/download/<session_id>", methods=["GET"])
def download(session_id: str):
    """Download the output ZIP package."""
    session = SESSIONS.get(session_id)
    if not session:
        abort(404)

    zip_path = session.get("zip_path")
    if not zip_path or not os.path.exists(zip_path):
        abort(404)

    return send_file(
        zip_path,
        as_attachment=True,
        download_name=f"agvs_{session['original_filename'].rsplit('.', 1)[0]}_output.zip",
        mimetype="application/zip",
    )


@app.route("/api/audio/<path:filename>", methods=["GET"])
def serve_audio(filename: str):
    """Serve an audio file from outputs directory."""
    # Only allow safe subdirectory access
    full_path = os.path.join(config.OUTPUT_FOLDER, filename)
    if not os.path.exists(full_path):
        abort(404)
    mimetype = "audio/wav" if filename.endswith(".wav") else "audio/mpeg"
    return send_file(full_path, mimetype=mimetype)


@app.route("/api/status", methods=["GET"])
def status():
    """Health check endpoint."""
    api_key_set = bool(config.GEMINI_API_KEY and config.GEMINI_API_KEY != "your_gemini_api_key_here")
    return jsonify({
        "status": "ok",
        "gemini_api_key_configured": api_key_set,
        "active_sessions": len(SESSIONS),
    })


# ─── Entry Point ─────────────────────────────────────────────────────────────
if __name__ == "__main__":
    print("=" * 58)
    print("  AntiGravity Voice Summarizer (AGVS) Server")
    print("  http://localhost:5000")
    print("=" * 58)
    api_ok = bool(config.GEMINI_API_KEY and config.GEMINI_API_KEY != "your_gemini_api_key_here")
    if not api_ok:
        print("  WARNING: GEMINI_API_KEY not set!")
        print("  Copy .env.example to .env and add your key.")
    print("=" * 58)
    app.run(debug=True, port=5000, host="0.0.0.0")
