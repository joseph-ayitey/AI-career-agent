"""Turn an uploaded CV (PDF or DOCX) into plain text.

The file type is decided from the file's own bytes, not its name or the browser's
content type, so a renamed file cannot get past the check.
"""

import io
import zipfile


class CvTextError(Exception):
    """The file could not be read. `label` is a short code safe to store and show."""

    def __init__(self, label: str) -> None:
        super().__init__(label)
        self.label = label


def detect_type(data: bytes) -> str | None:
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                if "word/document.xml" in zf.namelist():
                    return "docx"
        except zipfile.BadZipFile:
            return None
    return None


def extract_text(data: bytes, file_type: str) -> str:
    try:
        text = _pdf_text(data) if file_type == "pdf" else _docx_text(data)
    except CvTextError:
        raise
    except Exception as exc:  # parsers raise many types on broken files
        raise CvTextError("unreadable_file") from exc
    text = "\n".join(line.rstrip() for line in text.splitlines()).strip()
    if len(text) < 50:
        # Usually a scanned CV (an image with no text layer).
        raise CvTextError("no_text_found")
    return text


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise CvTextError("encrypted_file")
    return "\n\n".join(page.extract_text() or "" for page in reader.pages)


def _docx_text(data: bytes) -> str:
    from docx import Document

    doc = Document(io.BytesIO(data))
    parts = [p.text for p in doc.paragraphs]
    # Many CV templates put whole sections inside tables.
    for table in doc.tables:
        for row in table.rows:
            cells = []
            for cell in row.cells:
                if cell.text and cell.text not in cells:  # merged cells repeat
                    cells.append(cell.text)
            parts.append(" | ".join(cells))
    return "\n".join(parts)
