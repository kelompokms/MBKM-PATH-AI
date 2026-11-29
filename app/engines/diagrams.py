"""Tata letak diagram, dihitung sebagai matematika murni.

Modul ini TIDAK menggambar apa pun. Ia menerima spesifikasi diagram dari
model dan mengembalikan posisi kotak serta garis dalam satuan poin. Pemisahan
ini membuat tata letak bisa diuji tanpa membuka PDF, dan membuat penggambar
di lapisan `render` (baik PDF maupun PPTX) cukup menyalin koordinat.

Dua bentuk yang didukung:
- **Alur (`alur`)**: tata letak bertingkat atas-ke-bawah dengan pembungkusan
  baris otomatis agar tidak pernah meluber melewati lebar halaman.
- **Peta pikiran (`peta_pikiran`)**: tata letak pohon horizontal kiri-ke-kanan
  berhierarki (akar → cabang utama → sub-cabang) dengan tinggi sub-pohon
  dihitung dari bawah ke atas, sehingga kotak TIDAK pernah saling menumpuk
  dan garis penghubung TIDAK pernah menyilang kacau.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

from reportlab.pdfbase.pdfmetrics import stringWidth

from app.domain.schemas import DiagramNode, DiagramSpec

_FONT = "Helvetica"
_FONT_SIZE = 8.5
_LINE_HEIGHT = 11.0
_H_PADDING = 9.0
_V_PADDING = 6.0
_MIN_BOX_WIDTH = 74.0
_MAX_TEXT_WIDTH = 132.0
_MAX_LINES = 3
_ROW_GAP = 26.0
_COL_GAP = 12.0
_TREE_COL_GAP = 28.0
_TREE_ROW_GAP = 10.0


@dataclass
class Box:
    key: str
    lines: list[str]
    x: float
    y: float
    width: float
    height: float
    level: int = 1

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


@dataclass
class DiagramLayout:
    width: float
    height: float
    boxes: list[Box] = field(default_factory=list)
    links: list[Link] = field(default_factory=list)
    judul: str = ""

    def box(self, key: str) -> Box | None:
        for item in self.boxes:
            if item.key == key:
                return item
        return None


def wrap_label(text: str, max_width: float) -> list[str]:
    """Bungkus label menjadi baris yang muat di dalam kotak."""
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
# Diagram Alur (Flowchart)
# --------------------------------------------------------------------------- #


def _levels(spec: DiagramSpec) -> list[list[str]]:
    """Kelompokkan node per tingkat dengan lintasan terpanjang."""
    order = [node.id for node in spec.nodes]
    incoming: dict[str, int] = {key: 0 for key in order}
    outgoing: dict[str, list[str]] = {key: [] for key in order}

    for edge in spec.edges:
        incoming[edge.ke] += 1
        outgoing[edge.dari].append(edge.ke)

    roots = [key for key in order if incoming[key] == 0]
    if not roots:
        roots = [order[0]]

    level: dict[str, int] = {key: 0 for key in order}
    frontier = list(roots)

    for _ in range(len(order) + 1):
        next_frontier: list[str] = []
        changed = False
        for key in frontier:
            for target in outgoing[key]:
                if level[target] < level[key] + 1:
                    level[target] = level[key] + 1
                    next_frontier.append(target)
                    changed = True
        if not changed:
            break
        frontier = next_frontier

    depth = max(level.values()) + 1
    rows: list[list[str]] = [[] for _ in range(depth)]
    for key in order:
        rows[level[key]].append(key)
    return [row for row in rows if row]


def _node_sizes(
    spec: DiagramSpec, *, max_text_w: float = _MAX_TEXT_WIDTH
) -> dict[str, tuple[list[str], float, float]]:
    sizes: dict[str, tuple[list[str], float, float]] = {}
    for node in spec.nodes:
        lines = wrap_label(node.label, max_text_w)
        width, height = _measure(lines, max_text_w=max_text_w)
        sizes[node.id] = (lines, width, height)
    return sizes


def _wrap_flow_row(
    row: list[str],
    sizes: dict[str, tuple[list[str], float, float]],
    max_width: float,
) -> list[list[str]]:
    """Pecah baris flowchart yang terlalu lebar agar tidak meluber keluar halaman."""
    chunks: list[list[str]] = []
    current: list[str] = []
    cur_w = 0.0
    for key in row:
        w = sizes[key][1]
        added = w if not current else cur_w + _COL_GAP + w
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


def _flow_row(
    row: list[str],
    sizes: dict[str, tuple[list[str], float, float]],
    cursor_y: float,
    max_width: float,
    *,
    level_idx: int,
) -> tuple[list[Box], float, float]:
    widths = [sizes[key][1] for key in row]
    heights = [sizes[key][2] for key in row]
    row_height = max(heights)
    total = sum(widths) + _COL_GAP * (len(row) - 1)
    start_x = max(0.0, (max_width - total) / 2)

    boxes: list[Box] = []
    for key, width, height in zip(row, widths, heights, strict=True):
        boxes.append(
            Box(
                key=key,
                lines=sizes[key][0],
                x=start_x,
                y=cursor_y + (row_height - height) / 2,
                width=width,
                height=height,
                level=level_idx,
            )
        )
        start_x += width + _COL_GAP

    return boxes, row_height, total


def _add_flow_links(layout: DiagramLayout, spec: DiagramSpec) -> None:
    for edge in spec.edges:
        source = layout.box(edge.dari)
        target = layout.box(edge.ke)
        if source is None or target is None:
            continue
        same_row = (
            abs(source.center_y - target.center_y)
            < max(source.height, target.height) * 0.6
        )
        if same_row:
            # Sisi mendatar dalam baris yang sama.
            if source.center_x <= target.center_x:
                start = (source.x + source.width, source.center_y)
                end = (target.x, target.center_y)
            else:
                start = (source.x, source.center_y)
                end = (target.x + target.width, target.center_y)
        elif source.y < target.y:
            start = (source.center_x, source.y + source.height)
            end = (target.center_x, target.y)
        else:
            start = (source.center_x, source.y)
            end = (target.center_x, target.y + target.height)
        layout.links.append(
            Link(
                source=edge.dari,
                target=edge.ke,
                label=edge.label,
                start=start,
                end=end,
            )
        )


def _layout_flow(spec: DiagramSpec, max_width: float) -> DiagramLayout:
    rows = _levels(spec)
    sizes = _node_sizes(spec)

    boxes: list[Box] = []
    cursor_y = 0.0
    used_width = 0.0

    for level_idx, row in enumerate(rows):
        for sub_row in _wrap_flow_row(row, sizes, max_width):
            row_boxes, row_height, total = _flow_row(
                sub_row, sizes, cursor_y, max_width, level_idx=level_idx
            )
            boxes.extend(row_boxes)
            used_width = max(used_width, total)
            cursor_y += row_height + _ROW_GAP

    height = max(0.0, cursor_y - _ROW_GAP)
    layout = DiagramLayout(
        width=min(max_width, max(used_width, 1.0)),
        height=height,
        boxes=boxes,
        judul=spec.judul,
    )
    _add_flow_links(layout, spec)
    return layout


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

    # Node terisolasi (tanpa edge) tetap ditempelkan ke akar agar tidak hilang.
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

    # Bagi lebar halaman secara proporsional antar kolom kedalaman.
    gap = min(_TREE_COL_GAP, max(14.0, (max_width * 0.14) / max(1, num_cols - 1)))
    col_slot = max(
        68.0, (max_width - gap * max(0, num_cols - 1)) / num_cols
    )
    max_text_w = max(46.0, col_slot - 2 * _H_PADDING)

    sizes: dict[str, tuple[list[str], float, float]] = {}
    for key, node in nodes_by_id.items():
        lines = wrap_label(node.label, max_text_w)
        bw, bh = _measure(lines, max_text_w=max_text_w)
        bw = min(bw, col_slot)
        sizes[key] = (lines, bw, bh)

    # Lebar aktual per kolom agar garis tetap pendek dan proporsional.
    col_widths = [0.0] * num_cols
    for key, depth in depths.items():
        col_widths[depth] = max(col_widths[depth], sizes[key][1])

    col_x: list[float] = []
    cur_x = 0.0
    for cw in col_widths:
        col_x.append(cur_x)
        cur_x += cw + gap
    total_w = max(1.0, cur_x - gap)

    # Hitung tinggi sub-pohon dari daun ke akar agar setiap cabang punya ruang sendiri.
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

    # Pusatkan seluruh diagram secara horizontal di dalam max_width.
    shift_x = max(0.0, (max_width - total_w) / 2)
    if shift_x > 0:
        for box in boxes:
            box.x += shift_x

    links: list[Link] = []
    for parent_id, kids in children.items():
        parent_box = box_map[parent_id]
        for kid_id in kids:
            kid_box = box_map[kid_id]
            links.append(
                Link(
                    source=parent_id,
                    target=kid_id,
                    label=edge_labels.get((parent_id, kid_id), ""),
                    start=(parent_box.x + parent_box.width, parent_box.center_y),
                    end=(kid_box.x, kid_box.center_y),
                )
            )

    return DiagramLayout(
        width=min(max_width, total_w + shift_x * 2),
        height=total_h,
        boxes=boxes,
        links=links,
        judul=spec.judul,
    )


def build_layout(spec: DiagramSpec, max_width: float) -> DiagramLayout:
    """Hitung tata letak diagram sesuai jenisnya."""
    if spec.jenis == "peta_pikiran":
        return _layout_mindmap(spec, max_width)
    return _layout_flow(spec, max_width)
