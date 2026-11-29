"""Mesin Deep Research bergaya Perplexity untuk penyusunan materi ajar.

Alur tiga tahap yang berjalan paralel dan tahan gagal:
1. **Rencana Riset** — model memecah topik pengguna (dan rangkuman berkas rujukan
   bila ada) menjadi 3–5 kueri pencarian terfokus (konsep dasar, mekanisme/rumus,
   contoh nyata/studi kasus, dan fakta/data terkini).
2. **Pencarian Multi-Sumber** — menjalankan secara paralel:
   - Plugin Web Search OpenRouter (`plugins: [{"id": "web"}]` — Exa / pencarian
     web penuh) bila aktif dan sedang di jalur berbayar, untuk mendapatkan
     sintesis berbasis web + anotasi `url_citation` nyata.
   - Pencarian multi-kueri DuckDuckGo HTML (membaca isi halaman web asli) +
     ekstrak penuh Wikipedia (ID & EN).
3. **Verifikasi Tautan** — seluruh URL diverifikasi dapat diakses (HTTP 2xx)
   dan dideduplikasi sebelum diserahkan ke penyusun materi dan dicantumkan di
   PDF/PPTX/JSON.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.llm import is_prefer_free_active, llm
from app.core.tasks import Task
from app.ingest.web import (
    WebSource,
    extract_openrouter_citations,
    search_web_multi,
    verify_and_filter_sources,
)
from app.observability.logger import get_logger

logger = get_logger(__name__)


class _ResearchPlan(BaseModel):
    queries: list[str] = Field(min_length=1, max_length=5)


@dataclass
class DeepResearchResult:
    """Hasil Deep Research: sintesis temuan + daftar sumber nyata terverifikasi."""

    sintesis: str = ""
    sumber: list[WebSource] = field(default_factory=list)
    kueri: list[str] = field(default_factory=list)


def _fallback_queries(
    *,
    judul: str | None,
    pertanyaan: str | None,
    deskripsi: str,
    jenjang: str | None,
) -> list[str]:
    utama = (judul or pertanyaan or deskripsi or "").strip()
    if not utama:
        return []
    queries = [utama]
    if deskripsi and deskripsi.strip() and deskripsi.strip() != utama:
        queries.append(f"{utama} {deskripsi.strip()[:80]}")
    if jenjang and jenjang.strip():
        queries.append(f"{utama} materi {jenjang.strip()}")
    else:
        queries.append(f"{utama} contoh penerapan konsep")
    return queries[:3]


async def _plan_queries(
    *,
    judul: str | None,
    pertanyaan: str | None,
    deskripsi: str,
    jenjang: str | None,
    reference_preview: str | None,
    owner: str,
) -> list[str]:
    """Minta model menyusun 3–5 kueri pencarian terfokus untuk Deep Research."""
    fallback = _fallback_queries(
        judul=judul, pertanyaan=pertanyaan, deskripsi=deskripsi, jenjang=jenjang
    )
    if not fallback:
        return []

    konteks = []
    if judul:
        konteks.append(f"Judul: {judul}")
    if pertanyaan:
        konteks.append(f"Pertanyaan: {pertanyaan}")
    if deskripsi:
        konteks.append(f"Deskripsi: {deskripsi}")
    if jenjang:
        konteks.append(f"Jenjang: {jenjang}")
    if reference_preview:
        konteks.append(
            "Cuplikan berkas rujukan guru (carilah informasi pelengkap yang "
            "memperdalam dan melengkapi berkas ini):\n" + reference_preview[:1500]
        )

    messages = [
        {
            "role": "system",
            "content": (
                "Anda adalah perencana riset artikel jurnal ilmiah (seperti "
                "Perplexity Deep Research). Buat 3 sampai 5 kueri pencarian "
                "akademik/jurnal yang singkat dan tajam (campuran istilah ilmiah "
                "Bahasa Indonesia dan Inggris) untuk mencari artikel jurnal "
                "peer-reviewed, DOI, mekanisme/rumus, studi kasus, dan data riset "
                "terbaru. JANGAN mencari Wikipedia. Kembalikan HANYA JSON "
                '{"queries": ["..."]}.'
            ),
        },
        {"role": "user", "content": "\n".join(konteks)},
    ]

    try:
        plan, _ = await llm.structured(
            task=Task.DEEP_RESEARCH,
            messages=messages,
            owner=owner,
            schema=_ResearchPlan,
        )
        bersih = [q.strip() for q in plan.queries if q and len(q.strip()) >= 3]
        return bersih[:5] or fallback
    except Exception as exc:
        logger.debug("Perencanaan kueri riset memakai cadangan", error=str(exc)[:120])
        return fallback


async def _openrouter_web_synthesis(
    *,
    judul: str | None,
    pertanyaan: str | None,
    deskripsi: str,
    jenjang: str | None,
    queries: list[str],
    owner: str,
) -> tuple[str, list[WebSource]]:
    """Panggil OpenRouter web plugin (`plugins: [{"id": "web"}]`) ala Perplexity.

    Mengembalikan `(sintesis_riset, sumber_terverifikasi)`. Bila fitur dimatikan,
    sedang memakai toggle model gratis, atau penyedia gagal, mengembalikan kosong
    tanpa mengganggu alur utama.
    """
    if not settings.openrouter_web_search or is_prefer_free_active():
        return "", []

    topik = judul or pertanyaan or deskripsi
    if not topik:
        return "", []

    messages = [
        {
            "role": "system",
            "content": (
                "Anda adalah peneliti akademik mendalam bergaya Perplexity. "
                "Prioritaskan artikel jurnal ilmiah (peer-reviewed, DOI, Google "
                "Scholar, repositori universitas .ac.id/.edu, PubMed, ScienceDirect, "
                "SINTA/Garuda). JANGAN mengutip atau mengambil dari Wikipedia. "
                "Susun catatan riset terstruktur dalam Bahasa Indonesia berisi: "
                "(1) definisi & landasan teori dari jurnal, (2) mekanisme/tahapan/"
                "rumus penting, (3) contoh konkret & studi kasus nyata, dan "
                "(4) temuan/data empiris terbaru."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Topik: {topik}\n"
                f"Deskripsi: {deskripsi or '-'}\n"
                f"Jenjang: {jenjang or '-'}\n"
                f"Fokus pencarian: {', '.join(queries)}"
            ),
        },
    ]

    try:
        completion = await llm.complete(
            task=Task.DEEP_RESEARCH,
            messages=messages,
            owner=owner,
            extra_body={
                "plugins": [
                    {"id": "web", "max_results": settings.web_search_max_results + 2}
                ]
            },
        )
        raw_citations = extract_openrouter_citations(completion.response.raw)
        verified = await verify_and_filter_sources(raw_citations)
        return completion.content.strip(), verified
    except Exception as exc:
        logger.warning(
            "OpenRouter web search dilewati, memakai pencarian web lokal",
            error=str(exc)[:140],
        )
        return "", []


async def run_deep_research(
    *,
    judul: str | None,
    pertanyaan: str | None,
    deskripsi: str,
    jenjang: str | None,
    reference_text: str | None,
    owner: str,
) -> DeepResearchResult:
    """Jalankan Deep Research multi-kueri & multi-mesin dengan verifikasi URL."""
    if not settings.web_search_enabled:
        return DeepResearchResult()

    queries = await _plan_queries(
        judul=judul,
        pertanyaan=pertanyaan,
        deskripsi=deskripsi,
        jenjang=jenjang,
        reference_preview=reference_text,
        owner=owner,
    )
    if not queries:
        return DeepResearchResult()

    max_sources = max(4, settings.web_search_max_results * 2)

    # Jalankan OpenRouter Web Plugin dan Multi-Engine Search (DDG + Wikipedia) paralel.
    or_task = _openrouter_web_synthesis(
        judul=judul,
        pertanyaan=pertanyaan,
        deskripsi=deskripsi,
        jenjang=jenjang,
        queries=queries,
        owner=owner,
    )
    web_task = search_web_multi(queries, max_total=max_sources)
    (sintesis, or_sources), local_sources = await asyncio.gather(or_task, web_task)

    merged: list[WebSource] = []
    seen: set[str] = set()
    for src in (*or_sources, *local_sources):
        if src.url not in seen:
            seen.add(src.url)
            merged.append(src)

    return DeepResearchResult(
        sintesis=sintesis,
        sumber=merged[:max_sources],
        kueri=queries,
    )
