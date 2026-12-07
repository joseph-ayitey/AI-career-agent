"""Export documents to PDF and DOCX (spec F4).

ATS-friendly on purpose: one column, real text (no images or text boxes), no tables,
standard section headings, a common font.
"""

import io
import os

from docx import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt
from fpdf import FPDF

FONT_DIR = "/usr/share/fonts/truetype/dejavu"


def render_docx(blocks: list[dict]) -> bytes:
    doc = DocxDocument()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)
    for b in blocks:
        kind, text = b["kind"], b["text"]
        if kind == "name":
            p = doc.add_paragraph()
            run = p.add_run(text)
            run.bold = True
            run.font.size = Pt(18)
        elif kind == "heading":
            doc.add_heading(text, level=2)
        elif kind == "bullet":
            doc.add_paragraph(text, style="List Bullet")
        elif kind == "role":
            p = doc.add_paragraph()
            p.add_run(text).bold = True
        else:
            p = doc.add_paragraph(text)
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


class _Pdf(FPDF):
    def __init__(self) -> None:
        super().__init__(format="A4")
        self.set_margins(18, 16, 18)
        self.set_auto_page_break(True, margin=16)
        regular = os.path.join(FONT_DIR, "DejaVuSans.ttf")
        bold = os.path.join(FONT_DIR, "DejaVuSans-Bold.ttf")
        if os.path.exists(regular) and os.path.exists(bold):
            self.add_font("Body", "", regular)
            self.add_font("Body", "B", bold)
            self.family_name, self.unicode_ok = "Body", True
        else:  # core font: Latin-1 only (covers Spanish and Catalan)
            self.family_name, self.unicode_ok = "Helvetica", False

    def clean(self, text: str) -> str:
        if self.unicode_ok:
            return text
        text = (
            text.replace("–", "-")
            .replace("·", "-")
            .replace("’", "'")
            .replace("“", '"')
            .replace("”", '"')
        )
        return text.encode("latin-1", "replace").decode("latin-1")


def render_pdf(blocks: list[dict]) -> bytes:
    pdf = _Pdf()
    pdf.add_page()
    width = pdf.w - pdf.l_margin - pdf.r_margin
    for b in blocks:
        kind, text = b["kind"], pdf.clean(b["text"])
        pdf.set_x(pdf.l_margin)
        if kind == "name":
            pdf.set_font(pdf.family_name, "B", 18)
            pdf.multi_cell(width, 9, text)
        elif kind == "heading":
            pdf.ln(3)
            pdf.set_font(pdf.family_name, "B", 12)
            pdf.multi_cell(width, 7, text.upper())
            y = pdf.get_y()
            pdf.line(pdf.l_margin, y, pdf.l_margin + width, y)
            pdf.ln(1.5)
        elif kind == "role":
            pdf.ln(1)
            pdf.set_font(pdf.family_name, "B", 10.5)
            pdf.multi_cell(width, 5.5, text)
        elif kind == "bullet":
            pdf.set_font(pdf.family_name, "", 10.5)
            pdf.set_x(pdf.l_margin + 4)
            pdf.multi_cell(width - 4, 5.5, ("• " if pdf.unicode_ok else "- ") + text)
        elif kind == "paragraph":
            pdf.set_font(pdf.family_name, "", 10.5)
            pdf.multi_cell(width, 5.5, text)
            pdf.ln(2)
        else:
            pdf.set_font(pdf.family_name, "", 10.5)
            pdf.multi_cell(width, 5.5, text)
            pdf.ln(1)
    return bytes(pdf.output())
