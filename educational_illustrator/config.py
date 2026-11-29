"""Konfigurasi terpusat dan preset gaya visual per jenjang & kategori mapel."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

OPENROUTER_BASE_URL = os.getenv(
    "OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"
).rstrip("/")
OPENROUTER_REFERER = os.getenv(
    "PATH_AI_OPENROUTER_REFERER", "https://ai.pathclass.app"
)
OPENROUTER_TITLE = os.getenv("PATH_AI_OPENROUTER_TITLE", "PATH-AI Illustrator")

DIRECTOR_MODEL = os.getenv("EDUCATIONAL_DIRECTOR_MODEL", "google/gemini-2.5-flash")
IMAGE_MODEL = os.getenv(
    "PATH_AI_MODEL_IMAGE", "bytedance-seed/seedream-5-0-flash"
)
DEFAULT_IMAGE_SIZE = "2K"
DEFAULT_OUTPUT_DIR = Path(
    os.getenv("EDUCATIONAL_ILLUSTRATOR_OUTPUT_DIR", "output_illustrations")
)

NEGATIVE_CONSTRAINTS = (
    "no messy text, no gibberish letters, no watermark, no cluttered background, "
    "anatomically and scientifically coherent"
)

# Preset gaya visual berdasarkan kombinasi Jenjang dan Kategori Mapel.
STYLE_PRESETS: dict[str, dict[str, str]] = {
    "SD": {
        "Sains/IPA": (
            "warm 2D educational storybook vector illustration, friendly proportions, "
            "soft pastel daylight, clear visual storytelling, clean white background"
        ),
        "Matematika": (
            "playful clean 2D flat educational vector illustration, colorful geometric "
            "manipulatives, crisp shapes, bright inviting daylight, pure white background"
        ),
        "Sosial/Sejarah": (
            "warm storybook editorial vector illustration, approachable historical "
            "characters, gentle earthy palette, clear cultural setting, bright daylight"
        ),
        "Bahasa/Sastra": (
            "whimsical 2D picture-book editorial illustration, expressive storytelling "
            "composition, warm soft colors, uncluttered clean background"
        ),
        "Umum": (
            "friendly 2D educational textbook vector illustration, crisp outlines, "
            "bright harmonious colors, uncluttered pure white background"
        ),
    },
    "SMP": {
        "Sains/IPA": (
            "clean isometric scientific cutaway diagram, crisp vector lines, accurate "
            "proportions, studio soft lighting, uncluttered pure white background"
        ),
        "Matematika": (
            "precision modern textbook vector illustration, clean geometric perspective, "
            "subtle depth shading, cool balanced blue-teal palette, pure white background"
        ),
        "Sosial/Sejarah": (
            "editorial flat vector historical illustration, rich muted color palette, "
            "clear narrative composition, balanced lighting"
        ),
        "Bahasa/Sastra": (
            "modern editorial narrative illustration, refined flat shading, expressive "
            "focal scene, harmonious color contrast, clean background"
        ),
        "Umum": (
            "modern clean 2D educational infographic illustration, crisp vector shapes, "
            "balanced academic color palette, pure white background"
        ),
    },
    "SMA": {
        "Sains/IPA": (
            "clean isometric scientific cutaway diagram, crisp vector lines, accurate "
            "proportions, studio soft lighting, uncluttered pure white background"
        ),
        "Matematika": (
            "high-precision academic geometric vector illustration, clean spatial "
            "projection, crisp analytical contrast, studio lighting, pure white background"
        ),
        "Sosial/Sejarah": (
            "editorial flat vector historical illustration, rich muted color palette, "
            "clear narrative composition, balanced lighting"
        ),
        "Bahasa/Sastra": (
            "sophisticated editorial book illustration, subtle textured flat shading, "
            "symbolic visual composition, refined muted palette, clean layout"
        ),
        "Umum": (
            "high-clarity academic textbook vector illustration, clean visual hierarchy, "
            "studio soft lighting, uncluttered pure white background"
        ),
    },
    "Umum": {
        "Sains/IPA": (
            "clean scientific textbook cutaway illustration, crisp vector details, "
            "accurate proportions, bright studio lighting, pure white background"
        ),
        "Matematika": (
            "clean modern geometric visual diagram, crisp lines, balanced analytical "
            "color harmony, uncluttered pure white background"
        ),
        "Sosial/Sejarah": (
            "editorial flat vector historical illustration, rich muted color palette, "
            "clear narrative composition, balanced lighting"
        ),
        "Bahasa/Sastra": (
            "clean editorial narrative illustration, expressive visual scene, balanced "
            "warm lighting, uncluttered background"
        ),
        "Umum": (
            "modern high-clarity educational editorial illustration, crisp vector forms, "
            "harmonious colors, soft studio lighting, pure white background"
        ),
    },
}

_JENJANG_ALIASES = {
    "sd": "SD",
    "mi": "SD",
    "sekolah dasar": "SD",
    "smp": "SMP",
    "mts": "SMP",
    "sekolah menengah pertama": "SMP",
    "sma": "SMA",
    "smk": "SMA",
    "ma": "SMA",
    "sekolah menengah atas": "SMA",
    "umum": "Umum",
    "kuliah": "SMA",
    "mahasiswa": "SMA",
}

_MAPEL_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "Sains/IPA",
        (
            "ipa",
            "sains",
            "biologi",
            "fisika",
            "kimia",
            "geologi",
            "astronomi",
            "ekologi",
            "kesehatan",
            "informatika",
            "komputer",
            "teknologi",
        ),
    ),
    (
        "Matematika",
        ("matematika", "math", "aljabar", "geometri", "kalkulus", "statistika"),
    ),
    (
        "Sosial/Sejarah",
        (
            "ips",
            "sosial",
            "sejarah",
            "geografi",
            "ekonomi",
            "sosiologi",
            "ppkn",
            "pancasila",
            "kewarganegaraan",
            "antropologi",
        ),
    ),
    (
        "Bahasa/Sastra",
        ("bahasa", "sastra", "indonesia", "inggris", "seni", "budaya", "puisi"),
    ),
)


def normalize_jenjang(jenjang: str | None) -> str:
    """Petakan input bebas jenjang (mis. 'SMP kelas VII') ke kunci `STYLE_PRESETS`."""
    raw = (jenjang or "").strip().lower()
    if not raw:
        return "Umum"
    for alias, canonical in _JENJANG_ALIASES.items():
        if raw == alias or alias in raw.split():
            return canonical
    for alias, canonical in _JENJANG_ALIASES.items():
        if alias in raw:
            return canonical
    return "Umum"


def normalize_mapel(mapel: str | None) -> str:
    """Petakan nama mata pelajaran bebas ke kategori mapel `STYLE_PRESETS`."""
    raw = (mapel or "").strip().lower()
    if not raw:
        return "Umum"
    for category, keywords in _MAPEL_KEYWORDS:
        if any(kw in raw for kw in keywords):
            return category
    return "Umum"


def get_style_preset(jenjang: str | None, mapel: str | None) -> str:
    """Ambil preset gaya visual paling tepat untuk kombinasi jenjang & mapel."""
    j_key = normalize_jenjang(jenjang)
    m_key = normalize_mapel(mapel)
    return STYLE_PRESETS.get(j_key, STYLE_PRESETS["Umum"]).get(
        m_key, STYLE_PRESETS["Umum"]["Umum"]
    )


@dataclass(frozen=True)
class IllustratorConfig:
    """Konfigurasi runtime untuk seluruh pipeline `educational_illustrator`."""

    api_key: str
    base_url: str = OPENROUTER_BASE_URL
    director_model: str = DIRECTOR_MODEL
    image_model: str = IMAGE_MODEL
    image_size: str = DEFAULT_IMAGE_SIZE
    output_dir: Path = DEFAULT_OUTPUT_DIR
    request_timeout: float = 120.0
    max_retries: int = 3
    referer: str = OPENROUTER_REFERER
    title: str = OPENROUTER_TITLE

    @classmethod
    def from_env(cls, *, output_dir: str | Path | None = None) -> IllustratorConfig:
        load_dotenv()
        api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
        if not api_key:
            raise ValueError(
                "OPENROUTER_API_KEY belum diisi. Salin .env.example menjadi .env "
                "lalu masukkan API key OpenRouter Anda."
            )
        return cls(
            api_key=api_key,
            base_url=os.getenv(
                "OPENROUTER_BASE_URL", OPENROUTER_BASE_URL
            ).rstrip("/"),
            director_model=os.getenv("EDUCATIONAL_DIRECTOR_MODEL", DIRECTOR_MODEL),
            image_model=os.getenv("PATH_AI_MODEL_IMAGE", IMAGE_MODEL),
            output_dir=Path(output_dir) if output_dir else DEFAULT_OUTPUT_DIR,
        )
