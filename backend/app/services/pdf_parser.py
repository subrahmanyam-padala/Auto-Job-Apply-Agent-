import hashlib
import fitz  # PyMuPDF


def compute_file_hash(content: bytes) -> str:
    """Compute SHA-256 hex digest for duplicate resume detection."""
    return hashlib.sha256(content).hexdigest()


def extract_text_from_pdf(content: bytes) -> str:
    """Extract plain text from PDF bytes using PyMuPDF."""
    if not content:
        raise ValueError("Uploaded PDF file is empty.")

    try:
        doc = fitz.open(stream=content, filetype="pdf")
    except Exception as exc:
        raise ValueError(f"Invalid PDF file: {exc}") from exc

    pages_text: list[str] = []
    try:
        for page in doc:
            text = page.get_text("text")
            if text:
                pages_text.append(text.strip())
    finally:
        doc.close()

    full_text = "\n\n".join(pages_text).strip()
    if not full_text:
        raise ValueError("No extractable text found in PDF.")

    return full_text
