"""Ekstraktor materi ajar multi-format & pembersih konteks mendalam.

Mendukung:
- `.pdf` (PyMuPDF/fitz): teks per halaman + fallback render 150 DPI base64 PNG
  (maks 3 halaman pertama) bila PDF berupa hasil pindai (< 80 karakter teks).
- `.docx` (python-docx): paragraf dan tabel sesuai urutan kemunculannya.
- `.pptx` (python-pptx): teks seluruh slide beserta catatan pembicara (notes).
- `.jpg`, `.jpeg`, `.png`, `.webp`: dikodekan menjadi base64 data URI.
- `.txt`, `.md`: baca langsung UTF-8.
"""

from __future__ import annotations

import base64
import io
import mimetypes
import re
from collections import Counter
from pathlib import Path
from typing import Any

import docx
import pymupdf
from docx.document import Document as DocxDocument
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table as DocxTable
from docx.text.paragraph import Paragraph as DocxParagraph
from PIL import Image as PilImage
from pptx import Presentation

MAX_CONTEXT_CHARS = 6_000
_MIN_PDF_TEXT_CHARS = 80
_MAX_SCANNED_PAGES = 3
_SCAN_RENDER_DPI = 150

_IMAGE_SUFFIXES = frozenset({".jpg", ".jpeg", ".png", ".webp"})
_TEXT_SUFFIXES = frozenset({".txt", ".md"})
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\uFFFD]")
_MULTI_SPACE_RE = re.compile(r"[ \t]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_PAGE_NUMBER_RE = re.compile(r"^\s*(?:halaman|hal\.?|page)?\s*\d+\s*(?:/\s*\d+)?\s*$", re.I)


def _strip_repeated_headers_footers(pages: list[str]) -> list[str]:
    """Hapus baris header/footer yang berulang di >= 50% halaman."""
    if len(pages) < 3:
        return pages

    edge_counts: Counter[str] = Counter()
    for page in pages:
        lines = [ln.strip() for ln in page.splitlines() if ln.strip()]
        if not lines:
            continue
        for candidate in (lines[0], lines[-1]):
            if len(candidate) <= 100:
                edge_counts[candidate] += 1

    threshold = max(2, len(pages) // 2)
    repeated = {line for line, count in edge_counts.items() if count >= threshold}
    if not repeated:
        return pages

    cleaned_pages: list[str] = []
    for page in pages:
        kept = [
            ln
            for ln in page.splitlines()
            if ln.strip() not in repeated and not _PAGE_NUMBER_RE.match(ln)
        ]
        cleaned_pages.append("\n".join(kept))
    return cleaned_pages


def _clean_text(raw: str) -> str:
    """Bersihkan karakter rusak, spasi berlebih, dan baris kosong beruntun."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL_RE.sub("", text)
    lines = [_MULTI_SPACE_RE.sub(" ", ln).strip() for ln in text.splitlines()]
    joined = "\n".join(lines)
    return _MULTI_NEWLINE_RE.sub("\n\n", joined).strip()


def _trim_relevant_context(text: str, max_chars: int = MAX_CONTEXT_CHARS) -> str:
    """Batasi konteks hingga `max_chars` dengan menjaga awal & akhir dokumen."""
    if len(text) <= max_chars:
        return text
    # Ambil 75% dari bagian awal (definisi & isi utama) + 25% bagian akhir (rangkuman).
    head_len = int(max_chars * 0.75)
    tail_len = max_chars - head_len - 40
    head = text[:head_len].rsplit(" ", 1)[0]
    tail = text[-tail_len:].split(" ", 1)[-1]
    return f"{head}\n\n[... bagian tengah dipersingkat ...]\n\n{tail}"


def _parse_pdf(path: Path) -> dict[str, Any]:
    pages_text: list[str] = []
    images_b64: list[str] = []

    with pymupdf.open(path) as doc:
        page_count = doc.page_count
        for page in doc:
            pages_text.append(page.get_text("text") or "")

        cleaned_pages = _strip_repeated_headers_footers(pages_text)
        combined = _clean_text("\n\n".join(cleaned_pages))

        # PDF hasil scan (< 80 karakter): render maks 3 halaman pertama ke PNG 150 DPI.
        is_scanned = len(combined) < _MIN_PDF_TEXT_CHARS
        if is_scanned:
            zoom = _SCAN_RENDER_DPI / 72.0
            matrix = pymupdf.Matrix(zoom, zoom)
            for idx in range(min(_MAX_SCANNED_PAGES, page_count)):
                pix = doc[idx].get_pixmap(matrix=matrix, alpha=False)
                png_bytes = pix.tobytes("png")
                b64 = base64.b64encode(png_bytes).decode("ascii")
                images_b64.append(f"data:image/png;base64,{b64}")

    return {
        "source_file": path.name,
        "file_type": "pdf",
        "is_scanned": is_scanned,
        "page_count": page_count,
        "text": _trim_relevant_context(combined),
        "images_base64": images_b64,
    }


def _iter_docx_blocks(document: DocxDocument):
    """Iterasi paragraf dan tabel DOCX sesuai urutan aslinya di dokumen."""
    body = document.element.body
    for child in body.iterchildren():
        if isinstance(child, CT_P):
            yield DocxParagraph(child, document)
        elif isinstance(child, CT_Tbl):
            yield DocxTable(child, document)


def _parse_docx(path: Path) -> dict[str, Any]:
    document = docx.Document(path)
    parts: list[str] = []

    for block in _iter_docx_blocks(document):
        if isinstance(block, DocxParagraph):
            txt = block.text.strip()
            if txt:
                parts.append(txt)
        elif isinstance(block, DocxTable):
            rows_txt: list[str] = []
            for row in block.rows:
                cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
                if any(cells):
                    rows_txt.append(" | ".join(cells))
            if rows_txt:
                parts.append("[Tabel]\n" + "\n".join(rows_txt))

    combined = _clean_text("\n\n".join(parts))
    return {
        "source_file": path.name,
        "file_type": "docx",
        "is_scanned": False,
        "page_count": 1,
        "text": _trim_relevant_context(combined),
        "images_base64": [],
    }


def _parse_pptx(path: Path) -> dict[str, Any]:
    prs = Presentation(path)
    slides_parts: list[str] = []

    for slide_num, slide in enumerate(prs.slides, start=1):
        lines: list[str] = [f"--- Slide {slide_num} ---"]
        for shape in slide.shapes:
            if shape.has_text_frame:
                txt = shape.text_frame.text.strip()
                if txt:
                    lines.append(txt)
            if shape.has_table:
                for row in shape.table.rows:
                    cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                    if any(cells):
                        lines.append(" | ".join(cells))

        if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                lines.append(f"[Catatan Pembicara]: {notes}")

        if len(lines) > 1:
            slides_parts.append("\n".join(lines))

    combined = _clean_text("\n\n".join(slides_parts))
    return {
        "source_file": path.name,
        "file_type": "pptx",
        "is_scanned": False,
        "page_count": len(prs.slides),
        "text": _trim_relevant_context(combined),
        "images_base64": [],
    }


def _parse_image(path: Path) -> dict[str, Any]:
    raw = path.read_bytes()
    with PilImage.open(io.BytesIO(raw)) as img:
        img.verify()

    mime, _ = mimetypes.guess_type(path.name)
    mime = mime or "image/png"
    b64 = base64.b64encode(raw).decode("ascii")
    return {
        "source_file": path.name,
        "file_type": path.suffix.lstrip(".").lower(),
        "is_scanned": True,
        "page_count": 1,
        "text": "",
        "images_base64": [f"data:{mime};base64,{b64}"],
    }


def _parse_text(path: Path) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    combined = _clean_text(raw)
    return {
        "source_file": path.name,
        "file_type": path.suffix.lstrip(".").lower(),
        "is_scanned": False,
        "page_count": 1,
        "text": _trim_relevant_context(combined),
        "images_base64": [],
    }


def parse_teaching_material(file_path: str | Path) -> dict[str, Any]:
    """Ekstrak teks dan/atau halaman gambar base64 dari berkas materi ajar guru.

    Format didukung: `.pdf`, `.docx`, `.pptx`, `.jpg`, `.jpeg`, `.png`,
    `.webp`, `.txt`, `.md`.
    """
    path = Path(file_path)
    if not path.exists() or not path.is_file():
        raise FileNotFoundError(f"Berkas materi tidak ditemukan: {path}")

    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _parse_pdf(path)
    if suffix == ".docx":
        return _parse_docx(path)
    if suffix == ".pptx":
        return _parse_pptx(path)
    if suffix in _IMAGE_SUFFIXES:
        return _parse_image(path)
    if suffix in _TEXT_SUFFIXES:
        return _parse_text(path)

    raise ValueError(
        f"Format berkas '{suffix}' belum didukung. Gunakan PDF, DOCX, PPTX, "
        "JPG/PNG/WEBP, TXT, atau MD."
    )
