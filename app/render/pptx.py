"""Penyusunan materi ajar dalam bentuk presentasi PowerPoint (.pptx).

Menggunakan 5 variasi tema dari `theme.py` (`samudra`, `rimba`, `terakota`,
`violet`, `minimalis`), menyebar diagram & ilustrasi secara alami di sela-sela
bagian materi, memakai mesin koordinat `build_layout` untuk peta pikiran dan
flowchart tanpa tumpuk, serta mencantumkan tautan sumber klikable pada gambar
web dan slide referensi.
"""

from __future__ import annotations

import io
from typing import Any

from PIL import Image as PilImage
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

from app.domain.documents import IllustrationImage, MaterialDocument, SumberRujukan
from app.domain.schemas import DiagramSpec, MaterialSection, TableSpec
from app.engines.diagrams import (
    SYMBOL_LEGEND_LABELS,
    Box,
    build_layout,
    split_flowchart_pages,
)
from app.render.theme import ThemePalette, pick_palette

_ANSI_PPTX_SHAPES: dict[str, MSO_SHAPE] = {
    "terminal": MSO_SHAPE.FLOWCHART_TERMINATOR,
    "proses": MSO_SHAPE.FLOWCHART_PROCESS,
    "keputusan": MSO_SHAPE.FLOWCHART_DECISION,
    "input_output": MSO_SHAPE.FLOWCHART_DATA,
    "subproses": MSO_SHAPE.FLOWCHART_PREDEFINED_PROCESS,
    "persiapan": MSO_SHAPE.FLOWCHART_PREPARATION,
    "dokumen": MSO_SHAPE.FLOWCHART_DOCUMENT,
    "penyimpanan": MSO_SHAPE.FLOWCHART_MAGNETIC_DISK,
    "konektor": MSO_SHAPE.FLOWCHART_CONNECTOR,
    "mindmap": MSO_SHAPE.ROUNDED_RECTANGLE,
}

PPTX_MEDIA_TYPE = (
    "application/vnd.openxmlformats-officedocument.presentationml.presentation"
)

_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
_FONT = "Calibri"
_SLIDE_W = Inches(13.333)
_SLIDE_H = Inches(7.5)
_MARGIN_X = Inches(0.8)
_CONTENT_W = _SLIDE_W - 2 * _MARGIN_X


class _SlideColors:
    """Konversi palet hex `ThemePalette` menjadi RGBColor siap pakai python-pptx."""

    def __init__(self, pal: ThemePalette) -> None:
        self.pal = pal
        self.ink = RGBColor(*pal.rgb(pal.ink_hex))
        self.muted = RGBColor(*pal.rgb(pal.muted_hex))
        self.accent = RGBColor(*pal.rgb(pal.accent_hex))
        self.accent_dark = RGBColor(*pal.rgb(pal.accent_dark_hex))
        self.accent_soft = RGBColor(*pal.rgb(pal.accent_soft_hex))
        self.rule = RGBColor(*pal.rgb(pal.rule_hex))
        self.soft = RGBColor(*pal.rgb(pal.soft_hex))


def _interleave_visuals(
    section_count: int,
    diagrams: list[DiagramSpec],
    illustrations: list[IllustrationImage],
) -> dict[int, list[tuple[str, object]]]:
    buckets: dict[int, list[tuple[str, object]]] = {
        i: [] for i in range(max(1, section_count))
    }
    combined: list[tuple[str, object]] = []
    for i in range(max(len(illustrations), len(diagrams))):
        if i < len(illustrations):
            combined.append(("ilustrasi", illustrations[i]))
        if i < len(diagrams):
            combined.append(("diagram", diagrams[i]))

    for idx, item in enumerate(combined):
        buckets[idx % max(1, section_count)].append(item)
    return buckets


def build_material_pptx(
    doc: MaterialDocument, *, jenjang: str | None = None
) -> tuple[bytes, int]:
    """Susun presentasi .pptx dengan tema bervariasi & visual terselip alami."""
    prs = Presentation()
    prs.slide_width = _SLIDE_W
    prs.slide_height = _SLIDE_H
    blank = prs.slide_layouts[6]

    pal = pick_palette(doc.tema, seed_text=doc.judul)
    c = _SlideColors(pal)

    _add_cover_slide(prs, blank, doc, jenjang=jenjang, c=c)

    visual_buckets = _interleave_visuals(
        len(doc.isi), doc.semua_diagram(), doc.ilustrasi
    )

    for index, section in enumerate(doc.isi, start=1):
        _add_section_slide(prs, blank, index, section, c=c)
        for tbl in section.semua_tabel():
            _add_table_slide(prs, blank, section.judul, tbl, c=c)
        for kind, payload in visual_buckets.get(index - 1, []):
            if kind == "diagram":
                _add_diagram_slide(prs, blank, payload, c=c)  # type: ignore[arg-type]
            else:
                _add_illustration_slide(
                    prs, blank, payload, c=c  # type: ignore[arg-type]
                )

    if doc.kesimpulan:
        _add_conclusion_slide(prs, blank, doc.kesimpulan, c=c)

    if doc.sumber:
        _add_sources_slide(prs, blank, doc.sumber, c=c)

    _add_slide_numbers(prs, c=c)

    buffer = io.BytesIO()
    prs.save(buffer)
    return buffer.getvalue(), len(prs.slides)


# --------------------------------------------------------------------------- #
# Cover slide bervariasi sesuai tema
# --------------------------------------------------------------------------- #


def _add_cover_slide(
    prs: Any,
    layout: Any,
    doc: MaterialDocument,
    *,
    jenjang: str | None,
    c: _SlideColors,
) -> None:
    slide = prs.slides.add_slide(layout)
    style = c.pal.header_style

    if style in {"banner", "split"}:
        # Cover hero gelap berkelas dengan teks putih tajam.
        bg = slide.shapes.add_shape(
            MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), _SLIDE_W, _SLIDE_H
        )
        bg.fill.solid()
        bg.fill.fore_color.rgb = c.accent_dark
        bg.line.fill.background()

        accent_panel = slide.shapes.add_shape(
            MSO_SHAPE.RECTANGLE,
            Inches(10.6),
            Inches(0),
            Inches(2.733),
            _SLIDE_H,
        )
        accent_panel.fill.solid()
        accent_panel.fill.fore_color.rgb = c.accent
        accent_panel.line.fill.background()

        title_color = _WHITE
        desc_color = c.accent_soft
        foot_color = c.accent_soft
        left_x = Inches(0.95)
        text_w = Inches(9.2)
    elif style == "editorial":
        # Cover split 2 panel editorial hangat.
        left_panel = slide.shapes.add_shape(
            MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(4.2), _SLIDE_H
        )
        left_panel.fill.solid()
        left_panel.fill.fore_color.rgb = c.accent_dark
        left_panel.line.fill.background()

        tag_box = slide.shapes.add_textbox(
            Inches(0.6), Inches(3.0), Inches(3.0), Inches(1.5)
        )
        tf_tag = tag_box.text_frame
        tf_tag.word_wrap = True
        p_tag = tf_tag.paragraphs[0]
        p_tag.text = (jenjang or "MATERI AJAR").upper()
        p_tag.font.name = _FONT
        p_tag.font.size = Pt(20)
        p_tag.font.bold = True
        p_tag.font.color.rgb = _WHITE

        title_color = c.ink
        desc_color = c.muted
        foot_color = c.muted
        left_x = Inches(4.8)
        text_w = Inches(7.7)
    else:
        # Cover terang modern dengan pita aksen kiri.
        stripe = slide.shapes.add_shape(
            MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(0.4), _SLIDE_H
        )
        stripe.fill.solid()
        stripe.fill.fore_color.rgb = c.accent
        stripe.line.fill.background()

        title_color = c.ink
        desc_color = c.muted
        foot_color = c.muted
        left_x = Inches(1.0)
        text_w = Inches(11.3)

    y_cursor = Inches(1.45)

    if jenjang and jenjang.strip() and style != "editorial":
        badge = slide.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE,
            left_x,
            y_cursor,
            Inches(3.4),
            Inches(0.45),
        )
        badge.fill.solid()
        badge_bg = c.accent if style in {"banner", "split"} else c.accent_soft
        badge.fill.fore_color.rgb = badge_bg
        badge.line.fill.background()
        p_badge = badge.text_frame.paragraphs[0]
        p_badge.text = jenjang.strip()
        p_badge.font.name = _FONT
        p_badge.font.size = Pt(14)
        p_badge.font.bold = True
        p_badge.font.color.rgb = _WHITE if style in {"banner", "split"} else c.accent
        y_cursor += Inches(0.7)

    title_box = slide.shapes.add_textbox(left_x, y_cursor, text_w, Inches(1.9))
    tf_title = title_box.text_frame
    tf_title.word_wrap = True
    p_title = tf_title.paragraphs[0]
    p_title.text = doc.judul
    p_title.font.name = _FONT
    p_title.font.size = Pt(36)
    p_title.font.bold = True
    p_title.font.color.rgb = title_color

    rule = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE,
        left_x,
        y_cursor + Inches(2.0),
        Inches(2.4),
        Inches(0.06),
    )
    rule.fill.solid()
    rule.fill.fore_color.rgb = c.accent_soft if style in {"banner", "split"} else c.accent
    rule.line.fill.background()

    desc_box = slide.shapes.add_textbox(
        left_x, y_cursor + Inches(2.25), text_w, Inches(2.1)
    )
    tf_desc = desc_box.text_frame
    tf_desc.word_wrap = True
    p_desc = tf_desc.paragraphs[0]
    p_desc.text = doc.deskripsi_singkat
    p_desc.font.name = _FONT
    p_desc.font.size = Pt(17)
    p_desc.font.color.rgb = desc_color

    footer = slide.shapes.add_textbox(left_x, Inches(6.75), Inches(6.0), Inches(0.4))
    p_foot = footer.text_frame.paragraphs[0]
    p_foot.text = f"Materi Ajar ({c.pal.nama.capitalize()}) — Disusun dengan PATH-AI"
    p_foot.font.name = _FONT
    p_foot.font.size = Pt(11)
    p_foot.font.color.rgb = foot_color


def _add_header(
    slide: Any, title: str, *, c: _SlideColors, subtitle: str = ""
) -> None:
    bar = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), _SLIDE_W, Inches(0.16)
    )
    bar.fill.solid()
    bar.fill.fore_color.rgb = c.accent
    bar.line.fill.background()

    box = slide.shapes.add_textbox(_MARGIN_X, Inches(0.38), _CONTENT_W, Inches(0.9))
    tf = box.text_frame
    tf.word_wrap = True

    p = tf.paragraphs[0]
    p.text = title
    p.font.name = _FONT
    p.font.size = Pt(25)
    p.font.bold = True
    p.font.color.rgb = c.accent_dark

    if subtitle:
        p_sub = tf.add_paragraph()
        p_sub.text = subtitle
        p_sub.font.name = _FONT
        p_sub.font.size = Pt(13)
        p_sub.font.color.rgb = c.muted

    rule = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE,
        _MARGIN_X,
        Inches(1.28),
        _CONTENT_W,
        Inches(0.02),
    )
    rule.fill.solid()
    rule.fill.fore_color.rgb = c.rule
    rule.line.fill.background()


def _add_section_slide(
    prs: Any, layout: Any, index: int, section: MaterialSection, *, c: _SlideColors
) -> None:
    slide = prs.slides.add_slide(layout)
    _add_header(slide, f"{index}. {section.judul}", c=c)

    # Variasi tata letak: bila ada paragraf DAN poin, susun 2 kolom (narasi + kartu poin).
    if section.paragraf and section.poin:
        left_w = Inches(6.2)
        right_x = _MARGIN_X + left_w + Inches(0.45)
        right_w = _CONTENT_W - left_w - Inches(0.45)

        body = slide.shapes.add_textbox(_MARGIN_X, Inches(1.55), left_w, Inches(5.2))
        tf_l = body.text_frame
        tf_l.word_wrap = True
        p_size = Pt(15) if len(section.paragraf) > 3 else Pt(16)
        for idx, paragraf in enumerate(section.paragraf):
            p = tf_l.paragraphs[0] if idx == 0 else tf_l.add_paragraph()
            p.text = paragraf
            p.font.name = _FONT
            p.font.size = p_size
            p.font.color.rgb = c.ink
            p.space_after = Pt(10)

        card = slide.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE, right_x, Inches(1.55), right_w, Inches(5.1)
        )
        card.fill.solid()
        card.fill.fore_color.rgb = c.soft
        card.line.color.rgb = c.rule
        tf_r = card.text_frame
        tf_r.word_wrap = True
        tf_r.margin_left = Inches(0.28)
        tf_r.margin_right = Inches(0.28)
        tf_r.margin_top = Inches(0.25)

        p_hdr = tf_r.paragraphs[0]
        p_hdr.text = "Poin Penting"
        p_hdr.font.name = _FONT
        p_hdr.font.size = Pt(15)
        p_hdr.font.bold = True
        p_hdr.font.color.rgb = c.accent
        p_hdr.space_after = Pt(8)

        b_size = Pt(14) if len(section.poin) > 5 else Pt(15)
        for poin in section.poin:
            p = tf_r.add_paragraph()
            p.text = f"•  {poin}"
            p.font.name = _FONT
            p.font.size = b_size
            p.font.color.rgb = c.ink
            p.space_after = Pt(7)
        return

    body = slide.shapes.add_textbox(_MARGIN_X, Inches(1.5), _CONTENT_W, Inches(5.3))
    tf = body.text_frame
    tf.word_wrap = True
    first = True
    total_items = len(section.paragraf) + len(section.poin)
    font_size = Pt(15) if total_items > 6 else Pt(17)

    for paragraf in section.paragraf:
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.text = paragraf
        p.font.name = _FONT
        p.font.size = font_size
        p.font.color.rgb = c.ink
        p.space_after = Pt(10)

    for poin in section.poin:
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.text = f"•  {poin}"
        p.font.name = _FONT
        p.font.size = font_size
        p.font.color.rgb = c.ink
        p.space_after = Pt(7)


def _add_table_slide(
    prs: Any,
    layout: Any,
    section_title: str,
    table_spec: TableSpec,
    *,
    c: _SlideColors,
) -> None:
    rows_per_slide = 10
    chunks = [
        table_spec.baris[i : i + rows_per_slide]
        for i in range(0, max(1, len(table_spec.baris)), rows_per_slide)
    ]

    for page_idx, rows_data in enumerate(chunks, start=1):
        slide = prs.slides.add_slide(layout)
        base_judul = table_spec.judul or f"Tabel — {section_title}"
        judul = (
            f"{base_judul} ({page_idx}/{len(chunks)})"
            if len(chunks) > 1
            else base_judul
        )
        _add_header(slide, judul, subtitle=section_title, c=c)

        n_rows = 1 + len(rows_data)
        n_cols = len(table_spec.kolom)

        table_height = min(Inches(5.2), Inches(0.55 * n_rows))
        shape = slide.shapes.add_table(
            n_rows, n_cols, _MARGIN_X, Inches(1.55), _CONTENT_W, table_height
        )
        table = shape.table

        for col_idx, header_text in enumerate(table_spec.kolom):
            cell = table.cell(0, col_idx)
            cell.fill.solid()
            cell.fill.fore_color.rgb = c.accent
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = cell.text_frame.paragraphs[0]
            p.text = str(header_text)
            p.font.name = _FONT
            p.font.size = Pt(14)
            p.font.bold = True
            p.font.color.rgb = _WHITE

        for row_idx, row in enumerate(rows_data, start=1):
            bg = c.soft if row_idx % 2 == 0 else _WHITE
            for col_idx in range(n_cols):
                cell = table.cell(row_idx, col_idx)
                cell.fill.solid()
                cell.fill.fore_color.rgb = bg
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                p = cell.text_frame.paragraphs[0]
                p.text = str(row[col_idx]) if col_idx < len(row) else ""
                p.font.name = _FONT
                p.font.size = Pt(13)
                p.font.color.rgb = c.ink


def _attach_arrowhead(connector: Any) -> None:
    """Tambahkan ujung panah segitiga standar pada garis konektor python-pptx."""
    ln = connector.line._get_or_add_ln()
    tail = OxmlElement("a:tailEnd")
    tail.set("type", "triangle")
    tail.set("w", "med")
    tail.set("len", "med")
    ln.append(tail)


def _style_pptx_diagram_box(
    shape: Any, box: Box, *, c: _SlideColors
) -> RGBColor:
    shape.fill.solid()
    if box.shape == "mindmap":
        if box.level == 0:
            shape.fill.fore_color.rgb = c.accent
            shape.line.color.rgb = c.accent_dark
            return _WHITE
        if box.level == 1:
            shape.fill.fore_color.rgb = c.accent_soft
            shape.line.color.rgb = c.accent
            return c.ink
        shape.fill.fore_color.rgb = c.soft
        shape.line.color.rgb = c.rule
        return c.ink

    if box.shape == "terminal":
        shape.fill.fore_color.rgb = c.accent
        shape.line.color.rgb = c.accent_dark
        return _WHITE
    if box.shape == "keputusan":
        shape.fill.fore_color.rgb = c.accent_soft
        shape.line.color.rgb = c.accent_dark
        return c.ink
    if box.shape in {"input_output", "dokumen", "penyimpanan"}:
        shape.fill.fore_color.rgb = c.soft
        shape.line.color.rgb = c.accent
        return c.ink
    if box.shape == "konektor":
        shape.fill.fore_color.rgb = c.accent_soft
        shape.line.color.rgb = c.accent_dark
        return c.accent_dark
    shape.fill.fore_color.rgb = _WHITE
    shape.line.color.rgb = c.accent
    return c.ink


def _add_diagram_slide(
    prs: Any, layout: Any, diagram: DiagramSpec, *, c: _SlideColors
) -> None:
    """Gambar flowchart ANSI X3.5 / ISO 5807 dan peta pikiran bebas tumpuk."""
    pages = (
        split_flowchart_pages(diagram, max_layers=6)
        if diagram.jenis == "alur"
        else [diagram]
    )
    for part in pages:
        _render_single_diagram_slide(prs, layout, part, c=c)


def _render_single_diagram_slide(
    prs: Any, layout: Any, diagram: DiagramSpec, *, c: _SlideColors
) -> None:
    slide = prs.slides.add_slide(layout)
    judul = diagram.judul or "Diagram Materi"
    is_flow = diagram.jenis == "alur"
    jenis_label = (
        "Diagram Alur — Standar ANSI X3.5 / ISO 5807"
        if is_flow
        else "Peta Pikiran"
    )
    _add_header(slide, judul, subtitle=jenis_label, c=c)

    area_x = _MARGIN_X
    area_y = Inches(1.48)
    area_w = _CONTENT_W
    area_h = Inches(4.92) if is_flow else Inches(5.32)

    computed = build_layout(diagram, max_width=760.0)
    if not computed.boxes:
        return

    src_w = max(1.0, computed.width)
    src_h = max(1.0, computed.height)
    scale = min(area_w / src_w, area_h / src_h)
    offset_x = int(area_x + (area_w - src_w * scale) / 2)
    offset_y = int(area_y + (area_h - src_h * scale) / 2)

    # 1 pt = 12700 EMU; hitung rasio font terhadap skala aktual agar tidak meluber.
    scale_ratio = scale / 12700.0
    box_font_pt = max(8.5, min(13.0, round(8.5 * scale_ratio, 1)))
    lbl_font_pt = max(8.0, min(11.0, round(7.5 * scale_ratio, 1)))

    # 1) Gambar garis penghubung ortogonal dengan ujung panah nyata.
    label_pills: list[tuple[str, tuple[float, float]]] = []
    for link in computed.links:
        pts = link.points if len(link.points) >= 2 else [link.start, link.end]
        line_color = c.accent_dark if link.is_reverse else c.muted
        segments = [
            (pts[i], pts[i + 1])
            for i in range(len(pts) - 1)
            if abs(pts[i][0] - pts[i + 1][0]) > 0.2
            or abs(pts[i][1] - pts[i + 1][1]) > 0.2
        ]
        for seg_idx, (p_start, p_end) in enumerate(segments):
            sx = int(offset_x + p_start[0] * scale)
            sy = int(offset_y + p_start[1] * scale)
            ex = int(offset_x + p_end[0] * scale)
            ey = int(offset_y + p_end[1] * scale)
            conn = slide.shapes.add_connector(
                MSO_CONNECTOR.STRAIGHT, sx, sy, ex, ey
            )
            conn.line.color.rgb = line_color
            conn.line.width = Pt(1.6)
            if seg_idx == len(segments) - 1:
                _attach_arrowhead(conn)

        if link.label and link.label_pos is not None:
            label_pills.append((link.label, link.label_pos))

    # 2) Gambar simbol ANSI/ISO tepat sesuai kotak terukur (nol tumpang tindih).
    for box in computed.boxes:
        left = int(offset_x + box.x * scale)
        top = int(offset_y + box.y * scale)
        w = max(1, int(box.width * scale))
        h = max(1, int(box.height * scale))
        mso_type = _ANSI_PPTX_SHAPES.get(box.shape, MSO_SHAPE.FLOWCHART_PROCESS)

        shape = slide.shapes.add_shape(mso_type, left, top, w, h)
        txt_color = _style_pptx_diagram_box(shape, box, c=c)
        shape.line.width = Pt(1.4)

        tf = shape.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        pad_x = Inches(0.02) if box.shape in {"keputusan", "konektor"} else Inches(0.05)
        tf.margin_left = pad_x
        tf.margin_right = pad_x
        tf.margin_top = Inches(0.02)
        tf.margin_bottom = Inches(0.02)
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        p.text = "\n".join(box.lines)
        p.font.name = _FONT
        p.font.size = Pt(box_font_pt)
        p.font.bold = box.shape in {"terminal", "keputusan", "konektor"} or (
            box.shape == "mindmap" and box.level <= 1
        )
        p.font.color.rgb = txt_color

    # 3) Gambar label cabang ("Ya"/"Tidak") di lapisan teratas agar tajam.
    for text_lbl, pos in label_pills:
        lx = int(offset_x + pos[0] * scale)
        ly = int(offset_y + pos[1] * scale)
        lw = max(Inches(0.42), int((len(text_lbl) * 6.5 + 14) * scale))
        lh = max(Inches(0.22), int(14.0 * scale))
        pill = slide.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE,
            int(lx - lw / 2),
            int(ly - lh / 2),
            lw,
            lh,
        )
        pill.fill.solid()
        pill.fill.fore_color.rgb = _WHITE
        pill.line.color.rgb = c.rule
        pill.line.width = Pt(0.75)
        tf_l = pill.text_frame
        tf_l.word_wrap = False
        tf_l.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf_l.margin_left = Inches(0.02)
        tf_l.margin_right = Inches(0.02)
        tf_l.margin_top = Inches(0.01)
        tf_l.margin_bottom = Inches(0.01)
        p_l = tf_l.paragraphs[0]
        p_l.alignment = PP_ALIGN.CENTER
        p_l.text = text_lbl
        p_l.font.name = _FONT
        p_l.font.size = Pt(lbl_font_pt)
        p_l.font.bold = True
        p_l.font.color.rgb = c.accent_dark

    # 3) Bilah legenda simbol ANSI/ISO di bagian bawah slide flowchart.
    if is_flow:
        used = computed.used_shapes()
        if used:
            legend_text = "Simbol ANSI X3.5 / ISO 5807:  " + "  ·  ".join(
                SYMBOL_LEGEND_LABELS[s] for s in used
            )
            leg = slide.shapes.add_textbox(
                _MARGIN_X, Inches(6.55), _CONTENT_W, Inches(0.4)
            )
            p_leg = leg.text_frame.paragraphs[0]
            p_leg.alignment = PP_ALIGN.CENTER
            p_leg.text = legend_text
            p_leg.font.name = _FONT
            p_leg.font.size = Pt(10)
            p_leg.font.color.rgb = c.muted


def _add_illustration_slide(
    prs: Any, layout: Any, image: IllustrationImage, *, c: _SlideColors
) -> None:
    slide = prs.slides.add_slide(layout)
    _add_header(slide, image.judul or "Ilustrasi", c=c)

    try:
        with PilImage.open(io.BytesIO(image.image)) as pil_img:
            width_px, height_px = pil_img.size
            png_buf = io.BytesIO()
            pil_img.convert("RGB").save(png_buf, format="PNG")
            png_buf.seek(0)
    except Exception:
        return

    max_w = Inches(10.5)
    max_h = Inches(4.55)
    aspect = width_px / max(1, height_px)

    if max_w / max_h > aspect:
        img_h = max_h
        img_w = int(max_h * aspect)
    else:
        img_w = max_w
        img_h = int(max_w / aspect)

    left = int((_SLIDE_W - img_w) / 2)
    top = Inches(1.52) + int((max_h - img_h) / 2)
    slide.shapes.add_picture(png_buf, left, top, width=img_w, height=img_h)

    if image.keterangan or image.sumber_url:
        cap = slide.shapes.add_textbox(
            _MARGIN_X, Inches(6.22), _CONTENT_W, Inches(0.85)
        )
        tf = cap.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        if image.keterangan:
            r_cap = p.add_run()
            r_cap.text = image.keterangan
            r_cap.font.name = _FONT
            r_cap.font.size = Pt(12)
            r_cap.font.italic = True
            r_cap.font.color.rgb = c.muted
        if image.sumber_url:
            p_url = tf.add_paragraph() if image.keterangan else p
            p_url.alignment = PP_ALIGN.CENTER
            r_lbl = p_url.add_run()
            r_lbl.text = "Sumber gambar: "
            r_lbl.font.name = _FONT
            r_lbl.font.size = Pt(11)
            r_lbl.font.color.rgb = c.muted

            r_link = p_url.add_run()
            r_link.text = image.sumber_url
            r_link.font.name = _FONT
            r_link.font.size = Pt(11)
            r_link.font.color.rgb = c.accent
            r_link.hyperlink.address = image.sumber_url


def _add_conclusion_slide(
    prs: Any, layout: Any, kesimpulan: list[str], *, c: _SlideColors
) -> None:
    slide = prs.slides.add_slide(layout)
    _add_header(slide, "Kesimpulan", c=c)

    card = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE,
        _MARGIN_X,
        Inches(1.6),
        _CONTENT_W,
        Inches(5.0),
    )
    card.fill.solid()
    card.fill.fore_color.rgb = c.soft
    card.line.color.rgb = c.rule

    tf = card.text_frame
    tf.word_wrap = True
    tf.margin_left = Inches(0.45)
    tf.margin_right = Inches(0.45)
    tf.margin_top = Inches(0.35)

    for idx, poin in enumerate(kesimpulan):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.text = f"{idx + 1}.  {poin}"
        p.font.name = _FONT
        p.font.size = Pt(18)
        p.font.color.rgb = c.ink
        p.space_after = Pt(12)


def _add_sources_slide(
    prs: Any, layout: Any, sumber: list[SumberRujukan], *, c: _SlideColors
) -> None:
    slide = prs.slides.add_slide(layout)
    _add_header(slide, "Sumber & Referensi", subtitle="Tautan terverifikasi", c=c)

    box = slide.shapes.add_textbox(_MARGIN_X, Inches(1.55), _CONTENT_W, Inches(5.2))
    tf = box.text_frame
    tf.word_wrap = True

    for idx, item in enumerate(sumber):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.space_after = Pt(10)

        r_title = p.add_run()
        r_title.text = f"{idx + 1}. {item.judul}\n"
        r_title.font.name = _FONT
        r_title.font.size = Pt(14)
        r_title.font.bold = True
        r_title.font.color.rgb = c.ink

        r_link = p.add_run()
        r_link.text = item.url
        r_link.font.name = _FONT
        r_link.font.size = Pt(12)
        r_link.font.color.rgb = c.accent
        r_link.hyperlink.address = item.url


def _add_slide_numbers(prs: Any, *, c: _SlideColors) -> None:
    total = len(prs.slides)
    for number, slide in enumerate(prs.slides, start=1):
        if number == 1:
            continue
        box = slide.shapes.add_textbox(
            _SLIDE_W - Inches(1.6), _SLIDE_H - Inches(0.48), Inches(0.9), Inches(0.3)
        )
        p = box.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.RIGHT
        p.text = f"{number} / {total}"
        p.font.name = _FONT
        p.font.size = Pt(10)
        p.font.color.rgb = c.muted
