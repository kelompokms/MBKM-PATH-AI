"""2-Step Art Director & Visual Prompt Refiner berbasis Structured Outputs.

Menggunakan `google/gemini-2.5-flash` via OpenRouter dalam dua tahap terpisah:
- **Tahap A (Ekstraksi Konsep Pedagogis):** mengidentifikasi topik utama,
  1–3 sub-konsep paling penting untuk divisualisasikan, dan hubungan spasialnya.
- **Tahap B (Perancangan & Kritik / Self-Refinement Prompt Visual):** menyusun
  prompt bahasa Inggris terstruktur (75–110 kata) sesuai preset jenjang & mapel,
  mengaudit aturan anti-halusinasi teks (maks 2 label singkat Bahasa Indonesia),
  lalu mengembalikan prompt final + caption Bahasa Indonesia + aspect ratio.
"""

from __future__ import annotations

import json
import re
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field, field_validator

from educational_illustrator.config import (
    NEGATIVE_CONSTRAINTS,
    IllustratorConfig,
    get_style_preset,
)

AspectRatio = Literal["16:9", "1:1", "4:3"]

_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE | re.DOTALL)


class SubKonsep(BaseModel):
    nama: str = Field(min_length=3, max_length=120)
    inti_visual: str = Field(min_length=10, max_length=400)
    hubungan_spasial: str = Field(min_length=10, max_length=400)


class ConceptExtraction(BaseModel):
    """Keluaran Tahap A: pemahaman pedagogis mendalam atas materi guru."""

    topik_utama: str = Field(min_length=3, max_length=160)
    konsep_kunci: list[SubKonsep] = Field(min_length=1, max_length=3)
    hubungan_spasial: str = Field(min_length=10, max_length=500)


class VisualPromptSpec(BaseModel):
    """Keluaran Tahap B: prompt visual siap render + caption siswa + rasio aspek."""

    selected_concept: str = Field(min_length=3, max_length=200)
    self_critique: str = Field(
        default="",
        description="Catatan audit mandiri terhadap koherensi sains & aturan anti-teks",
    )
    visual_prompt: str = Field(min_length=30, max_length=1500)
    indonesian_caption: str = Field(min_length=10, max_length=600)
    suggested_aspect_ratio: AspectRatio = "16:9"

    @field_validator("visual_prompt")
    @classmethod
    def _ensure_negative_constraints(cls, value: str) -> str:
        clean = " ".join(value.split())
        if "no gibberish letters" not in clean.lower():
            clean = f"{clean.rstrip('. ')}, {NEGATIVE_CONSTRAINTS}"
        return clean


def _strip_fences(raw: str) -> str:
    return _FENCE_RE.sub("", raw.strip()).strip()


def _strict_json_schema(model_cls: type[BaseModel], name: str) -> dict[str, Any]:
    """Format `response_format` OpenRouter/OpenAI untuk Structured Outputs."""
    schema = model_cls.model_json_schema()
    return {
        "type": "json_schema",
        "json_schema": {
            "name": name,
            "strict": False,
            "schema": schema,
        },
    }


async def _call_director_json(
    *,
    config: IllustratorConfig,
    messages: list[dict[str, Any]],
    schema_cls: type[BaseModel],
    schema_name: str,
    temperature: float = 0.2,
    client: httpx.AsyncClient | None = None,
) -> Any:
    """Kirim permintaan Structured Output ke OpenRouter dan validasi dengan Pydantic."""
    headers = {
        "Authorization": f"Bearer {config.api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": config.referer,
        "X-Title": config.title,
    }
    payload: dict[str, Any] = {
        "model": config.director_model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": 2000,
        "response_format": _strict_json_schema(schema_cls, schema_name),
    }

    owns_client = client is None
    http = client or httpx.AsyncClient(
        timeout=httpx.Timeout(config.request_timeout, connect=15.0)
    )
    try:
        resp = await http.post(
            f"{config.base_url}/chat/completions", headers=headers, json=payload
        )
        # Fallback ke json_object bila provider tidak menerima json_schema.
        if resp.status_code in {400, 422}:
            payload["response_format"] = {"type": "json_object"}
            resp = await http.post(
                f"{config.base_url}/chat/completions", headers=headers, json=payload
            )
        resp.raise_for_status()
        data = resp.json()
    finally:
        if owns_client:
            await http.aclose()

    content = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
    parsed = json.loads(_strip_fences(content))
    return schema_cls.model_validate(parsed)


def _build_stage_a_messages(
    material: dict[str, Any], *, jenjang: str, mapel: str, num_concepts: int
) -> list[dict[str, Any]]:
    system_prompt = (
        "Anda adalah Kurator Pedagogis & Art Director Pendidikan untuk sekolah "
        "di Indonesia. Tugas Anda menganalisis materi ajar guru (teks maupun "
        "gambar halaman pindai) untuk mengekstrak pemahaman konsep yang paling "
        "butuh ilustrasi visual agar siswa mudah memahaminya.\n\n"
        f"Pilih tepat {max(1, min(3, num_concepts))} sub-konsep terpenting ke dalam "
        "`konsep_kunci`. Setiap sub-konsep wajib menjelaskan `inti_visual` (objek "
        "nyata & fenomena yang harus terlihat) dan `hubungan_spasial` (alur siklus, "
        "perbandingan ukuran, sebab-akibat, penampang anatomi, atau urutan kronologis).\n"
        "Kembalikan HANYA JSON sesuai skema: "
        '{"topik_utama": "...", "konsep_kunci": [{"nama": "...", "inti_visual": "...", '
        '"hubungan_spasial": "..."}], "hubungan_spasial": "..."}.'
    )

    user_parts: list[dict[str, Any]] = [
        {
            "type": "text",
            "text": (
                f"Jenjang: {jenjang}\n"
                f"Mata Pelajaran: {mapel}\n"
                f"Sumber Berkas: {material.get('source_file', '-')}\n\n"
                "ISI MATERI AJAR:\n"
                f"{material.get('text') or '(Materi berbentuk gambar pindai di bawah)'}"
            ),
        }
    ]
    for img_uri in material.get("images_base64") or []:
        user_parts.append({"type": "image_url", "image_url": {"url": img_uri}})

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_parts},
    ]


def _build_stage_b_messages(
    *,
    topik_utama: str,
    sub_konsep: SubKonsep,
    hubungan_spasial_umum: str,
    jenjang: str,
    mapel: str,
    style_preset: str,
) -> list[dict[str, Any]]:
    system_prompt = (
        "You are a Senior Educational Illustrator Art Director & Visual Prompt "
        "Refiner for ByteDance Seedream 5.0 Flash.\n\n"
        "You MUST perform a 2-part internal self-refinement before finalizing:\n"
        "1. Draft an English visual prompt following this EXACT 5-part anatomy "
        "(target 75-110 English words):\n"
        "   [Subject & Core Action] + [Spatial Layout & Composition] + "
        "[Key Visual Elements & Accurate Details] + [Style Preset] + "
        "[Lighting, Color Harmony & Negative Constraints]\n"
        "2. Self-critique the draft in `self_critique` to verify:\n"
        "   - Scientific/historical accuracy and spatial coherence (arrows, flow "
        "direction, relative scale, anatomy).\n"
        "   - Strict Anti-Text-Hallucination Rule: NEVER put paragraphs, sentences, "
        "or long captions inside the image. Only if essential to a diagram, allow "
        'at most TWO short Indonesian pointer labels (max 2 words each) in double '
        'quotes, e.g. `with clean pointer labels "Evaporasi" and "Kondensasi"`; '
        "otherwise keep the image completely text-free.\n"
        "   - Must end with the exact negative constraints: "
        f'"{NEGATIVE_CONSTRAINTS}".\n'
        "3. Choose `suggested_aspect_ratio`:\n"
        '   - "16:9" for horizontal processes, cycles, timelines, or landscapes\n'
        '   - "1:1" for single iconic objects, specimens, or portraits\n'
        '   - "4:3" for cross-sections, anatomical diagrams, or structured comparisons\n'
        "4. Write `indonesian_caption` in clear, engaging Bahasa Indonesia suitable "
        f"for {jenjang} students explaining what the illustration shows.\n\n"
        "Return ONLY valid JSON matching: "
        '{"selected_concept": "...", "self_critique": "...", "visual_prompt": "...", '
        '"indonesian_caption": "...", "suggested_aspect_ratio": "16:9|1:1|4:3"}.'
    )

    user_prompt = (
        f"Topik Utama: {topik_utama}\n"
        f"Jenjang: {jenjang} | Mapel: {mapel}\n"
        f"Sub-Konsep Terpilih: {sub_konsep.nama}\n"
        f"Inti Visual: {sub_konsep.inti_visual}\n"
        f"Hubungan Spasial Sub-Konsep: {sub_konsep.hubungan_spasial}\n"
        f"Konteks Spasial Keseluruhan: {hubungan_spasial_umum}\n"
        f"Style Preset (WAJIB dimasukkan): {style_preset}\n"
    )

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


async def extract_pedagogical_concepts(
    material: dict[str, Any],
    *,
    jenjang: str,
    mapel: str,
    num_concepts: int = 1,
    config: IllustratorConfig,
    client: httpx.AsyncClient | None = None,
) -> ConceptExtraction:
    """Tahap A: ekstrak topik utama, sub-konsep visual, dan hubungan spasial."""
    messages = _build_stage_a_messages(
        material, jenjang=jenjang, mapel=mapel, num_concepts=num_concepts
    )
    return await _call_director_json(
        config=config,
        messages=messages,
        schema_cls=ConceptExtraction,
        schema_name="concept_extraction",
        temperature=0.2,
        client=client,
    )


async def design_visual_prompt_for_concept(
    *,
    topik_utama: str,
    sub_konsep: SubKonsep,
    hubungan_spasial_umum: str,
    jenjang: str,
    mapel: str,
    config: IllustratorConfig,
    client: httpx.AsyncClient | None = None,
) -> VisualPromptSpec:
    """Tahap B: susun & audit (Self-Refinement) 1 prompt visual terstruktur."""
    style_preset = get_style_preset(jenjang, mapel)
    messages = _build_stage_b_messages(
        topik_utama=topik_utama,
        sub_konsep=sub_konsep,
        hubungan_spasial_umum=hubungan_spasial_umum,
        jenjang=jenjang,
        mapel=mapel,
        style_preset=style_preset,
    )
    return await _call_director_json(
        config=config,
        messages=messages,
        schema_cls=VisualPromptSpec,
        schema_name="visual_prompt_spec",
        temperature=0.3,
        client=client,
    )


async def design_visual_prompts(
    material: dict[str, Any],
    *,
    jenjang: str,
    mapel: str,
    num_images: int = 1,
    config: IllustratorConfig,
    client: httpx.AsyncClient | None = None,
) -> tuple[ConceptExtraction, list[VisualPromptSpec]]:
    """Jalankan Tahap A → Tahap B (paralel) untuk menghasilkan 1..3 prompt visual."""
    import asyncio

    target_count = max(1, min(3, num_images))
    extraction = await extract_pedagogical_concepts(
        material,
        jenjang=jenjang,
        mapel=mapel,
        num_concepts=target_count,
        config=config,
        client=client,
    )
    selected = extraction.konsep_kunci[:target_count]
    specs = await asyncio.gather(
        *(
            design_visual_prompt_for_concept(
                topik_utama=extraction.topik_utama,
                sub_konsep=konsep,
                hubungan_spasial_umum=extraction.hubungan_spasial,
                jenjang=jenjang,
                mapel=mapel,
                config=config,
                client=client,
            )
            for konsep in selected
        )
    )
    return extraction, list(specs)
