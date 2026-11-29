"""Alur fitur 1 dan 2 — menjelaskan dan membuat materi.

Keduanya satu pipeline. Perbedaannya hanya apakah pengajar menentukan judul
atau membiarkan model menentukannya dari pertanyaan.

Urutannya: baca berkas rujukan (opsional) → minta model menyusun materi
terstruktur → tegakkan flag elemen di sisi server → buat diagram dan
ilustrasi → susun PDF. Setiap kegagalan di tahap gambar tidak menggagalkan
dokumen, karena gambar adalah pelengkap, bukan isi.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from app.core.config import settings
from app.core.errors import InvalidRequest
from app.core.llm import Completion, llm
from app.core.naming import slugify
from app.core.tasks import Task
from app.core.tokens import truncate_to_tokens
from app.domain.documents import IllustrationImage, MaterialDocument, SumberRujukan
from app.domain.schemas import IllustrationSpec, MaterialOutput
from app.flows.research import DeepResearchResult, run_deep_research
from app.ingest.documents import extract_document
from app.ingest.vision import buat_pembaca
from app.ingest.web import WebSource, search_web_image
from app.jobs import Job, JobState, job_store
from app.observability.ledger import ledger
from app.observability.logger import get_logger
from app.prompts.materi import build_materi_messages
from app.render.pdf import build_material_pdf, pdf_page_count
from app.render.pptx import PPTX_MEDIA_TYPE, build_material_pptx

logger = get_logger(__name__)

_MAX_ILLUSTRATION_CONCURRENCY = 2


@dataclass
class MaterialRequest:
    pertanyaan: str | None = None
    judul: str | None = None
    deskripsi_materi: str = ""
    jenjang: str | None = None
    tabel: bool = False
    diagram: bool = False
    ilustrasi: bool = False
    kombinasi: bool = False
    materi_path: Path | None = None
    # Teks materi yang dikirim langsung, tanpa berkas. Dipakai jalur pelajar:
    # backend sudah memegang materi guru, jadi tidak perlu mengunggah berkas
    # yang sama pada setiap pertanyaan.
    materi_text: str | None = None
    # "teacher" atau "student". Menentukan prompt yang dipakai.
    audience: str = "teacher"
    # Format berkas keluaran: "pdf" (bawaan) atau "pptx" (khusus /generate).
    format_keluaran: Literal["pdf", "pptx"] = "pdf"
    # Cari sumber & gambar edukatif nyata dari internet sebagai pengayaan.
    cari_internet: bool = True
    # Tema visual PDF/PPTX: auto (bervariasi per topik) atau nama tema tertentu.
    tema: str = "auto"


_NEGASI_PREFIX = (
    r"(?:tanpa|jangan(?:\s+(?:pakai|sertakan|buat|ada))?|"
    r"tidak\s+(?:perlu|usah|pakai))\s+(?:\w+\s+){0,2}"
)

_PROMPT_ELEMENT_PATTERNS: dict[str, tuple[re.Pattern[str], re.Pattern[str]]] = {
    "tabel": (
        re.compile(
            r"\b(tabel|table|matriks\s+perbandingan|daftar\s+perbandingan)\b",
            re.IGNORECASE,
        ),
        re.compile(
            _NEGASI_PREFIX + r"(tabel|table)\b",
            re.IGNORECASE,
        ),
    ),
    "diagram": (
        re.compile(
            r"\b(diagram|flowchart|flow\s*chart|bagan|peta\s+pikiran|"
            r"peta\s+konsep|mind\s*map|skema\s+alur)\b",
            re.IGNORECASE,
        ),
        re.compile(
            _NEGASI_PREFIX
            + r"(diagram|flowchart|flow\s*chart|bagan|peta\s+pikiran|mind\s*map)\b",
            re.IGNORECASE,
        ),
    ),
    "ilustrasi": (
        re.compile(
            r"\b(ilustrasi|gambar|visualisasi|foto|sketsa|infografis)\b",
            re.IGNORECASE,
        ),
        re.compile(
            _NEGASI_PREFIX + r"(ilustrasi|gambar|visualisasi|foto|sketsa)\b",
            re.IGNORECASE,
        ),
    ),
}


def _requested_in_prompt(text: str, element: str) -> bool:
    """True bila teks prompt menyebut elemen secara positif (tidak dinegasikan)."""
    if not text:
        return False
    pos_re, neg_re = _PROMPT_ELEMENT_PATTERNS[element]
    if not pos_re.search(text):
        return False
    return neg_re.search(text) is None


def resolve_flags(request: MaterialRequest) -> dict[str, bool]:
    """Tentukan elemen aktif dari flag form DAN permintaan eksplisit di teks prompt.

    Urutan:
    1. `kombinasi=true` menyalakan ketiga elemen sekaligus.
    2. Jika flag form `false`, sistem tetap memeriksa `judul`, `pertanyaan`, dan
       `deskripsi_materi` — bila pengguna menulis mis. "sertakan tabel,
       flowchart, dan gambar", elemen tersebut otomatis dinyalakan (kecuali
       dinegasikan seperti "tanpa gambar").
    """
    if request.kombinasi:
        return {"tabel": True, "diagram": True, "ilustrasi": True}

    prompt_text = " ".join(
        part.strip()
        for part in (request.judul, request.pertanyaan, request.deskripsi_materi)
        if part and part.strip()
    )
    return {
        "tabel": request.tabel or _requested_in_prompt(prompt_text, "tabel"),
        "diagram": request.diagram or _requested_in_prompt(prompt_text, "diagram"),
        "ilustrasi": (
            request.ilustrasi or _requested_in_prompt(prompt_text, "ilustrasi")
        ),
    }


def _enforce_flags(output: MaterialOutput, flags: dict[str, bool]) -> MaterialOutput:
    """Buang elemen yang tidak diminta, walaupun model menambahkannya.

    Model sering tetap menyisipkan tabel atau diagram karena bentuk JSON-nya
    menyediakan tempat. Keputusan akhir tetap di server.
    """
    if not flags.get("tabel"):
        for section in output.isi:
            section.tabel = None
            section.daftar_tabel = []
    if not flags.get("diagram"):
        output.diagram = None
        output.diagrams = []
    if not flags.get("ilustrasi"):
        output.ilustrasi = []
    return output


async def _reference_text(
    path: Path | None, text: str | None = None, *, owner: str
) -> str | None:
    """Baca seluruh isi berkas rujukan terlebih dahulu; hanya dibatasi anggaran token.

    Dua jalur ini menghasilkan hal yang sama. Berkas dipakai saat pengajar
    mengunggah materi; teks langsung dipakai saat backend mengirim ulang
    materi yang sudah dibaca sebelumnya.
    """
    remaining = await ledger.remaining(owner)
    token_cap = max(settings.max_reference_tokens, remaining // 2)

    if path is not None:
        document = await extract_document(path, vision_reader=buat_pembaca(owner))
        isi = document.text.strip()
        if not isi:
            raise InvalidRequest(
                "Berkas materi rujukan tidak menghasilkan teks. Bila berkas "
                "berupa hasil pindai, pastikan gambar terbaca jelas."
            )
        return truncate_to_tokens(isi, token_cap)

    if text and text.strip():
        return truncate_to_tokens(text.strip(), token_cap)

    return None


async def _run_material_research(
    request: MaterialRequest, *, reference: str | None, owner: str
) -> DeepResearchResult:
    """Jalankan Deep Research ala Perplexity untuk memperkaya materi pengajar."""
    if not request.cari_internet or request.audience == "student":
        return DeepResearchResult()
    return await run_deep_research(
        judul=request.judul,
        pertanyaan=request.pertanyaan,
        deskripsi=request.deskripsi_materi,
        jenjang=request.jenjang,
        reference_text=reference,
        owner=owner,
    )


def _build_contextual_image_prompt(
    spec: IllustrationSpec,
    *,
    judul_materi: str,
    jenjang: str | None,
) -> str:
    """Ikat prompt gambar dengan konteks materi + preset gaya jenjang & anti-teks."""
    from educational_illustrator.config import NEGATIVE_CONSTRAINTS, get_style_preset

    style = get_style_preset(jenjang, judul_materi)
    parts = [f'Educational illustration specifically for the lesson: "{judul_materi}".']
    if jenjang:
        parts.append(f"Target student level: {jenjang}.")
    if spec.judul:
        parts.append(f"Focus subject: {spec.judul}.")
    if spec.keterangan:
        parts.append(f"Concept to depict clearly: {spec.keterangan}.")
    parts.append(f"Visual scene description: {spec.prompt_gambar}")
    parts.append(f"Style preset: {style}.")
    parts.append(f"Constraints: {NEGATIVE_CONSTRAINTS}.")
    return "\n".join(parts)


async def _render_illustrations(
    output: MaterialOutput,
    owner: str,
    *,
    judul_materi: str,
    jenjang: str | None,
    cari_internet: bool = True,
) -> list[IllustrationImage]:
    """Buat ilustrasi yang sesuai konteks materi: Openverse + fallback Seedream 2K.

    Urutan:
    1. Bila `cari_internet=True`, cari gambar bebas hak cipta di **Openverse**
       memakai kata kunci bahasa Inggris dari `prompt_gambar` (dengan filter
       relevansi ketat & non-Wikipedia).
    2. Bila tidak ada gambar Openverse yang benar-benar relevan atau gagal
       diunduh, otomatis fallback ke **`bytedance-seed/seedream-5-0-flash` (2K)**
       dengan prompt berkonteks penuh + preset gaya jenjang.
    """
    if not output.ilustrasi:
        return []

    semaphore = asyncio.Semaphore(_MAX_ILLUSTRATION_CONCURRENCY)

    async def one(spec: IllustrationSpec) -> IllustrationImage | None:
        async with semaphore:
            if cari_internet:
                web_img = await search_web_image(
                    spec.prompt_gambar,
                    judul=spec.judul,
                    keterangan=spec.keterangan,
                )
                if web_img is not None:
                    return IllustrationImage(
                        judul=web_img.judul,
                        keterangan=web_img.keterangan,
                        image=web_img.image,
                        sumber_url=web_img.url,
                    )

            if settings.model_image:
                contextual_prompt = _build_contextual_image_prompt(
                    spec, judul_materi=judul_materi, jenjang=jenjang
                )
                gambar = await llm.generate_image(
                    prompt=contextual_prompt, owner=owner
                )
                if gambar:
                    return IllustrationImage(
                        judul=spec.judul, keterangan=spec.keterangan, image=gambar
                    )
        return None

    results = await asyncio.gather(
        *(one(spec) for spec in output.ilustrasi), return_exceptions=True
    )

    images: list[IllustrationImage] = []
    for result in results:
        if isinstance(result, IllustrationImage):
            images.append(result)
    return images


# --------------------------------------------------------------------------- #
# Langkah penyusunan materi
# --------------------------------------------------------------------------- #


async def _request_material(
    request: MaterialRequest,
    flags: dict[str, bool],
    reference: str | None,
    research: DeepResearchResult,
    owner: str,
) -> tuple[MaterialOutput, Completion]:
    """Minta model menyusun materi, lalu buang elemen yang tidak diminta."""
    messages = build_materi_messages(
        pertanyaan=request.pertanyaan,
        judul=request.judul,
        deskripsi_materi=request.deskripsi_materi,
        materi_rujukan=reference,
        sumber_internet=research.sumber,
        riset_sintesis=research.sintesis,
        jenjang=request.jenjang,
        flags=flags,
        audience=request.audience,
    )
    output, completion = await llm.structured(
        task=Task.MATERIAL_CONTENT,
        messages=messages,
        owner=owner,
        schema=MaterialOutput,
    )
    return _enforce_flags(output, flags), completion


def _collect_sources(
    web_sources: list[WebSource], images: list[IllustrationImage]
) -> list[SumberRujukan]:
    """Gabungkan tautan sumber teks & gambar yang terverifikasi tanpa duplikat."""
    seen: set[str] = set()
    hasil: list[SumberRujukan] = []
    for src in web_sources:
        if src.url not in seen:
            seen.add(src.url)
            hasil.append(SumberRujukan(judul=src.judul, url=src.url))
    for img in images:
        if img.sumber_url and img.sumber_url not in seen:
            seen.add(img.sumber_url)
            hasil.append(
                SumberRujukan(
                    judul=f"Gambar: {img.judul or 'Wikimedia Commons'}",
                    url=img.sumber_url,
                )
            )
    return hasil


def _build_document(
    request: MaterialRequest,
    output: MaterialOutput,
    images: list[IllustrationImage],
    sumber: list[SumberRujukan],
) -> MaterialDocument:
    """Rakit dokumen siap cetak. Judul dari pengajar menang atas judul model."""
    return MaterialDocument(
        judul=request.judul or output.judul,
        deskripsi_singkat=output.deskripsi_singkat,
        pertanyaan=request.pertanyaan,
        isi=output.isi,
        kesimpulan=output.kesimpulan,
        diagram=output.diagram,
        diagrams=output.diagrams,
        ilustrasi=images,
        sumber=sumber,
        tema=request.tema,
    )


async def _write_pdf_artifact(
    job: Job, document: MaterialDocument
) -> tuple[Path, bytes]:
    """Susun PDF di luar event loop, lalu simpan di direktori job."""
    pdf_bytes = await asyncio.to_thread(build_material_pdf, document)
    artifact = job.tmp_dir / f"{slugify(document.judul, fallback='materi')}.pdf"
    artifact.write_bytes(pdf_bytes)
    return artifact, pdf_bytes


async def _write_pptx_artifact(
    job: Job, document: MaterialDocument, *, jenjang: str | None
) -> tuple[Path, int]:
    """Susun presentasi PPTX di luar event loop, lalu simpan di direktori job."""
    pptx_bytes, slide_count = await asyncio.to_thread(
        build_material_pptx, document, jenjang=jenjang
    )
    artifact = job.tmp_dir / f"{slugify(document.judul, fallback='materi')}.pptx"
    artifact.write_bytes(pptx_bytes)
    return artifact, slide_count


def _build_result(
    document: MaterialDocument,
    images: list[IllustrationImage],
    flags: dict[str, bool],
    completion: Completion,
    *,
    halaman_pdf: int | None = None,
    jumlah_slide: int | None = None,
    kueri_riset: list[str] | None = None,
) -> dict[str, object]:
    """Ringkasan hasil untuk berkas status job.

    `diagram_diminta` dan `ilustrasi_diminta` dicatat terpisah dari jumlah
    yang benar-benar jadi: ilustrasi yang gagal dibuat tetap terlihat
    sebagai "diminta", supaya kegagalan tidak tersembunyi.
    """
    payload: dict[str, object] = {
        "judul": document.judul,
        "deskripsi_singkat": document.deskripsi_singkat,
        "jumlah_bagian": len(document.isi),
        "elemen": {
            "tabel": sum(len(s.semua_tabel()) for s in document.isi),
            "diagram": len(document.semua_diagram()),
            "ilustrasi": len(images),
            "diagram_diminta": flags["diagram"],
            "ilustrasi_diminta": flags["ilustrasi"],
        },
        "sumber": [
            {"judul": item.judul, "url": item.url} for item in document.sumber
        ],
        "kueri_riset": kueri_riset or [],
        "tema": document.tema,
        "model": completion.response.model,
        "degraded": completion.degraded,
    }
    if halaman_pdf is not None:
        payload["halaman_pdf"] = halaman_pdf
    if jumlah_slide is not None:
        payload["jumlah_slide"] = jumlah_slide
    return payload


async def _finish(
    job: Job,
    *,
    result: dict[str, object],
    artifact: Path,
    media_type: str,
    degraded: bool,
) -> None:
    await job_store.update(
        job.id,
        state=JobState.DONE,
        progress=100,
        message="Selesai.",
        artifact_path=artifact,
        artifact_name=artifact.name,
        artifact_media_type=media_type,
        result=result,
        merge_meta={
            "degraded_tasks": [Task.MATERIAL_CONTENT.value] if degraded else []
        },
    )


# --------------------------------------------------------------------------- #
# Fungsi utama
# --------------------------------------------------------------------------- #


async def run_material_job(
    job: Job, *, request: MaterialRequest, owner: str
) -> None:
    """Susun materi untuk fitur 1 dan 2, lalu tulis PDF-nya.

    Urutan: baca berkas rujukan → minta model → tegakkan flag elemen →
    buat ilustrasi → susun PDF dan tandai job selesai.
    """
    flags = resolve_flags(request)

    await job_store.update(
        job.id, progress=8, message="Membaca seluruh isi berkas materi rujukan."
    )
    reference = await _reference_text(
        request.materi_path, request.materi_text, owner=owner
    )

    await job_store.update(
        job.id,
        progress=18,
        message="Melakukan Deep Research dari berbagai sumber internet.",
    )
    research = await _run_material_research(
        request, reference=reference, owner=owner
    )

    await job_store.update(
        job.id, progress=32, message="Menyusun materi dengan AI."
    )
    output, completion = await _request_material(
        request, flags, reference, research, owner
    )

    judul_final = request.judul or output.judul
    await job_store.update(
        job.id, progress=62, message="Menyiapkan diagram dan ilustrasi."
    )
    images = await _render_illustrations(
        output,
        owner,
        judul_materi=judul_final,
        jenjang=request.jenjang,
        cari_internet=request.cari_internet,
    )

    sumber = _collect_sources(research.sumber, images)
    document = _build_document(request, output, images, sumber)

    if request.format_keluaran == "pptx":
        await job_store.update(
            job.id, progress=82, message="Menyusun berkas presentasi PPTX."
        )
        artifact, slide_count = await _write_pptx_artifact(
            job, document, jenjang=request.jenjang
        )
        result = _build_result(
            document,
            images,
            flags,
            completion,
            jumlah_slide=slide_count,
            kueri_riset=research.kueri,
        )
        media_type = PPTX_MEDIA_TYPE
    else:
        await job_store.update(job.id, progress=82, message="Menyusun berkas PDF.")
        artifact, pdf_bytes = await _write_pdf_artifact(job, document)
        result = _build_result(
            document,
            images,
            flags,
            completion,
            halaman_pdf=pdf_page_count(pdf_bytes),
            kueri_riset=research.kueri,
        )
        media_type = "application/pdf"

    await _finish(
        job,
        result=result,
        artifact=artifact,
        media_type=media_type,
        degraded=completion.degraded,
    )

    logger.info(
        "Materi selesai",
        job_id=job.id,
        bagian=len(document.isi),
        ilustrasi=len(images),
        degraded=completion.degraded,
    )