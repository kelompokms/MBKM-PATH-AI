"""Flowable kustom (simbol ANSI X3.5 / ISO 5807) dan penomoran halaman."""

from __future__ import annotations

import math
from datetime import datetime

from reportlab.pdfgen import canvas as pdfcanvas
from reportlab.platypus import Flowable

from app.engines.diagrams import SYMBOL_LEGEND_LABELS, Box, DiagramLayout
from app.render import theme

_ARROW_LENGTH = 6.0
_ARROW_WIDTH = 3.6
_LEGEND_HEIGHT = 22.0


class DiagramFlowable(Flowable):
    """Menggambar flowchart standar ANSI/ISO dan peta pikiran secara vektor."""

    def __init__(
        self,
        layout: DiagramLayout,
        palette: theme.ThemePalette | None = None,
        *,
        max_width: float = theme.CONTENT_WIDTH,
        max_height: float = 520.0,
    ) -> None:
        super().__init__()
        self.layout = layout
        self.palette = palette or theme.PALETTES["samudra"]
        self._show_legend = (
            layout.jenis == "alur" and bool(layout.used_shapes())
        )
        legend_h = _LEGEND_HEIGHT if self._show_legend else 0.0
        avail_h = max(80.0, max_height - legend_h - 4.0)
        self._scale = min(
            1.0,
            max_width / max(1.0, layout.width),
            avail_h / max(1.0, layout.height),
        )
        self._legend_h = legend_h
        self.width = max_width
        self.height = layout.height * self._scale + legend_h + 4.0

    def wrap(self, avail_width: float, avail_height: float) -> tuple[float, float]:
        return self.width, self.height

    def draw(self) -> None:
        canvas = self.canv
        canvas.saveState()

        if self._show_legend:
            self._draw_legend(canvas)

        scaled_w = self.layout.width * self._scale
        offset_x = max(0.0, (self.width - scaled_w) / 2)
        offset_y = self._legend_h + 2.0

        canvas.translate(offset_x, offset_y)
        canvas.scale(self._scale, self._scale)
        self._draw_links(canvas)
        self._draw_boxes(canvas)
        canvas.restoreState()

    # --- koordinat lokal diagram ------------------------------------------

    def _flip(self, y: float, height: float = 0.0) -> float:
        """Tata letak memakai sumbu Y ke bawah; kanvas PDF ke atas."""
        return self.layout.height - y - height

    # --- simbol vektor ANSI X3.5 / ISO 5807 -------------------------------

    def _style_for_box(self, box: Box):
        pal = self.palette
        if box.shape == "mindmap":
            if box.level == 0:
                return pal.accent, pal.accent_dark, theme.WHITE, theme.FONT_BOLD, 1.0
            if box.level == 1:
                return pal.accent_soft, pal.accent, pal.ink, theme.FONT_BOLD, 1.0
            return pal.soft, pal.rule, pal.ink, theme.FONT, 0.75

        if box.shape == "terminal":
            return pal.accent, pal.accent_dark, theme.WHITE, theme.FONT_BOLD, 1.15
        if box.shape == "keputusan":
            return pal.accent_soft, pal.accent_dark, pal.ink, theme.FONT_BOLD, 1.15
        if box.shape in {"input_output", "dokumen", "penyimpanan"}:
            return pal.soft, pal.accent, pal.ink, theme.FONT, 1.05
        if box.shape == "konektor":
            return pal.accent_soft, pal.accent_dark, pal.accent_dark, theme.FONT_BOLD, 1.2
        if box.shape in {"persiapan", "subproses"}:
            return theme.WHITE, pal.accent_dark, pal.ink, theme.FONT_BOLD, 1.05
        return theme.WHITE, pal.accent, pal.ink, theme.FONT, 1.05

    def _draw_shape(self, canvas: pdfcanvas.Canvas, box: Box, y: float) -> None:
        x, w, h = box.x, box.width, box.height
        shape = box.shape

        if shape == "mindmap":
            canvas.roundRect(x, y, w, h, 5, stroke=1, fill=1)
            return

        if shape == "terminal":
            canvas.roundRect(x, y, w, h, min(h / 2, w / 2), stroke=1, fill=1)
            return

        if shape == "keputusan":
            cx, cy = x + w / 2, y + h / 2
            p = canvas.beginPath()
            p.moveTo(cx, y + h)
            p.lineTo(x + w, cy)
            p.lineTo(cx, y)
            p.lineTo(x, cy)
            p.close()
            canvas.drawPath(p, stroke=1, fill=1)
            return

        if shape == "input_output":
            slant = min(14.0, h * 0.28)
            p = canvas.beginPath()
            p.moveTo(x + slant, y + h)
            p.lineTo(x + w, y + h)
            p.lineTo(x + w - slant, y)
            p.lineTo(x, y)
            p.close()
            canvas.drawPath(p, stroke=1, fill=1)
            return

        if shape == "persiapan":
            notch = min(12.0, h * 0.36)
            cy = y + h / 2
            p = canvas.beginPath()
            p.moveTo(x + notch, y + h)
            p.lineTo(x + w - notch, y + h)
            p.lineTo(x + w, cy)
            p.lineTo(x + w - notch, y)
            p.lineTo(x + notch, y)
            p.lineTo(x, cy)
            p.close()
            canvas.drawPath(p, stroke=1, fill=1)
            return

        if shape == "subproses":
            canvas.rect(x, y, w, h, stroke=1, fill=1)
            inset = min(8.0, w * 0.1)
            canvas.line(x + inset, y, x + inset, y + h)
            canvas.line(x + w - inset, y, x + w - inset, y + h)
            return

        if shape == "dokumen":
            wave = 5.5
            p = canvas.beginPath()
            p.moveTo(x, y + h)
            p.lineTo(x + w, y + h)
            p.lineTo(x + w, y + wave)
            p.curveTo(
                x + w * 0.72,
                y + wave * 2.1,
                x + w * 0.28,
                y - wave * 0.6,
                x,
                y + wave,
            )
            p.close()
            canvas.drawPath(p, stroke=1, fill=1)
            return

        if shape == "penyimpanan":
            cap = 5.5
            p = canvas.beginPath()
            p.moveTo(x, y + h - cap)
            p.lineTo(x, y + cap)
            p.curveTo(x, y - cap * 0.3, x + w, y - cap * 0.3, x + w, y + cap)
            p.lineTo(x + w, y + h - cap)
            p.close()
            canvas.drawPath(p, stroke=1, fill=1)
            canvas.ellipse(x, y + h - 2 * cap, x + w, y + h, stroke=1, fill=1)
            return

        if shape == "konektor":
            r = min(w, h) / 2
            canvas.circle(x + w / 2, y + h / 2, r, stroke=1, fill=1)
            return

        # Proses standar ANSI 3.2.2: persegi panjang bersudut tegas.
        canvas.rect(x, y, w, h, stroke=1, fill=1)

    def _draw_boxes(self, canvas: pdfcanvas.Canvas) -> None:
        for box in self.layout.boxes:
            y = self._flip(box.y, box.height)
            fill_c, stroke_c, text_c, font_name, line_w = self._style_for_box(box)

            canvas.setFillColor(fill_c)
            canvas.setStrokeColor(stroke_c)
            canvas.setLineWidth(line_w)
            self._draw_shape(canvas, box, y)

            canvas.setFillColor(text_c)
            canvas.setFont(font_name, 8.5)
            # Koreksi tipis untuk dokumen/penyimpanan agar teks pas di zona visual.
            if box.shape == "dokumen":
                v_shift = 2.0
            elif box.shape == "penyimpanan":
                v_shift = -2.5
            else:
                v_shift = 0.0
            text_y = y + box.height / 2 + (len(box.lines) * 11.0) / 2 - 8.8 + v_shift
            for line in box.lines:
                canvas.drawCentredString(box.center_x, text_y, line)
                text_y -= 11.0

    def _draw_arrowhead(
        self, canvas: pdfcanvas.Canvas, ex: float, ey: float, angle: float
    ) -> None:
        canvas.saveState()
        canvas.translate(ex, ey)
        canvas.rotate(math.degrees(angle))
        path = canvas.beginPath()
        path.moveTo(0, 0)
        path.lineTo(-_ARROW_LENGTH, _ARROW_WIDTH / 2)
        path.lineTo(-_ARROW_LENGTH, -_ARROW_WIDTH / 2)
        path.close()
        canvas.drawPath(path, stroke=0, fill=1)
        canvas.restoreState()

    def _draw_links(self, canvas: pdfcanvas.Canvas) -> None:
        pal = self.palette
        is_flow = self.layout.jenis == "alur"

        for link in self.layout.links:
            stroke_c = pal.accent_dark if link.is_reverse else pal.muted
            canvas.setStrokeColor(stroke_c)
            canvas.setFillColor(stroke_c)
            canvas.setLineWidth(1.0)

            pts = link.points if len(link.points) >= 2 else [link.start, link.end]
            fpts = [(px, self._flip(py)) for px, py in pts]

            if is_flow:
                path = canvas.beginPath()
                path.moveTo(fpts[0][0], fpts[0][1])
                for px, py in fpts[1:]:
                    path.lineTo(px, py)
                canvas.drawPath(path, stroke=1, fill=0)

                # Cari segmen terakhir non-nol untuk sudut panah presisi.
                prev_x, prev_y = fpts[0]
                end_x, end_y = fpts[-1]
                for cand_x, cand_y in reversed(fpts[:-1]):
                    if abs(end_x - cand_x) > 0.1 or abs(end_y - cand_y) > 0.1:
                        prev_x, prev_y = cand_x, cand_y
                        break
                angle = math.atan2(end_y - prev_y, end_x - prev_x)
                self._draw_arrowhead(canvas, end_x, end_y, angle)
            else:
                sx, fsy = fpts[0]
                ex, fey = fpts[-1]
                if abs(ex - sx) > 12 and abs(fey - fsy) > 4:
                    mid_x = (sx + ex) / 2
                    curve = canvas.beginPath()
                    curve.moveTo(sx, fsy)
                    curve.curveTo(mid_x, fsy, mid_x, fey, ex, fey)
                    canvas.drawPath(curve, stroke=1, fill=0)
                    angle = 0.0 if ex >= sx else math.pi
                else:
                    canvas.line(sx, fsy, ex, fey)
                    angle = math.atan2(fey - fsy, ex - sx)
                self._draw_arrowhead(canvas, ex, fey, angle)

            if link.label:
                if link.label_pos is not None:
                    lx, ly = link.label_pos[0], self._flip(link.label_pos[1])
                else:
                    lx = (fpts[0][0] + fpts[-1][0]) / 2
                    ly = (fpts[0][1] + fpts[-1][1]) / 2
                canvas.setFont(theme.FONT_BOLD, 7.2)
                lw = canvas.stringWidth(link.label, theme.FONT_BOLD, 7.2)
                canvas.setFillColor(theme.WHITE)
                canvas.setStrokeColor(pal.rule)
                canvas.setLineWidth(0.5)
                canvas.roundRect(
                    lx - lw / 2 - 3.5, ly - 3.5, lw + 7.0, 10.0, 2.5, stroke=1, fill=1
                )
                canvas.setFillColor(pal.accent_dark)
                canvas.drawCentredString(lx, ly - 0.8, link.label)

    def _draw_legend(self, canvas: pdfcanvas.Canvas) -> None:
        """Legenda ringkas simbol ANSI X3.5 / ISO 5807 yang dipakai diagram."""
        shapes = self.layout.used_shapes()
        if not shapes:
            return
        pal = self.palette
        y_base = 5.0
        canvas.setStrokeColor(pal.rule)
        canvas.setLineWidth(0.5)
        canvas.line(0, _LEGEND_HEIGHT - 2, self.width, _LEGEND_HEIGHT - 2)

        canvas.setFont(theme.FONT, 7.0)
        prefix = "Standar ANSI/ISO:"
        cursor = 2.0
        canvas.setFillColor(pal.muted)
        canvas.drawString(cursor, y_base + 2.0, prefix)
        cursor += canvas.stringWidth(prefix, theme.FONT, 7.0) + 8.0

        for shape in shapes:
            label = SYMBOL_LEGEND_LABELS.get(shape, shape)
            item_w = 14.0 + canvas.stringWidth(label, theme.FONT, 7.0) + 10.0
            if cursor + item_w > self.width:
                break

            # Ikon mini 11 x 7 pt.
            ix, iy, iw, ih = cursor, y_base + 1.0, 11.0, 7.0
            canvas.setStrokeColor(pal.accent_dark)
            canvas.setLineWidth(0.75)
            if shape == "terminal":
                canvas.setFillColor(pal.accent)
                canvas.roundRect(ix, iy, iw, ih, 3.5, stroke=1, fill=1)
            elif shape == "keputusan":
                canvas.setFillColor(pal.accent_soft)
                p = canvas.beginPath()
                p.moveTo(ix + iw / 2, iy + ih)
                p.lineTo(ix + iw, iy + ih / 2)
                p.lineTo(ix + iw / 2, iy)
                p.lineTo(ix, iy + ih / 2)
                p.close()
                canvas.drawPath(p, stroke=1, fill=1)
            elif shape == "input_output":
                canvas.setFillColor(pal.soft)
                p = canvas.beginPath()
                p.moveTo(ix + 2.5, iy + ih)
                p.lineTo(ix + iw, iy + ih)
                p.lineTo(ix + iw - 2.5, iy)
                p.lineTo(ix, iy)
                p.close()
                canvas.drawPath(p, stroke=1, fill=1)
            elif shape == "konektor":
                canvas.setFillColor(pal.accent_soft)
                canvas.circle(ix + iw / 2, iy + ih / 2, 3.5, stroke=1, fill=1)
            else:
                canvas.setFillColor(theme.WHITE)
                canvas.rect(ix, iy, iw, ih, stroke=1, fill=1)

            canvas.setFillColor(pal.muted)
            canvas.drawString(ix + iw + 3.0, y_base + 2.0, label)
            cursor += item_w


class NumberedCanvas(pdfcanvas.Canvas):
    """Kanvas dua lintas agar bisa mencetak "Halaman X dari Y"."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._states: list[dict] = []
        self.footer_label = "PATH-AI"
        self.document_label = ""

    def showPage(self) -> None:  # mengikuti API reportlab
        self._states.append(dict(self.__dict__))
        self._startPage()

    def save(self) -> None:
        total = len(self._states)
        for state in self._states:
            self.__dict__.update(state)
            self._draw_footer(total)
            pdfcanvas.Canvas.showPage(self)
        pdfcanvas.Canvas.save(self)

    def _draw_footer(self, total: int) -> None:
        width = theme.PAGE_WIDTH
        self.setStrokeColor(theme.RULE)
        self.setLineWidth(0.6)
        self.line(theme.PAGE_MARGIN, 46, width - theme.PAGE_MARGIN, 46)

        self.setFont(theme.FONT, 7.5)
        self.setFillColor(theme.MUTED)
        self.drawString(theme.PAGE_MARGIN, 34, self.footer_label)

        page_number = self._pageNumber
        self.drawRightString(
            width - theme.PAGE_MARGIN,
            34,
            f"Halaman {page_number} dari {total}",
        )

        if self.document_label:
            self.drawCentredString(width / 2, 34, self.document_label[:70])


def footer_label(with_title: str = "") -> str:
    """Teks kiri bawah: nama layanan + tanggal cetak."""
    stamp = datetime.now().strftime("%d-%m-%Y")
    base = f"PATH-AI · dicetak {stamp}"
    return f"{base} · {with_title}" if with_title else base
