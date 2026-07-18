# Handwriting OCR (Arabic)

A Flask web app that reads **handwritten Arabic** from scanned PDFs/images and
turns it into editable Word text. It offers two engines:

- **Tesseract** — fast, best for *printed* text.
- **Ollama vision** (a local vision LLM, e.g. `llama3.2-vision`) — much more
  accurate for *handwriting*.

Built for a translation office that receives handwritten Arabic documents and
needs them as editable text. Everything runs **locally** — no cloud, no keys.

## Screenshot

![Handwriting OCR](docs/screenshot.png)

## Features

- **Handwritten Arabic → editable Word**.
- **Two engines** — pick speed (Tesseract) or accuracy (Ollama vision).
- **PDF and image** input; PyMuPDF renders pages for OCR.
- **Runs locally** — documents never leave your machine.

## Requirements

- Python 3.9+
- Packages in [`requirements.txt`](requirements.txt)
- **Tesseract OCR** (for the fast engine) and/or **Ollama** (for handwriting)

### Tesseract (printed-text engine)

Install Tesseract with Arabic data, then either add it to `PATH` or set
`TESSERACT_CMD` to `tesseract.exe`. On Windows the default install path is
detected automatically.

- Windows: [UB-Mannheim build](https://github.com/UB-Mannheim/tesseract/wiki) (tick Arabic)
- macOS: `brew install tesseract tesseract-lang`
- Linux: `sudo apt install tesseract-ocr tesseract-ocr-ara`

### Ollama (handwriting engine)

Install [Ollama](https://ollama.com), then pull a vision model:

```bash
ollama pull llama3.2-vision
```

The app talks to Ollama at `http://127.0.0.1:11434` by default. Override with
`OLLAMA_URL` and `OLLAMA_MODEL` if needed.

## Run

```bash
pip install -r requirements.txt
python app.py
```

Open **http://127.0.0.1:5006**, upload a document, choose an engine, download
the Word result.

## License

MIT
