"""Endpoint chatbot bantuan AI untuk siswa (jawaban teks langsung, tanpa PDF)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import CallerDep
from app.core.errors import InvalidRequest
from app.core.llm import llm
from app.core.tasks import Task
from app.ingest.web import WebSource, search_web
from app.prompts.chat_siswa import build_chat_messages, cek_kelayakan_pesan

router = APIRouter(prefix="/v1/chat", tags=["chat"])


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"] = Field(
        description="Pengirim pesan: 'user' (siswa) atau 'assistant' (AI)"
    )
    content: str = Field(min_length=1, max_length=4000, description="Isi pesan")


class WebSourceItem(BaseModel):
    judul: str
    url: str


class ChatRequestBody(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "pesan": "",
                "riwayat": [],
                "isi_materi": "",
                "jenjang": "",
                "cari_internet": True,
                "gunakan_model_gratis": False,
            }
        }
    )

    pesan: str = Field(
        min_length=1,
        max_length=4000,
        description="Pertanyaan terkait kegiatan belajar mengajar (wajib)",
    )
    riwayat: list[ChatMessage] = Field(
        default_factory=list,
        max_length=20,
        description="Riwayat percakapan sebelumnya agar AI ingat konteks (opsional)",
    )
    isi_materi: str = Field(
        default="",
        description=(
            "Teks materi dari guru (opsional). Bila diisi, AI mengutamakan "
            "jawaban berdasarkan materi tersebut."
        ),
    )
    jenjang: str = Field(
        default="",
        max_length=80,
        description="Jenjang pendidikan siswa, mis. SMP kelas VII (opsional)",
    )
    cari_internet: bool = Field(
        default=True,
        description=(
            "Cari referensi nyata & terverifikasi dari internet untuk memperkaya "
            "jawaban (bawaan: true)"
        ),
    )
    gunakan_model_gratis: bool = Field(
        default=False,
        description="Toggle: true untuk memakai model gratis, false untuk token berbayar",
    )


class ChatResponseBody(BaseModel):
    jawaban: str
    model: str
    route: Literal["paid", "free"]
    degraded: bool
    berbasis_materi: bool
    ditolak: bool = False
    sumber: list[WebSourceItem] = Field(default_factory=list)


@router.post(
    "",
    summary="Chat bantuan belajar dengan AI",
    description=(
        "Chatbot khusus Kegiatan Belajar Mengajar (KBM) yang mengembalikan "
        "jawaban teks JSON langsung (tanpa PDF dan tanpa polling job). "
        "Pertanyaan bermuatan negatif atau di luar konteks belajar akan ditolak. "
        "Dapat memanfaatkan sumber internet nyata yang terverifikasi (`cari_internet=true`)."
    ),
    response_model=ChatResponseBody,
)
async def chat_with_ai(
    caller: CallerDep,
    body: ChatRequestBody,
) -> ChatResponseBody:
    pesan = body.pesan.strip()
    if not pesan:
        raise InvalidRequest("Pesan tidak boleh kosong.")

    penolakan = cek_kelayakan_pesan(pesan)
    if penolakan is not None:
        return ChatResponseBody(
            jawaban=penolakan,
            model="guardrail",
            route="free",
            degraded=False,
            berbasis_materi=bool(body.isi_materi.strip()),
            ditolak=True,
            sumber=[],
        )

    sumber_web: list[WebSource] = []
    if body.cari_internet and (
        not body.isi_materi.strip() or caller.role != "student"
    ):
        sumber_web = await search_web(pesan)

    messages = build_chat_messages(
        pesan=pesan,
        riwayat=[{"role": m.role, "content": m.content} for m in body.riwayat],
        isi_materi=body.isi_materi,
        jenjang=body.jenjang,
        sumber_internet=sumber_web,
    )

    completion = await llm.complete(
        task=Task.STUDENT_CHAT,
        messages=messages,
        owner=caller.fingerprint,
        prefer_free=body.gunakan_model_gratis,
    )

    return ChatResponseBody(
        jawaban=completion.content.strip(),
        model=completion.response.model,
        route=completion.route,
        degraded=completion.degraded,
        berbasis_materi=bool(body.isi_materi.strip()),
        ditolak=False,
        sumber=[WebSourceItem(judul=s.judul, url=s.url) for s in sumber_web],
    )
