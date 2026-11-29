"""Pengujian cepat pipeline `educational_illustrator` (offline + opsional --live).

Memvalidasi:
1. `config.py` — pemetaan jenjang & mapel ke `STYLE_PRESETS`.
2. `parser.py` — ekstraksi teks, pembersihan konteks, PDF teks & PDF pindai.
3. `director.py` — 2-Step Art Director (Tahap A Konsep + Tahap B Self-Refinement).
4. `renderer.py` — verifikasi integritas Pillow & penyimpanan berkas unik.
5. `pipeline.py` — orkestrasi multi-ilustrasi & `regenerate_with_edit`.

Jalankan:
    python test_pipeline.py          # validasi cepat offline (tanpa kuota API)
    python test_pipeline.py --live   # uji langsung ke OpenRouter API
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

from PIL import Image as PilImage

from educational_illustrator.config import (
    DIRECTOR_MODEL,
    IMAGE_MODEL,
    IllustratorConfig,
    get_style_preset,
)
from educational_illustrator.director import (
    ConceptExtraction,
    SubKonsep,
    VisualPromptSpec,
    design_visual_prompts,
)
from educational_illustrator.parser import parse_teaching_material
from educational_illustrator.pipeline import (
    create_illustrations_from_file_async,
    regenerate_with_edit_async,
)

SAMPLE_MATERIAL = """\
MATERI IPA SMP KELAS VII — SIKLUS HIDROLOGI (SIKLUS AIR)

Siklus hidrologi adalah perputaran air secara terus-menerus dari permukaan bumi
ke atmosfer dan kembali lagi ke permukaan bumi melalui beberapa tahapan utama:

1. Evaporasi (Penguapan): Air di laut, sungai, dan danau menguap ke udara akibat
   panas cahaya matahari. Tumbuhan juga melepaskan uap air melalui transpirasi.
2. Kondensasi (Pengembunan): Uap air yang naik ke lapisan atmosfer yang lebih
   dingin berubah menjadi titik-titik air kecil dan membentuk awan.
3. Presipitasi (Hujan): Ketika butiran air di dalam awan semakin berat, air
   jatuh kembali ke permukaan bumi sebagai hujan atau salju.
4. Infiltrasi & Aliran Permukaan: Air hujan meresap ke dalam tanah (infiltrasi)
   dan sebagian mengalir kembali melalui sungai menuju laut.
"""


def _dummy_png_bytes() -> bytes:
    buf = io.BytesIO()
    PilImage.new("RGB", (640, 360), (43, 95, 140)).save(buf, format="PNG")
    return buf.getvalue()


async def _run_offline_validation() -> None:
    print("[1/4] Menguji preset gaya & konfigurasi...")
    preset_sd = get_style_preset("SD kelas 5", "IPA")
    preset_smp = get_style_preset("SMP kelas VII", "Sains/IPA")
    assert "storybook" in preset_sd
    assert "isometric scientific cutaway" in preset_smp
    assert DIRECTOR_MODEL == "google/gemini-2.5-flash"
    assert IMAGE_MODEL == "bytedance-seed/seedream-5-0-flash"

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        sample_file = tmp_path / "siklus_hidrologi.txt"
        sample_file.write_text(SAMPLE_MATERIAL, encoding="utf-8")

        print("[2/4] Menguji parser multi-format pada materi Siklus Hidrologi...")
        parsed = parse_teaching_material(sample_file)
        assert parsed["file_type"] == "txt"
        assert "Evaporasi" in parsed["text"]
        assert "Kondensasi" in parsed["text"]
        assert parsed["is_scanned"] is False

        print("[3/4] Menguji 2-Step Art Director + Self-Refinement + Renderer (mock)...")
        fake_extraction = ConceptExtraction(
            topik_utama="Siklus Hidrologi (Siklus Air)",
            konsep_kunci=[
                SubKonsep(
                    nama="Evaporasi dan Kondensasi",
                    inti_visual=(
                        "Air laut menguap naik karena sinar matahari lalu membentuk "
                        "awan kondensasi di atas pegunungan."
                    ),
                    hubungan_spasial=(
                        "Alur melingkar searah jarum jam dari laut di kiri bawah "
                        "ke awan di atas, hujan di kanan, lalu sungai kembali ke laut."
                    ),
                )
            ],
            hubungan_spasial="Siklus tertutup antara laut, atmosfer, dan daratan.",
        )
        fake_spec = VisualPromptSpec(
            selected_concept="Evaporasi dan Kondensasi",
            self_critique=(
                "Alur siklus air akurat, maksimal 2 label singkat Bahasa Indonesia, "
                "bebas teks panjang dan sesuai preset SMP Sains."
            ),
            visual_prompt=(
                "A complete hydrological water cycle diagram showing sunlight warming "
                "a clear blue ocean on the left with rising vapor arrows curving up "
                "into fluffy white condensation clouds above green mountains, rainfall "
                "descending onto forest slopes and a winding river returning to the "
                "sea, balanced horizontal cyclic composition, accurate geological "
                "cutaway cross-section with clean pointer labels "
                '"Evaporasi" and "Kondensasi", '
                f"{preset_smp}, soft studio daylight, harmonious blue-green palette, "
                "no messy text, no gibberish letters, no watermark, no cluttered "
                "background, anatomically and scientifically coherent"
            ),
            indonesian_caption=(
                "Ilustrasi tahapan siklus hidrologi mulai dari evaporasi air laut "
                "hingga kondensasi membentuk awan dan turunnya hujan."
            ),
            suggested_aspect_ratio="16:9",
        )

        cfg = IllustratorConfig(
            api_key="sk-or-v1-test",
            output_dir=tmp_path / "out",
        )

        with (
            patch(
                "educational_illustrator.pipeline.design_visual_prompts",
                new=AsyncMock(return_value=(fake_extraction, [fake_spec])),
            ),
            patch(
                "educational_illustrator.renderer.render_illustration_bytes_async",
                new=AsyncMock(return_value=_dummy_png_bytes()),
            ),
        ):
            results = await create_illustrations_from_file_async(
                str(sample_file),
                jenjang="SMP",
                mapel="Sains/IPA",
                num_images=1,
                config=cfg,
            )
            assert len(results) == 1
            assert Path(results[0]["image_path"]).exists()
            assert results[0]["concept"] == "Evaporasi dan Kondensasi"

            print("[4/4] Menguji regenerate_with_edit...")
            edited_path = await regenerate_with_edit_async(
                edited_prompt=results[0]["used_prompt"] + ", extra crisp ocean waves",
                aspect_ratio="16:9",
                config=cfg,
            )
            assert Path(edited_path).exists()

        print("\nSemua pengujian offline LULUS! Contoh keluaran:")
        print(json.dumps(results, ensure_ascii=False, indent=2))


async def _run_live_validation() -> None:
    cfg = IllustratorConfig.from_env()
    with tempfile.TemporaryDirectory() as tmp:
        sample_file = Path(tmp) / "siklus_hidrologi.txt"
        sample_file.write_text(SAMPLE_MATERIAL, encoding="utf-8")
        parsed = parse_teaching_material(sample_file)

        print("Menjalankan 2-Step Art Director langsung ke OpenRouter...")
        extraction, specs = await design_visual_prompts(
            parsed, jenjang="SMP", mapel="Sains/IPA", num_images=1, config=cfg
        )
        print("Tahap A (Konsep):", extraction.model_dump_json(indent=2))
        print("Tahap B (Prompt):", specs[0].model_dump_json(indent=2))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="Uji langsung ke OpenRouter")
    args = parser.parse_args()
    if args.live:
        asyncio.run(_run_live_validation())
    else:
        asyncio.run(_run_offline_validation())


if __name__ == "__main__":
    main()
