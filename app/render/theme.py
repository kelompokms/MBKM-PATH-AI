"""Palet warna dan variasi tema visual untuk PDF & PPTX.

Menyediakan 5 tema terkurasi (`samudra`, `rimba`, `terakota`, `violet`,
`minimalis`) agar tampilan PDF dan presentasi PPTX tidak monoton. Setiap tema
mengatur palet warna sekaligus gaya tata letak header/cover-nya, dan tema bisa
dipilih otomatis mengikuti topik materi (`tema="auto"`) atau dipilih manual.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.styles import ParagraphStyle

# --- Palet bawaan (tetap diekspor untuk kompatibilitas modul lain) -----------
INK = colors.HexColor("#1A2233")
MUTED = colors.HexColor("#5A6472")
ACCENT = colors.HexColor("#2B5F8C")
ACCENT_SOFT = colors.HexColor("#E8F0F7")
RULE = colors.HexColor("#C9D3DF")
SOFT = colors.HexColor("#F4F6F9")
WHITE = colors.HexColor("#FFFFFF")

FONT = "Helvetica"
FONT_BOLD = "Helvetica-Bold"
FONT_ITALIC = "Helvetica-Oblique"

# --- Ukuran halaman ----------------------------------------------------------
PAGE_MARGIN = 52.0  # ≈ 1.8 cm
PAGE_WIDTH = 595.27  # A4
PAGE_HEIGHT = 841.89
CONTENT_WIDTH = PAGE_WIDTH - 2 * PAGE_MARGIN


@dataclass(frozen=True)
class ThemePalette:
    """Satu paket tema visual lengkap untuk PDF (hex) & PPTX (RGB)."""

    nama: str
    ink_hex: str
    muted_hex: str
    accent_hex: str
    accent_dark_hex: str
    accent_soft_hex: str
    rule_hex: str
    soft_hex: str
    header_style: str  # "banner" | "stripe" | "editorial" | "split" | "clean"

    @property
    def ink(self):
        return colors.HexColor(self.ink_hex)

    @property
    def muted(self):
        return colors.HexColor(self.muted_hex)

    @property
    def accent(self):
        return colors.HexColor(self.accent_hex)

    @property
    def accent_dark(self):
        return colors.HexColor(self.accent_dark_hex)

    @property
    def accent_soft(self):
        return colors.HexColor(self.accent_soft_hex)

    @property
    def rule(self):
        return colors.HexColor(self.rule_hex)

    @property
    def soft(self):
        return colors.HexColor(self.soft_hex)

    def rgb(self, hex_str: str) -> tuple[int, int, int]:
        h = hex_str.lstrip("#")
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


PALETTES: dict[str, ThemePalette] = {
    "samudra": ThemePalette(
        nama="samudra",
        ink_hex="#1A2233",
        muted_hex="#5A6472",
        accent_hex="#2B5F8C",
        accent_dark_hex="#183A5A",
        accent_soft_hex="#E8F0F7",
        rule_hex="#C9D3DF",
        soft_hex="#F4F6F9",
        header_style="banner",
    ),
    "rimba": ThemePalette(
        nama="rimba",
        ink_hex="#1B2A24",
        muted_hex="#4F635A",
        accent_hex="#2D6A4F",
        accent_dark_hex="#1B4332",
        accent_soft_hex="#E8F5EE",
        rule_hex="#C4DDD0",
        soft_hex="#F3F8F5",
        header_style="stripe",
    ),
    "terakota": ThemePalette(
        nama="terakota",
        ink_hex="#2B1F1B",
        muted_hex="#6D5850",
        accent_hex="#B84A27",
        accent_dark_hex="#7A2D15",
        accent_soft_hex="#FCEEE8",
        rule_hex="#E4C8BC",
        soft_hex="#FAF5F2",
        header_style="editorial",
    ),
    "violet": ThemePalette(
        nama="violet",
        ink_hex="#1E1B33",
        muted_hex="#5C5878",
        accent_hex="#5444A6",
        accent_dark_hex="#31276B",
        accent_soft_hex="#EFEBFD",
        rule_hex="#CFC8EA",
        soft_hex="#F6F5FB",
        header_style="split",
    ),
    "minimalis": ThemePalette(
        nama="minimalis",
        ink_hex="#1F2937",
        muted_hex="#5B6573",
        accent_hex="#0F766E",
        accent_dark_hex="#115E59",
        accent_soft_hex="#E6F4F1",
        rule_hex="#CBD5E1",
        soft_hex="#F8FAFC",
        header_style="clean",
    ),
}

_TOPIC_THEME_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "rimba",
        (
            "biologi",
            "fotosintesis",
            "tumbuhan",
            "ekosistem",
            "hutan",
            "lingkungan",
            "hewan",
            "anatomi",
            "sel",
            "alam",
            "pertanian",
        ),
    ),
    (
        "terakota",
        (
            "sejarah",
            "kerajaan",
            "budaya",
            "sastra",
            "bahasa",
            "sosiologi",
            "geografi",
            "ekonomi",
            "pancasila",
            "seni",
        ),
    ),
    (
        "violet",
        (
            "matematika",
            "aljabar",
            "geometri",
            "fisika",
            "informatika",
            "algoritma",
            "komputer",
            "pemrograman",
            "astronomi",
            "tata surya",
            "listrik",
        ),
    ),
    (
        "samudra",
        (
            "air",
            "hidrologi",
            "laut",
            "kimia",
            "fluida",
            "archimedes",
            "cuaca",
            "iklim",
        ),
    ),
)


def pick_palette(tema: str | None = None, *, seed_text: str = "") -> ThemePalette:
    """Pilih palet tema secara eksplisit atau otomatis mengikuti topik materi."""
    key = (tema or "").strip().lower()
    if key in PALETTES:
        return PALETTES[key]

    lowered = (seed_text or "").lower()
    for palette_name, keywords in _TOPIC_THEME_HINTS:
        if any(kw in lowered for kw in keywords):
            return PALETTES[palette_name]

    # Bila topik umum, variasi deterministik dari judul agar tidak selalu biru.
    names = list(PALETTES)
    digest = hashlib.sha256(lowered.encode("utf-8")).digest()
    return PALETTES[names[digest[0] % len(names)]]


# --- Gaya paragraf bawaan ----------------------------------------------------
TITLE = ParagraphStyle(
    "title",
    fontName=FONT_BOLD,
    fontSize=17,
    leading=21,
    textColor=INK,
    spaceAfter=6,
    alignment=TA_LEFT,
)

SUBTITLE = ParagraphStyle(
    "subtitle",
    fontName=FONT,
    fontSize=10,
    leading=15,
    textColor=MUTED,
    spaceAfter=2,
)

SECTION = ParagraphStyle(
    "section",
    fontName=FONT_BOLD,
    fontSize=12.5,
    leading=16,
    textColor=ACCENT,
    spaceBefore=14,
    spaceAfter=6,
)

BODY = ParagraphStyle(
    "body",
    fontName=FONT,
    fontSize=10,
    leading=15,
    textColor=INK,
    spaceAfter=6,
)

BULLET = ParagraphStyle(
    "bullet",
    parent=BODY,
    leftIndent=14,
    bulletIndent=4,
    spaceAfter=3,
)

CAPTION = ParagraphStyle(
    "caption",
    fontName=FONT_ITALIC,
    fontSize=8.5,
    leading=11,
    textColor=MUTED,
    spaceBefore=3,
    spaceAfter=10,
)

SMALL = ParagraphStyle(
    "small",
    fontName=FONT,
    fontSize=8.5,
    leading=11.5,
    textColor=MUTED,
)

TABLE_HEADER = ParagraphStyle(
    "table_header",
    fontName=FONT_BOLD,
    fontSize=8.5,
    leading=11,
    textColor=WHITE,
)

TABLE_HEADER_CENTER = ParagraphStyle(
    "table_header_center",
    parent=TABLE_HEADER,
    alignment=1,
)

TABLE_CELL = ParagraphStyle(
    "table_cell",
    fontName=FONT,
    fontSize=8.5,
    leading=11,
    textColor=INK,
)

TABLE_CELL_CENTER = ParagraphStyle(
    "table_cell_center",
    parent=TABLE_CELL,
    alignment=1,
)

TABLE_CELL_TINY = ParagraphStyle(
    "table_cell_tiny",
    fontName=FONT,
    fontSize=7.5,
    leading=10,
    textColor=INK,
)
