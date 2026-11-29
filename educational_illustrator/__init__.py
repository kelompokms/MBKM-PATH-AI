"""Educational Illustrator — Pipeline produksi ekstraksi materi & ilustrasi 2K.

Menggunakan arsitektur 2-Step Art Director + Self-Refinement pada
`google/gemini-2.5-flash` dan render beresolusi 2K pada
`bytedance-seed/seedream-5-0-flash` melalui OpenRouter API.
"""

from educational_illustrator.config import (
    DIRECTOR_MODEL,
    IMAGE_MODEL,
    STYLE_PRESETS,
    IllustratorConfig,
    get_style_preset,
)
from educational_illustrator.director import (
    ConceptExtraction,
    VisualPromptSpec,
    design_visual_prompts,
    extract_pedagogical_concepts,
)
from educational_illustrator.parser import parse_teaching_material
from educational_illustrator.pipeline import (
    create_illustrations_from_file,
    create_illustrations_from_file_async,
    regenerate_with_edit,
    regenerate_with_edit_async,
)
from educational_illustrator.renderer import render_illustration, render_illustration_async

__all__ = [
    "DIRECTOR_MODEL",
    "IMAGE_MODEL",
    "STYLE_PRESETS",
    "IllustratorConfig",
    "ConceptExtraction",
    "VisualPromptSpec",
    "get_style_preset",
    "parse_teaching_material",
    "extract_pedagogical_concepts",
    "design_visual_prompts",
    "render_illustration",
    "render_illustration_async",
    "create_illustrations_from_file",
    "create_illustrations_from_file_async",
    "regenerate_with_edit",
    "regenerate_with_edit_async",
]
