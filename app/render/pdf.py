"""Penyusunan PDF dari data yang sudah jadi.

Tidak ada keputusan bisnis di sini: tidak ada perhitungan nilai, tidak ada
pemanggilan model, tidak ada pembacaan berkas. Modul ini hanya menata teks,
tabel, diagram, dan gambar menjadi halaman A4 yang bisa dicetak.

Reportlab dipakai langsung, bukan mesin render HTML. Konsekuensinya gaya
ditulis sebagai kode, bukan CSS. Imbalannya: hasil deterministik, tanpa
pustaka grafis sistem, identik di Windows dan Linux, dan tinggi setiap
elemen diketahui sebelum halaman disusun sehingga tidak ada tabel yang
terpotong di tengah.
"""

from __future__ import annotations

import io
import re
from xml.sax.saxutils import escape

import pymupdf
from PIL import Image as PilImage
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    Image,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.domain.documents import (
    AiUsageEvidenceDocument,
    AiUsageHighlight,
    IllustrationImage,
    MaterialDocument,
    PlagiarismEvidenceDocument,
    PlagiarismHighlight,
    ReportDocument,
    ReviewDocument,
    SumberRujukan,
)
from app.domain.schemas import (
    DiagramSpec,
    IstilahItem,
    MaterialSection,
    ReviewSection,
    TableSpec,
)
from app.engines.diagrams import build_layout, split_flowchart_pages
from app.render import theme
from app.render.flowables import DiagramFlowable, NumberedCanvas, footer_label

_MAX_IMAGE_HEIGHT = 210.0
_ILLEGAL_XML_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_PARA_BREAK_RE = re.compile(r"(?:\r?\n){2,}")


def _esc(text: object, *, attr: bool = False) -> str:
    """Bersihkan karakter kontrol XML ilegal lalu escape untuk ReportLab."""
    cleaned = _ILLEGAL_XML_RE.sub("", str(text or ""))
    if attr:
        return escape(cleaned, {'"': "&quot;"})
    return escape(cleaned)


def _p(text: str, style=theme.BODY) -> Paragraph:
    return Paragraph(_esc(text), style)


def _canvas_factory(label: str, title: str):
    class _Canvas(NumberedCanvas):
        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            self.footer_label = label
            self.document_label = title

    return _Canvas


def _doc_template(buffer: io.BytesIO) -> SimpleDocTemplate:
    return SimpleDocTemplate(
        buffer,
        pagesize=(theme.PAGE_WIDTH, theme.PAGE_HEIGHT),
        leftMargin=theme.PAGE_MARGIN,
        rightMargin=theme.PAGE_MARGIN,
        topMargin=theme.PAGE_MARGIN,
        bottomMargin=64,
        title="PATH-AI",
        author="PATH-AI",
        subject="Dokumen pembelajaran",
        creator="PATH-AI",
    )


def _title_block(judul: str, subjudul: str | None, story: list) -> None:
    story.append(_p(judul, theme.TITLE))
    if subjudul:
        story.append(_p(subjudul, theme.SUBTITLE))
    story.append(Spacer(1, 4))
    story.append(
        HRFlowable(
            width="100%",
            thickness=1.4,
            color=theme.ACCENT,
            spaceBefore=2,
            spaceAfter=12,
        )
    )


def _meta_block(rows: list[tuple[str, str]]) -> Table:
    data = [
        [
            Paragraph(escape(label), theme.SMALL),
            Paragraph(escape(value or "—"), theme.BODY),
        ]
        for label, value in rows
    ]
    table = Table(data, colWidths=[38 * mm, theme.CONTENT_WIDTH - 38 * mm])
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("LEFTPADDING", (0, 0), (0, -1), 0),
            ]
        )
    )
    return table


def _question_box(pertanyaan: str) -> Table:
    inner = Paragraph(escape(pertanyaan), theme.BODY)
    table = Table([[inner]], colWidths=[theme.CONTENT_WIDTH])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), theme.SOFT),
                ("BOX", (0, 0), (-1, -1), 0.6, theme.RULE),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
                ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                ("TOPPADDING", (0, 0), (-1, -1), 9),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
            ]
        )
    )
    return table


def _table_header(kolom: list[str], center_columns: set[int]) -> list[Paragraph]:
    """Sel header tabel; kolom bernomor digambar rata tengah."""
    return [
        Paragraph(
            escape(str(name)),
            theme.TABLE_HEADER_CENTER if index in center_columns else theme.TABLE_HEADER,
        )
        for index, name in enumerate(kolom)
    ]


def _cell_style(index: int, center_columns: set[int], small_columns: set[int]):
    """Pilih gaya sel: kolom kecil menang atas kolom tengah, sisanya biasa."""
    if index in small_columns:
        return theme.TABLE_CELL_TINY
    if index in center_columns:
        return theme.TABLE_CELL_CENTER
    return theme.TABLE_CELL


def _table_body(
    baris: list[list[str]],
    center_columns: set[int],
    small_columns: set[int],
) -> list[list[Paragraph]]:
    """Sel isi tabel, dengan gaya berbeda menurut jenis kolomnya."""
    body: list[list[Paragraph]] = []
    for row in baris:
        cells: list[Paragraph] = []
        for index, cell in enumerate(row):
            style = _cell_style(index, center_columns, small_columns)
            cells.append(Paragraph(escape(str(cell)), style))
        body.append(cells)
    return body


def _column_widths(kolom: list[str], lebar: list[float] | None) -> list[float]:
    """Lebar kolom proporsional; jatuh ke lebar rata bila proporsi tak cocok."""
    if lebar and len(lebar) == len(kolom):
        total = sum(lebar) or 1.0
        return [theme.CONTENT_WIDTH * (value / total) for value in lebar]
    return [theme.CONTENT_WIDTH / len(kolom)] * len(kolom)


def _data_table_style() -> TableStyle:
    """Gaya tabel data: header berwarna dan baris selang-seling."""
    return TableStyle(
        [
            ("BACKGROUND", (0, 0), (-1, 0), theme.ACCENT),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ALIGN", (0, 0), (-1, 0), "LEFT"),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("LINEBELOW", (0, 0), (-1, -2), 0.4, theme.RULE),
            ("LINEBELOW", (0, -1), (-1, -1), 0.8, theme.RULE),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, theme.SOFT]),
        ]
    )


def _data_table(
    kolom: list[str],
    baris: list[list[str]],
    *,
    lebar: list[float] | None = None,
    tengah: list[int] | None = None,
    kecil: list[int] | None = None,
) -> Table:
    """Tabel data dengan header yang berulang di setiap halaman."""
    center_columns = set(tengah or [])
    small_columns = set(kecil or [])

    header = _table_header(kolom, center_columns)
    body = _table_body(baris, center_columns, small_columns)
    widths = _column_widths(kolom, lebar)

    table = Table([header, *body], colWidths=widths, repeatRows=1)
    table.setStyle(_data_table_style())
    return table


def _spec_table(spec: TableSpec) -> list:
    parts: list = [Spacer(1, 6)]
    if spec.judul:
        parts.append(_p(spec.judul, theme.SMALL))
        parts.append(Spacer(1, 3))
    parts.append(_data_table(spec.kolom, spec.baris))
    parts.append(Spacer(1, 8))
    return parts


def _image_flowable(image: bytes, max_width: float) -> Image | None:
    """Bungkus byte gambar menjadi Image dengan ukuran yang muat di halaman.

    Isinya bisa JPEG atau PNG; keduanya dibaca lewat PIL untuk mengetahui
    ukurannya, lalu ditempelkan apa adanya.
    """
    if not image:
        return None
    try:
        with PilImage.open(io.BytesIO(image)) as probe:
            pixel_w, pixel_h = probe.size
    except Exception:  # gambar rusak tidak boleh mematikan dokumen
        return None

    if pixel_w <= 0 or pixel_h <= 0:
        return None

    width = max_width
    height = width * pixel_h / pixel_w
    if height > _MAX_IMAGE_HEIGHT:
        height = _MAX_IMAGE_HEIGHT
        width = height * pixel_w / pixel_h

    try:
        return Image(io.BytesIO(image), width=width, height=height)
    except Exception:  # gambar rusak tidak boleh mematikan dokumen
        return None


def _question_section(pertanyaan: str) -> list:
    """Blok pertanyaan pemicu: label, kotak, dan jeda sesudahnya."""
    return [
        _p("Pertanyaan", theme.SMALL),
        Spacer(1, 3),
        _question_box(pertanyaan),
        Spacer(1, 10),
    ]


def _section_style(pal: theme.ThemePalette) -> ParagraphStyle:
    return ParagraphStyle(
        f"section_{pal.nama}",
        parent=theme.SECTION,
        textColor=pal.accent,
    )


def _material_header_block(
    judul: str,
    subjudul: str | None,
    pal: theme.ThemePalette,
    story: list,
) -> None:
    """Variasikan kepala PDF materi sesuai gaya tema agar tidak membosankan."""
    if pal.header_style == "banner":
        title_s = ParagraphStyle(
            "banner_title", parent=theme.TITLE, textColor=theme.WHITE, spaceAfter=4
        )
        sub_s = ParagraphStyle(
            "banner_sub", parent=theme.SUBTITLE, textColor=pal.accent_soft
        )
        rows = [[Paragraph(_esc(judul), title_s)]]
        if subjudul:
            rows.append([Paragraph(_esc(subjudul), sub_s)])
        card = Table(rows, colWidths=[theme.CONTENT_WIDTH])
        card.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), pal.accent_dark),
                    ("LEFTPADDING", (0, 0), (-1, -1), 16),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 16),
                    ("TOPPADDING", (0, 0), (0, 0), 14),
                    ("BOTTOMPADDING", (0, -1), (-1, -1), 14),
                ]
            )
        )
        story.extend([card, Spacer(1, 12)])
        return

    if pal.header_style == "stripe":
        title_s = ParagraphStyle(
            "stripe_title", parent=theme.TITLE, textColor=pal.accent_dark, spaceAfter=4
        )
        rows = [[Paragraph(_esc(judul), title_s)]]
        if subjudul:
            rows.append([Paragraph(_esc(subjudul), theme.SUBTITLE)])
        card = Table(rows, colWidths=[theme.CONTENT_WIDTH])
        card.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), pal.soft),
                    ("LINEBEFORE", (0, 0), (0, -1), 4.5, pal.accent),
                    ("LEFTPADDING", (0, 0), (-1, -1), 14),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                    ("TOPPADDING", (0, 0), (0, 0), 10),
                    ("BOTTOMPADDING", (0, -1), (-1, -1), 10),
                ]
            )
        )
        story.extend([card, Spacer(1, 12)])
        return

    if pal.header_style in {"editorial", "split"}:
        badge_s = ParagraphStyle(
            "ed_badge",
            parent=theme.SMALL,
            fontName=theme.FONT_BOLD,
            textColor=pal.accent,
            spaceAfter=4,
        )
        story.append(
            HRFlowable(
                width="100%", thickness=2.2, color=pal.accent, spaceAfter=8
            )
        )
        story.append(Paragraph(_esc(f"MATERI AJAR · {pal.nama.upper()}"), badge_s))
        story.append(_p(judul, theme.TITLE))
        if subjudul:
            story.append(_p(subjudul, theme.SUBTITLE))
        story.append(
            HRFlowable(
                width="36%",
                thickness=1.2,
                color=pal.rule,
                hAlign="LEFT",
                spaceBefore=6,
                spaceAfter=12,
            )
        )
        return

    _title_block(judul, subjudul, story)


def _themed_table_style(pal: theme.ThemePalette) -> TableStyle:
    return TableStyle(
        [
            ("BACKGROUND", (0, 0), (-1, 0), pal.accent),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ALIGN", (0, 0), (-1, 0), "LEFT"),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("LINEBELOW", (0, 0), (-1, -2), 0.4, pal.rule),
            ("LINEBELOW", (0, -1), (-1, -1), 0.8, pal.rule),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, pal.soft]),
        ]
    )


def _spec_table_themed(spec: TableSpec, pal: theme.ThemePalette) -> list:
    parts: list = [Spacer(1, 6)]
    if spec.judul:
        parts.append(_p(spec.judul, theme.SMALL))
        parts.append(Spacer(1, 3))
    header = _table_header(spec.kolom, set())
    body = _table_body(spec.baris, set(), set())
    widths = _column_widths(spec.kolom, None)
    table = Table([header, *body], colWidths=widths, repeatRows=1)
    table.setStyle(_themed_table_style(pal))
    parts.append(table)
    parts.append(Spacer(1, 8))
    return parts


def _isi_section(
    section: MaterialSection,
    index: int,
    pal: theme.ThemePalette | None = None,
) -> list:
    """Satu bagian isi: judul bernomor, paragraf, poin, semua tabel, lalu jeda."""
    active_pal = pal or theme.PALETTES["samudra"]
    sub_head = ParagraphStyle(
        f"sub_{active_pal.nama}",
        parent=theme.BODY,
        fontName=theme.FONT_BOLD,
        fontSize=11,
        textColor=active_pal.accent_dark,
        spaceBefore=8,
        spaceAfter=4,
    )
    block: list = [Paragraph(_esc(f"{index}. {section.judul}"), sub_head)]
    for paragraph in section.paragraf:
        block.append(_p(paragraph, theme.BODY))
    for point in section.poin:
        block.append(Paragraph(_esc(point), theme.BULLET, bulletText="•"))
    for tbl in section.semua_tabel():
        block.extend(_spec_table_themed(tbl, active_pal))
    block.append(Spacer(1, 4))
    return block


def _diagram_block(
    diagram: DiagramSpec, pal: theme.ThemePalette | None = None
) -> list:
    """Blok diagram standar ANSI/ISO; otomatis pecah dengan konektor bila tinggi."""
    pages = (
        split_flowchart_pages(diagram, max_layers=8)
        if diagram.jenis == "alur"
        else [diagram]
    )
    output: list = []
    for part in pages:
        layout = build_layout(part, theme.CONTENT_WIDTH)
        if not layout.boxes:
            continue
        jenis_lbl = (
            "Peta Pikiran"
            if part.jenis == "peta_pikiran"
            else "Diagram Alur (Standar ANSI X3.5 / ISO 5807)"
        )
        block = [_p(jenis_lbl, theme.SMALL), Spacer(1, 4)]
        if part.judul:
            block.append(_p(part.judul, theme.CAPTION))
        block.append(
            DiagramFlowable(
                layout,
                palette=pal,
                max_width=theme.CONTENT_WIDTH,
                max_height=520.0,
            )
        )
        output.extend([KeepTogether(block), Spacer(1, 10)])
    return output


def _ilustrasi_block(
    image: IllustrationImage, pal: theme.ThemePalette | None = None
) -> list:
    """Blok ilustrasi: gambar, keterangan, dan tautan sumber eksplisit bila dari web."""
    flowable = _image_flowable(image.image, theme.CONTENT_WIDTH)
    if flowable is None:
        return []
    active_pal = pal or theme.PALETTES["samudra"]
    block: list = [flowable]
    caption = image.keterangan or image.judul
    if image.sumber_url:
        url_attr = _esc(image.sumber_url, attr=True)
        url_text = _esc(image.sumber_url)
        head = f"{_esc(caption)}<br/>" if caption else ""
        markup = (
            f"{head}Sumber gambar: "
            f'<a href="{url_attr}" color="{active_pal.accent_hex}"><u>{url_text}</u></a>'
        )
        block.append(Paragraph(markup, theme.CAPTION))
    elif caption:
        block.append(_p(caption, theme.CAPTION))
    return [KeepTogether(block)]


def _kesimpulan_block(
    kesimpulan: list[str], pal: theme.ThemePalette | None = None
) -> list:
    """Judul Kesimpulan beserta poin-poin penutupnya."""
    sec_style = _section_style(pal) if pal else theme.SECTION
    block: list = [Paragraph("Kesimpulan", sec_style)]
    for point in kesimpulan:
        block.append(Paragraph(_esc(point), theme.BULLET, bulletText="•"))
    return block


def _sumber_block(
    sumber: list[SumberRujukan], pal: theme.ThemePalette | None = None
) -> list:
    """Daftar tautan sumber nyata & terverifikasi di bagian akhir materi."""
    if not sumber:
        return []
    active_pal = pal or theme.PALETTES["samudra"]
    block: list = [
        Spacer(1, 8),
        Paragraph("Sumber &amp; Referensi", _section_style(active_pal)),
    ]
    for item in sumber:
        judul = _esc(item.judul)
        url_attr = _esc(item.url, attr=True)
        url_text = _esc(item.url)
        markup = (
            f'{judul}<br/><a href="{url_attr}" '
            f'color="{active_pal.accent_hex}"><u>{url_text}</u></a>'
        )
        block.append(Paragraph(markup, theme.BULLET, bulletText="•"))
    return block


def _interleave_visuals(
    section_count: int,
    diagrams: list[DiagramSpec],
    illustrations: list[IllustrationImage],
) -> dict[int, list[tuple[str, object]]]:
    """Sebar diagram & ilustrasi secara alami ke tiap bagian agar tidak generik."""
    buckets: dict[int, list[tuple[str, object]]] = {
        i: [] for i in range(max(1, section_count))
    }
    combined: list[tuple[str, object]] = []
    # Selang-seling ilustrasi & diagram supaya ritme visual terasa dinamis.
    max_len = max(len(illustrations), len(diagrams))
    for i in range(max_len):
        if i < len(illustrations):
            combined.append(("ilustrasi", illustrations[i]))
        if i < len(diagrams):
            combined.append(("diagram", diagrams[i]))

    for idx, item in enumerate(combined):
        target_section = idx % max(1, section_count)
        buckets[target_section].append(item)
    return buckets


def build_material_pdf(document: MaterialDocument) -> bytes:
    """PDF materi dengan tema bervariasi, visual terselip, dan sumber valid."""
    buffer = io.BytesIO()
    story: list = []
    pal = theme.pick_palette(document.tema, seed_text=document.judul)

    _material_header_block(document.judul, document.deskripsi_singkat, pal, story)

    if document.pertanyaan:
        story.extend(_question_section(document.pertanyaan))

    visual_buckets = _interleave_visuals(
        len(document.isi), document.semua_diagram(), document.ilustrasi
    )

    story.append(Paragraph("Isi Materi", _section_style(pal)))
    for index, section in enumerate(document.isi, start=1):
        story.extend(_isi_section(section, index, pal))
        for kind, payload in visual_buckets.get(index - 1, []):
            if kind == "diagram":
                story.extend(_diagram_block(payload, pal))  # type: ignore[arg-type]
            else:
                story.extend(_ilustrasi_block(payload, pal))  # type: ignore[arg-type]

    story.extend(_kesimpulan_block(document.kesimpulan, pal))
    story.extend(_sumber_block(document.sumber, pal))

    template = _doc_template(buffer)
    template.build(
        story,
        canvasmaker=_canvas_factory(footer_label(), document.judul[:60]),
    )
    return buffer.getvalue()


def build_report_pdf(document: ReportDocument) -> bytes:
    """PDF laporan penilaian/kemiripan/indikasi AI dengan kepala tetap."""
    buffer = io.BytesIO()
    story: list = []

    _title_block(document.judul, None, story)

    story.append(
        _meta_block(
            [
                ("Pengajar", document.pengajar),
                ("Mata Pelajaran", document.mata_pelajaran),
                ("Kelas", document.kelas),
                ("Tugas", document.tugas),
            ]
        )
    )
    story.append(Spacer(1, 10))

    story.append(_p("Deskripsi Hasil Analisa", theme.SECTION))
    for paragraph in document.deskripsi:
        story.append(_p(paragraph, theme.BODY))

    if document.baris:
        story.append(Spacer(1, 6))
        story.append(
            _data_table(
                document.kolom,
                document.baris,
                lebar=document.lebar_kolom,
                tengah=document.kolom_tengah,
                kecil=document.kolom_kecil,
            )
        )

    for note in document.catatan:
        story.append(Spacer(1, 6))
        story.append(_p(note, theme.SMALL))

    template = _doc_template(buffer)
    template.build(
        story,
        canvasmaker=_canvas_factory(footer_label(), document.judul[:60]),
    )
    return buffer.getvalue()


def _meta_halaman(document: ReviewDocument) -> str:
    """Keterangan halaman: '39 halaman, dibaca 39' atau hanya jumlahnya."""
    if document.halaman_dokumen <= 0:
        return "—"
    if document.halaman_dibaca and document.halaman_dibaca < document.halaman_dokumen:
        return (
            f"{document.halaman_dokumen} halaman, "
            f"dibaca sampai {document.halaman_dibaca}"
        )
    return f"{document.halaman_dokumen} halaman"


def _poin_block(judul: str, poin: list[str]) -> list:
    """Judul bagian beserta poin-poinnya."""
    block: list = [_p(judul, theme.SECTION)]
    for butir in poin:
        block.append(Paragraph(escape(butir), theme.BULLET, bulletText="•"))
    return block


def _kepala_telaah(document: ReviewDocument) -> list:
    """Meta telaah: dokumen sumber, jumlah halaman, dan fokusnya."""
    return [
        _meta_block(
            [
                ("Dokumen", document.sumber or "—"),
                ("Halaman", _meta_halaman(document)),
                ("Fokus", document.fokus or "Seluruh isi dokumen"),
            ]
        ),
        Spacer(1, 10),
    ]


def _bagian_telaah(bagian: list[ReviewSection]) -> list:
    """Seluruh bagian laporan, bernomor."""
    blok: list = []

    for index, bagian_laporan in enumerate(bagian, start=1):
        blok.append(_p(f"{index}. {bagian_laporan.judul}", theme.BODY))
        for paragraf in bagian_laporan.paragraf:
            blok.append(_p(paragraf, theme.BODY))
        for butir in bagian_laporan.poin:
            blok.append(Paragraph(escape(butir), theme.BULLET, bulletText="•"))
        blok.append(Spacer(1, 4))

    return blok


def _istilah_telaah(istilah: list[IstilahItem]) -> list:
    """Tabel istilah penting beserta artinya menurut dokumen."""
    if not istilah:
        return []

    return [
        Spacer(1, 6),
        _p("Istilah Penting", theme.SECTION),
        _data_table(
            ["Istilah", "Arti menurut dokumen"],
            [[item.nama, item.arti] for item in istilah],
            lebar=[0.26, 0.74],
        ),
    ]


def _cakupan_telaah(document: ReviewDocument) -> list:
    """Tabel kerja dan keterangan apa adanya tentang cakupan pembacaan."""
    blok: list = []

    if document.peta_bagian:
        blok.extend(
            [
                Spacer(1, 10),
                _p("Cakupan Pembacaan", theme.SECTION),
                _data_table(
                    document.kolom_peta,
                    document.peta_bagian,
                    lebar=[0.1, 0.2, 0.5, 0.2],
                    tengah=[0],
                ),
            ]
        )

    for note in document.catatan:
        blok.extend([Spacer(1, 6), _p(note, theme.SMALL)])

    return blok


def build_review_pdf(document: ReviewDocument) -> bytes:
    """PDF telaah dokumen: ringkasan eksekutif, isi, temuan, lalu cakupan."""
    buffer = io.BytesIO()
    story: list = []

    _title_block(document.judul, document.sumber or None, story)
    story.extend(_kepala_telaah(document))

    story.append(_p("Ringkasan Eksekutif", theme.SECTION))
    story.append(_p(document.ringkasan_eksekutif, theme.BODY))

    story.append(_p("Isi Dokumen", theme.SECTION))
    story.extend(_bagian_telaah(document.bagian))

    if document.tabel_perbandingan is not None:
        story.append(_p("Perbandingan", theme.SECTION))
        story.extend(_spec_table(document.tabel_perbandingan))

    if document.diagram is not None:
        story.extend(_diagram_block(document.diagram))

    if document.temuan_utama:
        story.append(Spacer(1, 6))
        story.extend(_poin_block("Temuan Utama", document.temuan_utama))

    if document.keterbatasan:
        story.append(Spacer(1, 6))
        story.extend(_poin_block("Keterbatasan", document.keterbatasan))

    story.extend(_istilah_telaah(document.istilah))
    story.extend(_cakupan_telaah(document))

    template = _doc_template(buffer)
    template.build(
        story,
        canvasmaker=_canvas_factory(footer_label(), document.judul[:60]),
    )
    return buffer.getvalue()


def _split_paragraphs_with_offsets(text: str) -> list[tuple[int, int]]:
    """Pecah teks pada baris kosong (`\\n\\n` atau `\\r\\n\\r\\n`) menjaga offset asli."""
    ranges: list[tuple[int, int]] = []
    pos = 0
    for match in _PARA_BREAK_RE.finditer(text):
        end = match.start()
        if text[pos:end].strip():
            ranges.append((pos, end))
        pos = match.end()
    if pos < len(text) and text[pos:].strip():
        ranges.append((pos, len(text)))
    return ranges


def _highlight_markup(
    text: str, highlights: list[PlagiarismHighlight]
) -> list[str]:
    """Ubah teks asli + daftar sorotan menjadi daftar paragraf XML ReportLab.

    Setiap paragraf dibangun secara mandiri dengan rentang sorotan dipotong ke
    batas paragraf tersebut agar tag `<font>` tidak pernah terbelah melintasi
    batas paragraf.
    """
    ordered = list(
        enumerate(sorted(highlights, key=lambda item: (item.start, item.end)), start=1)
    )
    para_ranges = _split_paragraphs_with_offsets(text)
    if not para_ranges:
        return [_esc("(Jawaban kosong)")]

    blocks: list[str] = []
    for p_start, p_end in para_ranges:
        parts: list[str] = []
        cursor = p_start

        for nomor, item in ordered:
            if item.end <= p_start or item.start >= p_end:
                continue
            start = max(cursor, max(item.start, p_start))
            end = max(start, min(item.end, p_end))
            if start > cursor:
                parts.append(_esc(text[cursor:start]))
            if end > start:
                bg = "#FFCDD2" if item.persentase >= 75.0 else "#FFF59D"
                fg = "#B71C1C" if item.persentase >= 75.0 else "#E65100"
                snippet = _esc(text[start:end])
                tag = _esc(
                    f"[#{nomor} Mirip: {item.mitra_nama} ({item.persentase:.2f}%)]"
                )
                parts.append(
                    f'<font backColor="{bg}">{snippet}</font> '
                    f'<b><font color="{fg}" size="8">{tag}</font></b>'
                )
            cursor = end

        if cursor < p_end:
            parts.append(_esc(text[cursor:p_end]))

        rendered = "".join(parts).strip().replace("\r\n", "\n").replace("\n", "<br/>")
        if rendered:
            blocks.append(rendered)

    return blocks or [_esc("(Jawaban kosong)")]


def _sorotan_table(
    text: str, highlights: list[PlagiarismHighlight]
) -> Table:
    """Tabel ringkasan penanda plagiasi: nomor, mitra, skor, dan kutipan."""
    rows: list[list[Paragraph]] = [
        [
            Paragraph("No", theme.TABLE_HEADER_CENTER),
            Paragraph("Mirip Dengan", theme.TABLE_HEADER),
            Paragraph("Skor", theme.TABLE_HEADER_CENTER),
            Paragraph("Bagian yang Ditandai", theme.TABLE_HEADER),
        ]
    ]
    for nomor, item in enumerate(highlights, start=1):
        kutipan = text[item.start : item.end].strip().replace("\n", " ")
        if len(kutipan) > 180:
            kutipan = kutipan[:177] + "..."
        mitra = f"{item.mitra_nama}\n({item.mitra_email})"
        rows.append(
            [
                Paragraph(f"#{nomor}", theme.TABLE_CELL_CENTER),
                Paragraph(escape(mitra).replace("\n", "<br/>"), theme.TABLE_CELL),
                Paragraph(f"{item.persentase:.2f}%", theme.TABLE_CELL_CENTER),
                Paragraph(escape(kutipan), theme.TABLE_CELL),
            ]
        )

    widths = [
        theme.CONTENT_WIDTH * 0.08,
        theme.CONTENT_WIDTH * 0.28,
        theme.CONTENT_WIDTH * 0.12,
        theme.CONTENT_WIDTH * 0.52,
    ]
    table = Table(rows, colWidths=widths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), theme.ACCENT),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [theme.WHITE, theme.SOFT]),
                ("GRID", (0, 0), (-1, -1), 0.4, theme.RULE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    return table


def build_plagiarism_evidence_pdf(document: PlagiarismEvidenceDocument) -> bytes:
    """PDF bukti per siswa: teks jawaban asli dengan highlight & komentar plagiasi."""
    buffer = io.BytesIO()
    story: list = []

    subjudul = f"{document.mata_pelajaran} — {document.kelas} — {document.tugas}"
    _title_block("Bukti Pemeriksaan Kemiripan Jawaban", subjudul, story)

    story.append(
        _meta_block(
            [
                ("Nama Siswa", document.nama_siswa),
                ("Email", document.email_siswa),
                ("Pengajar", document.pengajar),
                ("Kemiripan Tertinggi", f"{document.persentase_tertinggi:.2f}%"),
                (
                    "Paling Mirip Dengan",
                    document.paling_mirip_dengan or "Tidak ada kemiripan signifikan",
                ),
            ]
        )
    )
    story.append(Spacer(1, 8))

    story.append(_p("Ringkasan Penanda Plagiasi", theme.SECTION))
    if document.sorotan:
        story.append(_sorotan_table(document.teks_asli, document.sorotan))
    else:
        story.append(
            _p(
                "Tidak ditemukan bagian teks yang terdeteksi kemiripan signifikan "
                "dengan siswa lain pada batch ini.",
                theme.BODY,
            )
        )

    story.append(Spacer(1, 8))
    story.append(_p("Jawaban Asli Siswa (Dengan Penanda Highlight)", theme.SECTION))

    for markup in _highlight_markup(document.teks_asli, document.sorotan):
        story.append(Paragraph(markup, theme.BODY))

    story.append(Spacer(1, 10))
    story.append(
        _p(
            "Keterangan warna: sorotan merah muda menandakan kemiripan tinggi "
            "(>=75%), sorotan kuning menandakan kemiripan sedang. Penanda ini "
            "adalah indikasi untuk ditinjau pengajar, bukan bukti mutlak.",
            theme.SMALL,
        )
    )

    template = _doc_template(buffer)
    template.build(
        story,
        canvasmaker=_canvas_factory(
            footer_label(), f"Bukti Kemiripan - {document.nama_siswa}"[:60]
        ),
    )
    return buffer.getvalue()


def _ai_highlight_markup(
    text: str, highlights: list[AiUsageHighlight]
) -> list[str]:
    """Ubah teks asli + sorotan indikasi AI menjadi daftar paragraf XML ReportLab."""
    ordered = list(
        enumerate(sorted(highlights, key=lambda item: (item.start, item.end)), start=1)
    )
    para_ranges = _split_paragraphs_with_offsets(text)
    if not para_ranges:
        return [_esc("(Jawaban kosong)")]

    blocks: list[str] = []
    for p_start, p_end in para_ranges:
        parts: list[str] = []
        cursor = p_start

        for nomor, item in ordered:
            if item.end <= p_start or item.start >= p_end:
                continue
            start = max(cursor, max(item.start, p_start))
            end = max(start, min(item.end, p_end))
            if start > cursor:
                parts.append(_esc(text[cursor:start]))
            if end > start:
                is_high = item.tingkat == "Tinggi"
                bg = "#FFCDD2" if is_high else "#FFF59D"
                fg = "#B71C1C" if is_high else "#E65100"
                snippet = _esc(text[start:end])
                tag = _esc(
                    f"[#{nomor} Indikasi AI {item.tingkat} "
                    f"({item.skor:.0f}%) — {item.alasan}]"
                )
                parts.append(
                    f'<font backColor="{bg}">{snippet}</font> '
                    f'<b><font color="{fg}" size="8">{tag}</font></b>'
                )
            cursor = end

        if cursor < p_end:
            parts.append(_esc(text[cursor:p_end]))

        rendered = "".join(parts).strip().replace("\r\n", "\n").replace("\n", "<br/>")
        if rendered:
            blocks.append(rendered)

    return blocks or [_esc("(Jawaban kosong)")]


def _ai_sorotan_table(
    text: str, highlights: list[AiUsageHighlight]
) -> Table:
    """Tabel ringkasan kalimat yang dicurigai menggunakan AI."""
    rows: list[list[Paragraph]] = [
        [
            Paragraph("No", theme.TABLE_HEADER_CENTER),
            Paragraph("Tingkat", theme.TABLE_HEADER_CENTER),
            Paragraph("Alasan Kecurigaan", theme.TABLE_HEADER),
            Paragraph("Kalimat yang Ditandai", theme.TABLE_HEADER),
        ]
    ]
    for nomor, item in enumerate(highlights, start=1):
        kutipan = text[item.start : item.end].strip().replace("\n", " ")
        if len(kutipan) > 160:
            kutipan = kutipan[:157] + "..."
        rows.append(
            [
                Paragraph(f"#{nomor}", theme.TABLE_CELL_CENTER),
                Paragraph(
                    f"{escape(item.tingkat)}<br/>({item.skor:.0f}%)",
                    theme.TABLE_CELL_CENTER,
                ),
                Paragraph(escape(item.alasan), theme.TABLE_CELL),
                Paragraph(escape(kutipan), theme.TABLE_CELL),
            ]
        )

    widths = [
        theme.CONTENT_WIDTH * 0.08,
        theme.CONTENT_WIDTH * 0.14,
        theme.CONTENT_WIDTH * 0.34,
        theme.CONTENT_WIDTH * 0.44,
    ]
    table = Table(rows, colWidths=widths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), theme.ACCENT),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [theme.WHITE, theme.SOFT]),
                ("GRID", (0, 0), (-1, -1), 0.4, theme.RULE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    return table


def build_ai_usage_evidence_pdf(document: AiUsageEvidenceDocument) -> bytes:
    """PDF bukti per siswa: jawaban asli dengan highlight kalimat dicurigai AI."""
    buffer = io.BytesIO()
    story: list = []

    subjudul = f"{document.mata_pelajaran} — {document.kelas} — {document.tugas}"
    _title_block("Bukti Pemeriksaan Indikasi Penggunaan AI", subjudul, story)

    story.append(
        _meta_block(
            [
                ("Nama Siswa", document.nama_siswa),
                ("Email", document.email_siswa),
                ("Pengajar", document.pengajar),
                (
                    "Indikasi Penggunaan AI",
                    f"{document.persentase_indikasi:.2f}% ({document.band})",
                ),
                (
                    "Penilaian Tambahan AI",
                    "Ya (rentang ambigu)" if document.dinilai_model else "Tidak (heuristik)",
                ),
            ]
        )
    )
    story.append(Spacer(1, 8))

    if document.bukti_ringkas:
        story.append(_p("Ringkasan Ciri Teks", theme.SECTION))
        for item in document.bukti_ringkas:
            story.append(Paragraph(escape(item), theme.BULLET, bulletText="•"))
        story.append(Spacer(1, 6))

    story.append(_p("Kalimat yang Dicurigai Menggunakan AI", theme.SECTION))
    if document.sorotan:
        story.append(_ai_sorotan_table(document.teks_asli, document.sorotan))
    else:
        story.append(
            _p(
                "Tidak ditemukan kalimat spesifik dengan ciri kuat penggunaan AI "
                "pada jawaban ini.",
                theme.BODY,
            )
        )

    story.append(Spacer(1, 8))
    story.append(
        _p("Jawaban Asli Siswa (Dengan Highlight Indikasi AI)", theme.SECTION)
    )
    for markup in _ai_highlight_markup(document.teks_asli, document.sorotan):
        story.append(Paragraph(markup, theme.BODY))

    story.append(Spacer(1, 10))
    story.append(
        _p(
            "Keterangan warna: sorotan merah muda menandakan indikasi AI tinggi, "
            "sorotan kuning menandakan indikasi AI sedang. Hasil ini adalah "
            "indikasi statistik untuk bahan klarifikasi pengajar, bukan bukti mutlak.",
            theme.SMALL,
        )
    )

    template = _doc_template(buffer)
    template.build(
        story,
        canvasmaker=_canvas_factory(
            footer_label(), f"Bukti Indikasi AI - {document.nama_siswa}"[:60]
        ),
    )
    return buffer.getvalue()


def pdf_page_count(pdf_bytes: bytes) -> int:
    """Jumlah halaman, untuk pengujian dan laporan operasional."""
    try:
        with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
            return document.page_count
    except Exception:  # PDF rusak dianggap tidak punya halaman
        return 0
