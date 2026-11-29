"""Tata letak diagram standar ANSI X3.5-1970 & ISO 5807:1985 (matematika murni).

Modul ini TIDAK menggambar apa pun. Ia menerima spesifikasi diagram dari model
dan mengembalikan posisi kotak (lengkap dengan jenis simbol standar) serta
jalur garis penghubung ortogonal dalam satuan poin. Pemisahan ini membuat tata
letak bisa diuji secara matematis tanpa membuka PDF/PPTX, dan membuat penggambar
di lapisan `render` cukup menyalin koordinat.

Dua bentuk yang didukung:
- **Flowchart / Alur (`alur`)**: mengikuti standar ANSI X3.5-1970 & ISO 5807:1985
  — simbol standar (`terminal`, `proses`, `keputusan`, `input_output`,
  `subproses`, `persiapan`, `dokumen`, `penyimpanan`, `konektor`), proporsi
  dimensi terjaga agar teks tidak meluber, arah alur utama atas-ke-bawah, dan
  routing garis 100% ortogonal (90°) dengan jalur samping khusus untuk cabang
  dan loop balik agar tidak pernah memotong kotak.
- **Peta pikiran (`peta_pikiran`)**: tata letak pohon horizontal kiri-ke-kanan
  berhierarki (akar → cabang utama → sub-cabang) bebas tumpang tindih.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

from reportlab.pdfbase.pdfmetrics import stringWidth

from app.domain.schemas import DiagramEdge, DiagramNode, DiagramSpec

_FONT = "Helvetica"
_FONT_SIZE = 8.5
_LINE_HEIGHT = 11.0
_H_PADDING = 9.0
_V_PADDING = 6.0
_MIN_BOX_WIDTH = 74.0
_MAX_TEXT_WIDTH = 132.0
_MAX_LINES = 3
_FLOW_ROW_GAP = 34.0
_FLOW_COL_GAP = 24.0
_LANE_OFFSET = 20.0
_LANE_STEP = 16.0
_TREE_COL_GAP = 28.0
_TREE_ROW_GAP = 10.0

SYMBOL_LEGEND_LABELS: dict[str, str] = {
    "terminal": "Mulai / Selesai",
    "proses": "Proses",
    "keputusan": "Keputusan (Ya/Tidak)",
    "input_output": "Input / Output",
    "subproses": "Sub-proses",
    "persiapan": "Persiapan",
    "dokumen": "Dokumen",
    "penyimpanan": "Penyimpanan Data",
    "konektor": "Konektor",
}


@dataclass
class Box:
    key: str
    lines: list[str]
    x: float
    y: float
    width: float
    height: float
    level: int = 1
    shape: str = "proses"

    @property
    def center_x(self) -> float:
        return self.x + self.width / 2

    @property
    def center_y(self) -> float:
        return self.y + self.height / 2


@dataclass
class Link:
    source: str
    target: str
    label: str
    start: tuple[float, float]
    end: tuple[float, float]
    points: list[tuple[float, float]] = field(default_factory=list)
    is_reverse: bool = False
    label_pos: tuple[float, float] | None = None


@dataclass
class DiagramLayout:
    width: float
    height: float
    boxes: list[Box] = field(default_factory=list)
    links: list[Link] = field(default_factory=list)
    judul: str = ""
    jenis: str = "alur"

    def box(self, key: str) -> Box | None:
        for item in self.boxes:
            if item.key == key:
                return item
        return None

    def used_shapes(self) -> list[str]:
        seen: list[str] = []
        for box in self.boxes:
            if box.shape in SYMBOL_LEGEND_LABELS and box.shape not in seen:
                seen.append(box.shape)
        return seen


def wrap_label(text: str, max_width: float) -> list[str]:
    """Bungkus label menjadi baris yang muat di dalam simbol."""
    words = (text or "").split()
    if not words:
        return [""]

    lines: list[str] = []
    current = ""

    for word in words:
        candidate = f"{current} {word}".strip()
        if stringWidth(candidate, _FONT, _FONT_SIZE) <= max_width or not current:
            current = candidate
            continue
        lines.append(current)
        current = word

        while stringWidth(current, _FONT, _FONT_SIZE) > max_width and len(current) > 1:
            cut = len(current)
            while cut > 1 and stringWidth(current[:cut], _FONT, _FONT_SIZE) > max_width:
                cut -= 1
            lines.append(current[:cut])
            current = current[cut:]

    if current:
        lines.append(current)

    if len(lines) > _MAX_LINES:
        lines = lines[:_MAX_LINES]
        last = lines[-1]
        while last and stringWidth(f"{last}…", _FONT, _FONT_SIZE) > max_width:
            last = last[:-1]
        lines[-1] = f"{last}…"

    return lines


def _measure(
    lines: list[str], *, max_text_w: float = _MAX_TEXT_WIDTH
) -> tuple[float, float]:
    widest = max(
        (stringWidth(line, _FONT, _FONT_SIZE) for line in lines), default=40.0
    )
    width = max(
        _MIN_BOX_WIDTH,
        min(widest + 2 * _H_PADDING, max_text_w + 2 * _H_PADDING),
    )
    height = len(lines) * _LINE_HEIGHT + 2 * _V_PADDING
    return width, height


# --------------------------------------------------------------------------- #
# Flowchart Standar ANSI X3.5-1970 & ISO 5807:1985
# --------------------------------------------------------------------------- #


def _infer_symbol(node: DiagramNode, *, out_deg: int) -> str:
    """Tentukan simbol standar ANSI/ISO bila model mengisi 'auto'."""
    if node.simbol and node.simbol != "auto":
        return node.simbol

    low = (node.label or "").strip().lower()
    if low.startswith(
        ("mulai", "start", "awal", "selesai", "akhir", "stop", "end", "tamat")
    ):
        return "terminal"
    if (
        out_deg >= 2
        or "?" in low
        or low.startswith(("apakah ", "jika ", "cek ", "periksa ", "uji "))
    ):
        return "keputusan"
    if low.startswith(("cetak ", "laporan ", "dokumen ", "buat laporan")):
        return "dokumen"
    if low.startswith(
        (
            "input",
            "masukkan",
            "baca ",
            "terima ",
            "output",
            "tampilkan",
            "kirim ",
            "data ",
        )
    ):
        return "input_output"
    if any(
        kw in low
        for kw in ("database", "basis data", "simpan ke", "arsip", "penyimpanan")
    ):
        return "penyimpanan"
    if low.startswith(("siapkan ", "inisialisasi", "persiapan", "atur ")):
        return "persiapan"
    if low.startswith(("subproses", "prosedur ", "panggil ", "fungsi ")):
        return "subproses"
    return "proses"


def _measure_ansi_symbol(
    label: str, shape: str
) -> tuple[list[str], float, float]:
    """Hitung ukuran kotak sesuai rasio dimensi & zona teks aman ANSI/ISO."""
    max_tw_by_shape = {
        "terminal": 112.0,
        "keputusan": 88.0,
        "input_output": 108.0,
        "persiapan": 108.0,
        "subproses": 108.0,
        "dokumen": 114.0,
        "penyimpanan": 106.0,
        "konektor": 24.0,
        "proses": 124.0,
    }
    max_tw = max_tw_by_shape.get(shape, 124.0)
    lines = wrap_label(label, max_tw)
    widest = max(
        (stringWidth(line, _FONT, _FONT_SIZE) for line in lines), default=32.0
    )
    text_h = len(lines) * _LINE_HEIGHT

    if shape == "terminal":
        height = max(28.0, text_h + 12.0)
        width = max(92.0, widest + 28.0, height * 2.15)
        return lines, width, height

    if shape == "keputusan":
        # Persegi teks (widest x text_h) aman di dalam belah ketupat (w x h)
        # jika widest/w + text_h/h < 0.90.
        width = max(128.0, widest * 2.0 + 24.0)
        height = max(62.0, text_h * 2.15 + 22.0, width * 0.52)
        return lines, width, height

    if shape == "input_output":
        height = max(34.0, text_h + 14.0)
        slant = min(14.0, height * 0.28)
        width = max(106.0, widest + 2 * slant + 18.0)
        return lines, width, height

    if shape in {"persiapan", "subproses"}:
        height = max(34.0, text_h + 14.0)
        width = max(108.0, widest + 34.0)
        return lines, width, height

    if shape == "dokumen":
        height = max(38.0, text_h + 20.0)
        width = max(104.0, widest + 22.0)
        return lines, width, height

    if shape == "penyimpanan":
        height = max(42.0, text_h + 22.0)
        width = max(102.0, widest + 22.0)
        return lines, width, height

    if shape == "konektor":
        diam = max(28.0, widest + 14.0, text_h + 12.0)
        return lines, diam, diam

    # Proses standar ANSI 3.2.2 (persegi panjang tegas).
    height = max(34.0, text_h + 14.0)
    width = max(100.0, widest + 22.0)
    return lines, width, height


def _classify_flow_edges(
    spec: DiagramSpec, shapes: dict[str, str]
) -> tuple[list[DiagramEdge], set[tuple[str, str]]]:
    """Pisahkan sisi maju (DAG) dan sisi balik (loop) via DFS aman siklus."""
    order = [node.id for node in spec.nodes]
    indeg = {k: 0 for k in order}
    outgoing: dict[str, list[str]] = {k: [] for k in order}
    for edge in spec.edges:
        indeg[edge.ke] += 1
        outgoing[edge.dari].append(edge.ke)

    # Prioritaskan terminal awal / node tanpa sisi masuk sebagai titik DFS.
    starts = [k for k in order if indeg[k] == 0]
    starts.sort(key=lambda k: (0 if shapes.get(k) == "terminal" else 1, order.index(k)))
    for k in order:
        if k not in starts:
            starts.append(k)

    visited: set[str] = set()
    in_stack: set[str] = set()
    back_pairs: set[tuple[str, str]] = set()

    def dfs(u: str) -> None:
        visited.add(u)
        in_stack.add(u)
        for v in outgoing[u]:
            if v in in_stack:
                back_pairs.add((u, v))
            elif v not in visited:
                dfs(v)
        in_stack.remove(u)

    for root in starts:
        if root not in visited:
            dfs(root)

    forward = [e for e in spec.edges if (e.dari, e.ke) not in back_pairs]
    return forward, back_pairs


def _flow_layers(
    spec: DiagramSpec, forward_edges: list[DiagramEdge]
) -> list[list[str]]:
    """Susun lapisan atas-ke-bawah pada DAG dan urutkan dengan barycenter."""
    order = [node.id for node in spec.nodes]
    index_of = {k: idx for idx, k in enumerate(order)}
    parents: dict[str, list[str]] = {k: [] for k in order}
    children: dict[str, list[str]] = {k: [] for k in order}

    for edge in forward_edges:
        children[edge.dari].append(edge.ke)
        parents[edge.ke].append(edge.dari)

    # Relaksasi lintasan terpanjang pada DAG.
    layer: dict[str, int] = {k: 0 for k in order}
    for _ in range(len(order)):
        changed = False
        for edge in forward_edges:
            if layer[edge.ke] < layer[edge.dari] + 1:
                layer[edge.ke] = layer[edge.dari] + 1
                changed = True
        if not changed:
            break

    depth = max(layer.values(), default=0) + 1
    rows: list[list[str]] = [[] for _ in range(depth)]
    for k in order:
        rows[layer[k]].append(k)
    rows = [r for r in rows if r]

    # Urutkan node per baris berdasarkan rata-rata posisi induknya (minim silang).
    pos_in_row: dict[str, float] = {}
    for row_idx, row in enumerate(rows):
        if row_idx > 0:
            def _bary(key: str) -> tuple[float, int]:
                p_list = [pos_in_row[p] for p in parents[key] if p in pos_in_row]
                avg = sum(p_list) / len(p_list) if p_list else float(index_of[key])
                return (avg, index_of[key])

            row.sort(key=_bary)
        for col_idx, key in enumerate(row):
            pos_in_row[key] = float(col_idx)

    return rows


def _wrap_flow_row(
    row: list[str],
    sizes: dict[str, tuple[list[str], float, float]],
    max_width: float,
) -> list[list[str]]:
    chunks: list[list[str]] = []
    current: list[str] = []
    cur_w = 0.0
    for key in row:
        w = sizes[key][1]
        added = w if not current else cur_w + _FLOW_COL_GAP + w
        if current and added > max_width:
            chunks.append(current)
            current = [key]
            cur_w = w
        else:
            current.append(key)
            cur_w = added
    if current:
        chunks.append(current)
    return chunks


def _segment_hits_box(
    p1: tuple[float, float],
    p2: tuple[float, float],
    box: Box,
    margin: float = 4.0,
) -> bool:
    """Cek apakah segmen ortogonal memotong bagian dalam kotak."""
    x1, y1 = p1
    x2, y2 = p2
    bx0 = box.x - margin
    bx1 = box.x + box.width + margin
    by0 = box.y - margin
    by1 = box.y + box.height + margin

    if abs(x1 - x2) < 1e-3:
        lo_y, hi_y = min(y1, y2), max(y1, y2)
        return bx0 < x1 < bx1 and hi_y > by0 and lo_y < by1
    if abs(y1 - y2) < 1e-3:
        lo_x, hi_x = min(x1, x2), max(x1, x2)
        return by0 < y1 < by1 and hi_x > bx0 and lo_x < bx1
    return False


def _route_flow_links(
    boxes: list[Box],
    box_map: dict[str, Box],
    row_of: dict[str, int],
    row_bounds: list[tuple[float, float]],
    spec: DiagramSpec,
    back_pairs: set[tuple[str, str]],
) -> list[Link]:
    """Hitung jalur garis penghubung 100% ortogonal standar ANSI/ISO."""
    min_box_x = min((b.x for b in boxes), default=0.0)
    max_box_x = max((b.x + b.width for b in boxes), default=100.0)
    right_lanes = 0
    left_lanes = 0
    gutter_use: dict[int, int] = {}

    links: list[Link] = []
    for edge in spec.edges:
        src = box_map.get(edge.dari)
        dst = box_map.get(edge.ke)
        if src is None or dst is None:
            continue

        r_src = row_of[edge.dari]
        r_dst = row_of[edge.ke]
        is_rev = (edge.dari, edge.ke) in back_pairs or r_dst <= r_src
        other_boxes = [b for b in boxes if b.key not in (edge.dari, edge.ke)]

        # 1) Loop balik / reverse flow -> jalur samping luar kanan (ANSI 4.4.1).
        if is_rev:
            use_left = (src.center_x + dst.center_x) / 2 < (min_box_x + max_box_x) / 2 - 20
            if use_left:
                lane_x = min_box_x - _LANE_OFFSET - left_lanes * _LANE_STEP
                left_lanes += 1
                p0 = (src.x, src.center_y)
                p3 = (dst.x, dst.center_y)
                lbl_pt = (p0[0] - 14.0, p0[1] - 7.0)
            else:
                lane_x = max_box_x + _LANE_OFFSET + right_lanes * _LANE_STEP
                right_lanes += 1
                p0 = (src.x + src.width, src.center_y)
                p3 = (dst.x + dst.width, dst.center_y)
                lbl_pt = (p0[0] + 14.0, p0[1] - 7.0)
            pts = [p0, (lane_x, p0[1]), (lane_x, p3[1]), p3]
            links.append(
                Link(
                    source=edge.dari,
                    target=edge.ke,
                    label=edge.label,
                    start=pts[0],
                    end=pts[-1],
                    points=pts,
                    is_reverse=True,
                    label_pos=lbl_pt if edge.label else None,
                )
            )
            continue

        # 2) Langkah vertikal lurus sejajar (tanpa halangan di antara).
        if abs(src.center_x - dst.center_x) <= 4.0:
            p0 = (src.center_x, src.y + src.height)
            p1 = (src.center_x, dst.y)
            blocked = any(_segment_hits_box(p0, p1, b) for b in other_boxes)
            if not blocked:
                pts = [p0, p1]
                mid_y = (p0[1] + p1[1]) / 2
                lbl_pt = (p0[0] + 16.0, mid_y)
                links.append(
                    Link(
                        source=edge.dari,
                        target=edge.ke,
                        label=edge.label,
                        start=pts[0],
                        end=pts[-1],
                        points=pts,
                        label_pos=lbl_pt if edge.label else None,
                    )
                )
                continue

        # 3) Baris bersebelahan (r_dst == r_src + 1): siku ortogonal rapi.
        if r_dst == r_src + 1:
            # Untuk simbol keputusan (belah ketupat), keluar dari ujung kiri/kanan.
            if src.shape == "keputusan" and abs(dst.center_x - src.center_x) > 10.0:
                if dst.center_x > src.center_x:
                    p0 = (src.x + src.width, src.center_y)
                    lbl_pt = (p0[0] + 16.0, p0[1] - 7.0)
                else:
                    p0 = (src.x, src.center_y)
                    lbl_pt = (p0[0] - 16.0, p0[1] - 7.0)
                corner = (dst.center_x, src.center_y)
                p2 = (dst.center_x, dst.y)
                blocked = any(
                    _segment_hits_box(p0, corner, b)
                    or _segment_hits_box(corner, p2, b)
                    for b in other_boxes
                )
                if not blocked:
                    pts = [p0, corner, p2]
                    links.append(
                        Link(
                            source=edge.dari,
                            target=edge.ke,
                            label=edge.label,
                            start=pts[0],
                            end=pts[-1],
                            points=pts,
                            label_pos=lbl_pt if edge.label else None,
                        )
                    )
                    continue

            # Siku 3-segmen lewat lorong horizontal antar baris.
            slot = gutter_use.get(r_src, 0)
            gutter_use[r_src] = slot + 1
            y_top = row_bounds[r_src][1]
            y_bot = row_bounds[r_dst][0]
            gutter_y = (y_top + y_bot) / 2 + ((slot % 3) - 1) * 4.5
            gutter_y = max(y_top + 6.0, min(y_bot - 6.0, gutter_y))
            p0 = (src.center_x, src.y + src.height)
            p1 = (src.center_x, gutter_y)
            p2 = (dst.center_x, gutter_y)
            p3 = (dst.center_x, dst.y)
            lbl_pt = ((p1[0] + p2[0]) / 2, gutter_y - 6.0)
            links.append(
                Link(
                    source=edge.dari,
                    target=edge.ke,
                    label=edge.label,
                    start=p0,
                    end=p3,
                    points=[p0, p1, p2, p3],
                    label_pos=lbl_pt if edge.label else None,
                )
            )
            continue

        # 4) Lompatan multi-baris (> 1 baris) -> jalur luar agar tidak menembus kotak.
        go_left = (src.center_x + dst.center_x) / 2 < (min_box_x + max_box_x) / 2
        if go_left:
            lane_x = min_box_x - _LANE_OFFSET - left_lanes * _LANE_STEP
            left_lanes += 1
            p0 = (src.x, src.center_y)
            lbl_pt = (p0[0] - 14.0, p0[1] - 7.0)
        else:
            lane_x = max_box_x + _LANE_OFFSET + right_lanes * _LANE_STEP
            right_lanes += 1
            p0 = (src.x + src.width, src.center_y)
            lbl_pt = (p0[0] + 14.0, p0[1] - 7.0)

        prev_bottom = row_bounds[r_dst - 1][1]
        cur_top = row_bounds[r_dst][0]
        entry_gutter = (prev_bottom + cur_top) / 2
        pts = [
            p0,
            (lane_x, p0[1]),
            (lane_x, entry_gutter),
            (dst.center_x, entry_gutter),
            (dst.center_x, dst.y),
        ]
        links.append(
            Link(
                source=edge.dari,
                target=edge.ke,
                label=edge.label,
                start=pts[0],
                end=pts[-1],
                points=pts,
                label_pos=lbl_pt if edge.label else None,
            )
        )

    return links


def _normalize_layout(
    boxes: list[Box],
    links: list[Link],
    *,
    judul: str,
    jenis: str,
    pad: float = 8.0,
) -> DiagramLayout:
    """Geser seluruh koordinat agar >= 0 dan hitung kotak batas aktual."""
    xs: list[float] = []
    ys: list[float] = []
    for box in boxes:
        xs.extend([box.x, box.x + box.width])
        ys.extend([box.y, box.y + box.height])
    for link in links:
        for px, py in link.points or [link.start, link.end]:
            xs.append(px)
            ys.append(py)
        if link.label and link.label_pos:
            lw = stringWidth(link.label, _FONT, 7.2) / 2 + 4.0
            xs.extend([link.label_pos[0] - lw, link.label_pos[0] + lw])
            ys.extend([link.label_pos[1] - 6.0, link.label_pos[1] + 6.0])

    if not xs or not ys:
        return DiagramLayout(width=1.0, height=1.0, judul=judul, jenis=jenis)

    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    dx = pad - min_x
    dy = pad - min_y

    for box in boxes:
        box.x += dx
        box.y += dy
    for link in links:
        link.start = (link.start[0] + dx, link.start[1] + dy)
        link.end = (link.end[0] + dx, link.end[1] + dy)
        link.points = [(px + dx, py + dy) for px, py in link.points]
        if link.label_pos is not None:
            link.label_pos = (link.label_pos[0] + dx, link.label_pos[1] + dy)

    return DiagramLayout(
        width=max(1.0, (max_x - min_x) + 2 * pad),
        height=max(1.0, (max_y - min_y) + 2 * pad),
        boxes=boxes,
        links=links,
        judul=judul,
        jenis=jenis,
    )


def _layout_flow(spec: DiagramSpec, max_width: float) -> DiagramLayout:
    out_deg = {n.id: 0 for n in spec.nodes}
    for edge in spec.edges:
        out_deg[edge.dari] += 1

    shapes = {
        n.id: _infer_symbol(n, out_deg=out_deg[n.id]) for n in spec.nodes
    }
    sizes = {
        n.id: _measure_ansi_symbol(n.label, shapes[n.id]) for n in spec.nodes
    }

    forward_edges, back_pairs = _classify_flow_edges(spec, shapes)
    raw_rows = _flow_layers(spec, forward_edges)

    # Sisakan ruang untuk lorong routing loop/cabang di kiri & kanan.
    inner_max_w = max(240.0, max_width - 56.0)
    visual_rows: list[tuple[int, list[str]]] = []
    for level_idx, row in enumerate(raw_rows):
        for sub_row in _wrap_flow_row(row, sizes, inner_max_w):
            visual_rows.append((level_idx, sub_row))

    boxes: list[Box] = []
    box_map: dict[str, Box] = {}
    row_of: dict[str, int] = {}
    row_bounds: list[tuple[float, float]] = []
    cursor_y = 0.0

    for vis_idx, (level_idx, sub_row) in enumerate(visual_rows):
        widths = [sizes[k][1] for k in sub_row]
        heights = [sizes[k][2] for k in sub_row]
        row_h = max(heights)
        total_w = sum(widths) + _FLOW_COL_GAP * (len(sub_row) - 1)
        start_x = max(0.0, (inner_max_w - total_w) / 2)

        for key, bw, bh in zip(sub_row, widths, heights, strict=True):
            box = Box(
                key=key,
                lines=sizes[key][0],
                x=start_x,
                y=cursor_y + (row_h - bh) / 2,
                width=bw,
                height=bh,
                level=level_idx,
                shape=shapes[key],
            )
            boxes.append(box)
            box_map[key] = box
            row_of[key] = vis_idx
            start_x += bw + _FLOW_COL_GAP

        row_bounds.append((cursor_y, cursor_y + row_h))
        cursor_y += row_h + _FLOW_ROW_GAP

    links = _route_flow_links(
        boxes, box_map, row_of, row_bounds, spec, back_pairs
    )
    return _normalize_layout(
        boxes, links, judul=spec.judul, jenis="alur", pad=10.0
    )


def split_flowchart_pages(
    spec: DiagramSpec, *, max_layers: int = 6
) -> list[DiagramSpec]:
    """Pecah flowchart panjang memakai simbol Konektor ANSI X3.5 (3.4.1 / 4.8).

    Jika sebuah flowchart memiliki lebih dari `max_layers` tingkat dan memiliki
    titik potong bersih (tepat 1 sisi maju yang melintasi batas lapisan tanpa
    loop lintas-halaman), flowchart dipecah menjadi 2+ halaman dengan pasangan
    lingkaran konektor (`A` keluar → `A` masuk) agar teks tetap besar & terbaca.
    """
    if spec.jenis != "alur" or len(spec.nodes) <= max_layers:
        return [spec]

    out_deg = {n.id: 0 for n in spec.nodes}
    for edge in spec.edges:
        out_deg[edge.dari] += 1
    shapes = {n.id: _infer_symbol(n, out_deg=out_deg[n.id]) for n in spec.nodes}
    forward_edges, _ = _classify_flow_edges(spec, shapes)
    rows = _flow_layers(spec, forward_edges)

    if len(rows) <= max_layers:
        return [spec]

    layer_of = {k: idx for idx, row in enumerate(rows) for k in row}

    # Cari titik potong terbaik dekat `max_layers - 1` yang hanya dilewati 1 sisi.
    cut_layer: int | None = None
    crossing_edge: DiagramEdge | None = None
    for candidate in range(max_layers - 1, 2, -1):
        top_set = {k for k, lyr in layer_of.items() if lyr < candidate}
        bot_set = {k for k, lyr in layer_of.items() if lyr >= candidate}
        cross_down = [
            e for e in spec.edges if e.dari in top_set and e.ke in bot_set
        ]
        cross_up = [
            e for e in spec.edges if e.dari in bot_set and e.ke in top_set
        ]
        if len(cross_down) == 1 and not cross_up:
            cut_layer = candidate
            crossing_edge = cross_down[0]
            break

    if cut_layer is None or crossing_edge is None:
        return [spec]

    top_ids = {k for k, lyr in layer_of.items() if lyr < cut_layer}
    bot_ids = {k for k, lyr in layer_of.items() if lyr >= cut_layer}

    conn_out = DiagramNode(id="__conn_out_a", label="A", simbol="konektor")
    conn_in = DiagramNode(id="__conn_in_a", label="A", simbol="konektor")

    top_nodes = [n for n in spec.nodes if n.id in top_ids] + [conn_out]
    top_edges = [
        e for e in spec.edges if e.dari in top_ids and e.ke in top_ids
    ] + [
        DiagramEdge(
            dari=crossing_edge.dari,
            ke=conn_out.id,
            label=crossing_edge.label,
        )
    ]

    bot_nodes = [conn_in] + [n for n in spec.nodes if n.id in bot_ids]
    bot_edges = [
        DiagramEdge(dari=conn_in.id, ke=crossing_edge.ke, label="")
    ] + [
        e for e in spec.edges if e.dari in bot_ids and e.ke in bot_ids
    ]

    part1 = DiagramSpec(
        jenis="alur",
        judul=f"{spec.judul} (Bagian 1)" if spec.judul else "Diagram Alur (Bagian 1)",
        nodes=top_nodes,
        edges=top_edges,
    )
    part2 = DiagramSpec(
        jenis="alur",
        judul=f"{spec.judul} (Bagian 2)" if spec.judul else "Diagram Alur (Bagian 2)",
        nodes=bot_nodes,
        edges=bot_edges,
    )
    return [part1, part2]


# --------------------------------------------------------------------------- #
# Peta Pikiran (Mindmap) — Pohon Horizontal Kiri-ke-Kanan Tanpa Tumpuk
# --------------------------------------------------------------------------- #


def _pick_mindmap_root(spec: DiagramSpec) -> str:
    """Pilih akar peta pikiran: node tanpa sisi masuk dengan cabang terbanyak."""
    order = [node.id for node in spec.nodes]
    indeg = {k: 0 for k in order}
    outdeg = {k: 0 for k in order}
    for edge in spec.edges:
        indeg[edge.ke] += 1
        outdeg[edge.dari] += 1

    zero_in = [k for k in order if indeg[k] == 0]
    if zero_in:
        return max(zero_in, key=lambda k: outdeg[k])
    return max(order, key=lambda k: outdeg[k])


def _build_mindmap_tree(
    spec: DiagramSpec, root_id: str
) -> tuple[dict[str, list[str]], dict[str, int], dict[tuple[str, str], str]]:
    """Bangun pohon rentang BFS yang rapi dari akar agar tidak ada siklus/tumpuk."""
    adj: dict[str, list[str]] = {node.id: [] for node in spec.nodes}
    edge_labels: dict[tuple[str, str], str] = {}

    for edge in spec.edges:
        adj[edge.dari].append(edge.ke)
        edge_labels[(edge.dari, edge.ke)] = edge.label
        if edge.dari not in adj[edge.ke]:
            adj[edge.ke].append(edge.dari)
            edge_labels.setdefault((edge.ke, edge.dari), edge.label)

    children: dict[str, list[str]] = {node.id: [] for node in spec.nodes}
    depths: dict[str, int] = {root_id: 0}
    queue: deque[str] = deque([root_id])

    while queue:
        cur = queue.popleft()
        for nxt in adj[cur]:
            if nxt in depths:
                continue
            depths[nxt] = depths[cur] + 1
            children[cur].append(nxt)
            queue.append(nxt)

    for node in spec.nodes:
        if node.id not in depths:
            depths[node.id] = 1
            children[root_id].append(node.id)

    return children, depths, edge_labels


def _layout_mindmap(spec: DiagramSpec, max_width: float) -> DiagramLayout:
    """Tata letak peta pikiran pohon kiri-ke-kanan yang rapi, bebas tumpang tindih."""
    nodes_by_id: dict[str, DiagramNode] = {n.id: n for n in spec.nodes}
    root_id = _pick_mindmap_root(spec)
    children, depths, edge_labels = _build_mindmap_tree(spec, root_id)

    max_depth = max(depths.values(), default=0)
    num_cols = max(1, max_depth + 1)

    gap = min(_TREE_COL_GAP, max(14.0, (max_width * 0.14) / max(1, num_cols - 1)))
    col_slot = max(68.0, (max_width - gap * max(0, num_cols - 1)) / num_cols)
    max_text_w = max(46.0, col_slot - 2 * _H_PADDING)

    sizes: dict[str, tuple[list[str], float, float]] = {}
    for key, node in nodes_by_id.items():
        lines = wrap_label(node.label, max_text_w)
        bw, bh = _measure(lines, max_text_w=max_text_w)
        bw = min(bw, col_slot)
        sizes[key] = (lines, bw, bh)

    col_widths = [0.0] * num_cols
    for key, depth in depths.items():
        col_widths[depth] = max(col_widths[depth], sizes[key][1])

    col_x: list[float] = []
    cur_x = 0.0
    for cw in col_widths:
        col_x.append(cur_x)
        cur_x += cw + gap
    total_w = max(1.0, cur_x - gap)

    subtree_h: dict[str, float] = {}

    def compute_height(key: str) -> float:
        kids = children[key]
        own_h = sizes[key][2]
        if not kids:
            subtree_h[key] = own_h
            return own_h
        kids_total = sum(compute_height(k) for k in kids) + _TREE_ROW_GAP * (
            len(kids) - 1
        )
        subtree_h[key] = max(own_h, kids_total)
        return subtree_h[key]

    total_h = compute_height(root_id)

    boxes: list[Box] = []
    box_map: dict[str, Box] = {}

    def place(key: str, top_y: float) -> None:
        lines, bw, bh = sizes[key]
        depth = depths[key]
        span = subtree_h[key]
        y = top_y + (span - bh) / 2
        box = Box(
            key=key,
            lines=lines,
            x=col_x[depth],
            y=y,
            width=bw,
            height=bh,
            level=depth,
            shape="mindmap",
        )
        boxes.append(box)
        box_map[key] = box

        kids = children[key]
        if not kids:
            return
        kids_total = sum(subtree_h[k] for k in kids) + _TREE_ROW_GAP * (len(kids) - 1)
        child_y = top_y + (span - kids_total) / 2
        for kid in kids:
            place(kid, child_y)
            child_y += subtree_h[kid] + _TREE_ROW_GAP

    place(root_id, 0.0)

    shift_x = max(0.0, (max_width - total_w) / 2)
    if shift_x > 0:
        for box in boxes:
            box.x += shift_x

    links: list[Link] = []
    for parent_id, kids in children.items():
        parent_box = box_map[parent_id]
        for kid_id in kids:
            kid_box = box_map[kid_id]
            start = (parent_box.x + parent_box.width, parent_box.center_y)
            end = (kid_box.x, kid_box.center_y)
            lbl = edge_labels.get((parent_id, kid_id), "")
            links.append(
                Link(
                    source=parent_id,
                    target=kid_id,
                    label=lbl,
                    start=start,
                    end=end,
                    points=[start, end],
                    label_pos=(
                        ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
                        if lbl
                        else None
                    ),
                )
            )

    return DiagramLayout(
        width=min(max_width, total_w + shift_x * 2),
        height=total_h,
        boxes=boxes,
        links=links,
        judul=spec.judul,
        jenis="peta_pikiran",
    )


def build_layout(spec: DiagramSpec, max_width: float) -> DiagramLayout:
    """Hitung tata letak diagram sesuai jenisnya."""
    if spec.jenis == "peta_pikiran":
        return _layout_mindmap(spec, max_width)
    return _layout_flow(spec, max_width)
