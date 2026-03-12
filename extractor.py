"""
AGVS Extractor — Pulls text, notes, and metadata from PPTX, PDF, and DOCX.
"""
import os
import re
from pptx import Presentation
import fitz  # PyMuPDF
import docx  # python-docx

def extract_document(file_path: str, ext: str) -> list[dict]:
    """
    Extract data from a supported document.
    Returns a list of dicts, one per simulated "slide" or "page":
    {
        slide_index: int,
        title: str,
        body_text: str,
        notes_text: str,
        slide_text: str   # combined, max 2000 chars
    }
    """
    ext = ext.lower().replace(".", "")
    if ext in ["pptx", "ppt"]:
        return _extract_pptx(file_path)
    elif ext == "pdf":
        return _extract_pdf(file_path)
    elif ext in ["docx", "doc"]:
        return _extract_docx(file_path)
    else:
        raise ValueError(f"Unsupported extension: {ext}")

# ─── PPTX Extraction ──────────────────────────────────────────────────────────

def _extract_pptx(pptx_path: str) -> list[dict]:
    prs = Presentation(pptx_path)
    slides_data = []
    for idx, slide in enumerate(prs.slides):
        title = _get_title(slide)
        body_text = _get_body_text(slide)
        notes_text = _get_notes_text(slide)

        combined = f"Title: {title}\n\n{body_text}"
        if notes_text:
            combined += f"\n\nSpeaker Notes:\n{notes_text}"

        slide_text = combined[:2000] if len(combined) > 2000 else combined
        slides_data.append({
            "slide_index": idx,
            "title": title,
            "body_text": body_text,
            "notes_text": notes_text,
            "slide_text": slide_text,
        })
    return slides_data

def _get_title(slide) -> str:
    try:
        if slide.shapes.title and slide.shapes.title.has_text_frame:
            return slide.shapes.title.text_frame.text.strip()
    except Exception:
        pass
    return "Untitled Slide"

def _get_body_text(slide) -> str:
    parts = []
    for shape in slide.shapes:
        try:
            if shape == slide.shapes.title:
                continue
        except Exception:
            pass
        if shape.has_text_frame:
            for para in shape.text_frame.paragraphs:
                line = para.text.strip()
                if line:
                    indent = "  " * (para.level or 0)
                    parts.append(f"{indent}{line}")
    return "\n".join(parts)

def _get_notes_text(slide) -> str:
    try:
        notes_slide = slide.notes_slide
        tf = notes_slide.notes_text_frame
        lines = [p.text.strip() for p in tf.paragraphs if p.text.strip()]
        return "\n".join(lines)
    except Exception:
        return ""

def update_slide_notes(pptx_path: str, slides_results: list[dict], out_path: str):
    """Write transcript + warnings back into speaker notes of each PPTX slide."""
    prs = Presentation(pptx_path)
    for result in slides_results:
        idx = result.get("slide_index", 0)
        if idx >= len(prs.slides):
            continue
        slide = prs.slides[idx]
        warnings = result.get("warnings", [])
        transcript = result.get("transcript", "")
        safety_exp = result.get("safety_explanation", "")

        note_lines = []
        if warnings:
            note_lines.append("⚠️ WARNINGS: " + ", ".join(warnings).upper())
            if safety_exp:
                note_lines.append(f"SAFETY: {safety_exp}")
            note_lines.append("")

        note_lines.append("=== AGVS SUMMARY ===")
        note_lines.append(result.get("summary_text", ""))
        note_lines.append("")
        note_lines.append("=== TRANSCRIPT ===")
        note_lines.append(transcript)
        note_lines.append("")
        note_lines.append(f"Confidence: {result.get('aggregate_confidence', 0):.0%}")

        full_notes = "\n".join(note_lines)
        try:
            notes_slide = slide.notes_slide
            tf = notes_slide.notes_text_frame
            for p in tf.paragraphs:
                for run in p.runs:
                    run.text = ""
            tf.text = full_notes
        except Exception:
            pass
    prs.save(out_path)

# ─── PDF Extraction ───────────────────────────────────────────────────────────

def _extract_pdf(pdf_path: str) -> list[dict]:
    doc = fitz.open(pdf_path)
    slides_data = []
    for idx, page in enumerate(doc):
        text = page.get_text("text").strip()
        # Truncate to 2000 chars to keep within LLM prompt limits
        slide_text = text[:2000] if len(text) > 2000 else text
        title = f"Page {idx + 1}"
        slides_data.append({
            "slide_index": idx,
            "title": title,
            "body_text": text,
            "notes_text": "",
            "slide_text": slide_text,
        })
    doc.close()
    return slides_data

# ─── DOCX Extraction ──────────────────────────────────────────────────────────

def _extract_docx(docx_path: str) -> list[dict]:
    """Chunks the word document roughly every ~1500 chars (approx 1 page/slide)."""
    doc = docx.Document(docx_path)
    slides_data = []
    current_chunk = []
    current_length = 0
    chunk_idx = 0

    for para in doc.paragraphs:
        p_text = para.text.strip()
        if not p_text:
            continue
        current_chunk.append(p_text)
        current_length += len(p_text)

        if current_length >= 1500:
            combined = "\n".join(current_chunk)
            slides_data.append({
                "slide_index": chunk_idx,
                "title": f"Section {chunk_idx + 1}",
                "body_text": combined,
                "notes_text": "",
                "slide_text": combined[:2000],
            })
            chunk_idx += 1
            current_chunk = []
            current_length = 0

    if current_chunk:
        combined = "\n".join(current_chunk)
        slides_data.append({
            "slide_index": chunk_idx,
            "title": f"Section {chunk_idx + 1}",
            "body_text": combined,
            "notes_text": "",
            "slide_text": combined[:2000],
        })

    return slides_data
