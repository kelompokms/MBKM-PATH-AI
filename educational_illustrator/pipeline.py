"""Orkestrator utama end-to-end `educational_illustrator`.

Menghubungkan:
`parser.py` (multi-format + scan PDF) → `director.py` (2-Step Art Director +
Self-Refinement) → `renderer.py` (Seedream 5.0 Flash 2K + verifikasi Pillow).
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx

from educational_illustrator.config import IllustratorConfig
from educational_illustrator.director import design_visual_prompts
from educational_illustrator.parser import parse_teaching_material
from educational_illustrator.renderer import render_illustration_async

_MAX_RENDER_CONCURRENCY = 2


async def create_illustrations_from_file_async(
    file_path: str,
    jenjang: str,
    mapel: str,
    num_images: int = 1,
    *,
    output_dir: str | Path | None = None,
    config: IllustratorConfig | None = None,
) -> list[dict[str, Any]]:
    """Pipeline asinkron lengkap: ekstrak file → 2-Step Art Director → render 2K.

    Setiap item keluaran memuat:
    - `image_path`: path lokal berkas gambar PNG 2K
    - `concept`: konsep materi yang divisualisasikan
    - `caption`: penjelasan edukatif dalam Bahasa Indonesia
    - `used_prompt`: prompt visual lengkap untuk kebutuhan edit & regenerate
    - `aspect_ratio`: rasio aspek yang dipilih Art Director
    - `self_critique`: ringkasan kendali kualitas mandiri sebelum render
    """
    cfg = config or IllustratorConfig.from_env(output_dir=output_dir)
    material = await asyncio.to_thread(parse_teaching_material, file_path)

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(cfg.request_timeout, connect=15.0)
    ) as client:
        _, specs = await design_visual_prompts(
            material,
            jenjang=jenjang,
            mapel=mapel,
            num_images=num_images,
            config=cfg,
            client=client,
        )

        semaphore = asyncio.Semaphore(_MAX_RENDER_CONCURRENCY)

        async def render_one(spec) -> dict[str, Any]:
            async with semaphore:
                saved = await render_illustration_async(
                    visual_prompt=spec.visual_prompt,
                    aspect_ratio=spec.suggested_aspect_ratio,
                    topic_slug=spec.selected_concept,
                    config=cfg,
                    client=client,
                )
            return {
                "image_path": str(saved),
                "concept": spec.selected_concept,
                "caption": spec.indonesian_caption,
                "used_prompt": spec.visual_prompt,
                "aspect_ratio": spec.suggested_aspect_ratio,
                "self_critique": spec.self_critique,
            }

        results = await asyncio.gather(*(render_one(spec) for spec in specs))
    return list(results)


def create_illustrations_from_file(
    file_path: str,
    jenjang: str,
    mapel: str,
    num_images: int = 1,
    *,
    output_dir: str | Path | None = None,
    config: IllustratorConfig | None = None,
) -> list[dict[str, Any]]:
    """Wrapper sinkron untuk `create_illustrations_from_file_async`."""
    return asyncio.run(
        create_illustrations_from_file_async(
            file_path=file_path,
            jenjang=jenjang,
            mapel=mapel,
            num_images=num_images,
            output_dir=output_dir,
            config=config,
        )
    )


async def regenerate_with_edit_async(
    edited_prompt: str,
    aspect_ratio: str = "16:9",
    *,
    topic_slug: str = "revisi-ilustrasi",
    output_dir: str | Path | None = None,
    config: IllustratorConfig | None = None,
) -> str:
    """Render ulang gambar langsung dari prompt hasil suntingan guru tanpa parsing ulang."""
    prompt = edited_prompt.strip()
    if len(prompt) < 10:
        raise ValueError("Prompt revisi terlalu pendek (minimal 10 karakter).")

    cfg = config or IllustratorConfig.from_env(output_dir=output_dir)
    saved = await render_illustration_async(
        visual_prompt=prompt,
        aspect_ratio=aspect_ratio,
        topic_slug=topic_slug,
        config=cfg,
    )
    return str(saved)


def regenerate_with_edit(
    edited_prompt: str,
    aspect_ratio: str = "16:9",
    *,
    topic_slug: str = "revisi-ilustrasi",
    output_dir: str | Path | None = None,
    config: IllustratorConfig | None = None,
) -> str:
    """Wrapper sinkron untuk `regenerate_with_edit_async`."""
    return asyncio.run(
        regenerate_with_edit_async(
            edited_prompt=edited_prompt,
            aspect_ratio=aspect_ratio,
            topic_slug=topic_slug,
            output_dir=output_dir,
            config=config,
        )
    )
