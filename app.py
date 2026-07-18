"""
Complex OCR — Handwritten Arabic/Mixed document reader
Engine options: Tesseract (fast, printed) or Ollama vision (accurate, handwritten).
"""

import io, os, threading, uuid, json, base64, urllib.request
from pathlib import Path
from flask import Flask, request, jsonify, render_template, send_file, abort

import fitz                      # PyMuPDF
from PIL import Image, ImageFilter, ImageEnhance
import pytesseract
from docx import Document
from docx.shared import Pt, RGBColor

# Tesseract lookup (printed-text engine): TESSERACT_CMD env override → the
# default Windows install path if it exists → otherwise rely on PATH. Install
# Tesseract-OCR (with Arabic data) and add it to PATH, or set TESSERACT_CMD.
_default_tess = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
_tess = os.environ.get("TESSERACT_CMD") or (_default_tess if os.path.exists(_default_tess) else "")
if _tess:
    pytesseract.pytesseract.tesseract_cmd = _tess

# Ollama vision (accurate handwriting engine) — a local Ollama server, no keys.
OLLAMA_URL   = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2-vision")
PROMPT = (
    "You are an expert Arabic handwriting transcription assistant. "
    "Transcribe ALL text visible in this image exactly as written. "
    "The text may be Arabic, English, or mixed. Preserve paragraph breaks. "
    "Output ONLY the transcribed text, no explanations."
)


def _ollama_available() -> bool:
    try:
        with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


def _ollama_models() -> list:
    try:
        with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=3) as r:
            data = json.loads(r.read())
            return [m["name"] for m in data.get("models", [])]
    except Exception:
        return []


def _ocr_ollama(img_bytes: bytes) -> str:
    b64 = base64.standard_b64encode(img_bytes).decode()
    payload = json.dumps({
        "model": OLLAMA_MODEL,
        "prompt": PROMPT,
        "images": [b64],
        "stream": False,
    }).encode()
    req = urllib.request.Request(
        f"{OLLAMA_URL}/api/generate",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read()).get("response", "").strip()

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024

UPLOAD_DIR = Path(__file__).parent / "uploads"
OUTPUT_DIR = Path(__file__).parent / "outputs"
UPLOAD_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)

JOBS: dict = {}


def _preprocess(img: Image.Image) -> Image.Image:
    # Upscale to at least 2400px wide for better OCR accuracy
    if img.width < 2400:
        scale = 2400 / img.width
        img = img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)
    img = img.convert("L")
    img = ImageEnhance.Contrast(img).enhance(2.0)
    img = img.filter(ImageFilter.SHARPEN)
    return img


def _ocr_image(img_bytes: bytes) -> str:
    img = Image.open(io.BytesIO(img_bytes))
    img = _preprocess(img)
    return pytesseract.image_to_string(img, lang="ara+eng", config="--psm 6 --oem 3")


def _pdf_to_images(pdf_path: Path):
    """Yield (page_num, img_bytes) — use embedded image if available, else render at 300 DPI."""
    doc = fitz.open(str(pdf_path))
    mat = fitz.Matrix(300 / 72, 300 / 72)
    for i, page in enumerate(doc):
        embedded = page.get_images()
        if embedded:
            xref = embedded[0][0]
            base = doc.extract_image(xref)
            yield i + 1, base["image"]
        else:
            pix = page.get_pixmap(matrix=mat, alpha=False)
            yield i + 1, pix.tobytes("png")
    doc.close()


def _build_docx(pages: list) -> bytes:
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Arial"
    style.font.size = Pt(12)
    for i, p in enumerate(pages):
        if i > 0:
            doc.add_page_break()
        h = doc.add_heading(f"Page {p['page']}", level=2)
        if h.runs:
            h.runs[0].font.color.rgb = RGBColor(0x76, 0xA8, 0x2F)
        para = doc.add_paragraph(p["text"])
        if para.runs:
            para.runs[0].font.name = "Arial"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _run_job(job_id: str, pdf_path: Path, original_name: str):
    job = JOBS[job_id]
    job["status"] = "running"
    engine = job.get("engine", "tesseract")
    pages_out = []
    try:
        images = list(_pdf_to_images(pdf_path))
        job["total"] = len(images)

        for page_num, img_bytes in images:
            job["current"] = page_num
            job["status_text"] = f"Reading page {page_num} of {len(images)}..."
            if engine == "ollama":
                text = _ocr_ollama(img_bytes)
            else:
                text = _ocr_image(img_bytes)
            pages_out.append({"page": page_num, "text": text})

        job["status_text"] = "Building Word document..."
        docx_bytes = _build_docx(pages_out)
        stem = Path(original_name).stem
        out_path = OUTPUT_DIR / f"{stem}_transcribed_{job_id[:8]}.docx"
        out_path.write_bytes(docx_bytes)

        job["pages"]       = pages_out
        job["docx_path"]   = str(out_path)
        job["status"]      = "done"
        job["status_text"] = "Done!"

    except Exception as exc:
        job["status"]      = "error"
        job["error"]       = str(exc)
        job["status_text"] = f"Error: {exc}"


# ── Routes ────────────────────────────────────────────────────────────────────
@app.route("/")
def index():
    ollama_ok     = _ollama_available()
    ollama_models = _ollama_models() if ollama_ok else []
    return render_template("index.html",
                           ollama_ok=ollama_ok,
                           ollama_models=ollama_models,
                           ollama_model=OLLAMA_MODEL)


@app.route("/upload", methods=["POST"])
def upload():
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"error": "No file"}), 400

    engine = request.form.get("engine", "tesseract")
    if engine == "ollama" and not _ollama_available():
        return jsonify({"error": "Ollama is not running"}), 400

    job_id = uuid.uuid4().hex
    dest   = UPLOAD_DIR / f"{job_id}_{f.filename}"
    f.save(str(dest))

    JOBS[job_id] = {
        "status": "queued", "status_text": "Queued...",
        "current": 0, "total": 0, "pages": [],
        "docx_path": None, "error": None,
        "engine": engine,
    }
    threading.Thread(target=_run_job, args=(job_id, dest, f.filename), daemon=True).start()
    return jsonify({"job_id": job_id})


@app.route("/status/<job_id>")
def status(job_id):
    job = JOBS.get(job_id)
    if not job:
        abort(404)
    return jsonify({
        "status":      job["status"],
        "status_text": job.get("status_text", ""),
        "current":     job.get("current", 0),
        "total":       job.get("total", 0),
        "error":       job.get("error"),
        "pages":       job.get("pages", []) if job["status"] == "done" else [],
    })


@app.route("/download/<job_id>")
def download(job_id):
    job = JOBS.get(job_id)
    if not job or job["status"] != "done":
        abort(404)
    path = Path(job["docx_path"])
    return send_file(str(path), as_attachment=True, download_name=path.name)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5006))
    host = os.environ.get("HOST", "0.0.0.0")
    print(f"Complex OCR running on http://{host}:{port}")
    print(f"Tesseract: {pytesseract.get_tesseract_version()}")
    try:
        from waitress import serve
        serve(app, host=host, port=port, threads=4)
    except ImportError:
        app.run(host=host, port=port, debug=False, threaded=True)
