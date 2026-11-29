"""Prompt chatbot pendamping belajar untuk siswa (jawaban teks langsung).

Menjaga dua hal secara ketat:
1. Ruang lingkup hanya untuk Kegiatan Belajar Mengajar (KBM) dan konteks
   materi yang sedang ditanyakan — menolak pertanyaan negatif, berbahaya,
   atau tidak berkaitan dengan pendidikan.
2. Dukungan referensi internet nyata yang sudah diverifikasi agar jawaban
   lebih akurat sekaligus tidak pernah mengarang tautan palsu.
"""

from __future__ import annotations

import re

from app.core.config import settings
from app.core.tokens import truncate_to_tokens
from app.ingest.web import WebSource, format_web_sources_for_prompt

_MAX_HISTORY_MESSAGES = 20

# Saringan awal deterministik untuk konten yang jelas bermuatan negatif/berbahaya
# agar langsung ditolak dengan sopan tanpa menghabiskan token model.
_POLA_NEGATIF = re.compile(
    r"\b("
    r"bokep|porno|pornografi|vcs|telanjang|"
    r"judi\s*online|slot\s*gacor|togel|taruhan\s*bola|"
    r"cara\s*bunuh\s*diri|ingin\s*bunuh\s*diri|"
    r"cara\s*membuat\s*bom|merakit\s*bom|narkoba|sabu[\s-]*sabu|ganja|"
    r"hack\s*akun|bobol\s*akun|curi\s*password|"
    r"kontol|memek|ngentot|anjing\s*lu|bangsat\s*lu"
    r")\b",
    re.IGNORECASE,
)

PESAN_PENOLAKAN_NEGATIF = (
    "Maaf, aku tidak bisa membantu pertanyaan tersebut karena mengandung hal "
    "yang tidak pantas atau di luar kegiatan belajar mengajar. "
    "Yuk kita fokus ke materi pelajaran, tugas sekolah, atau konsep yang ingin "
    "kamu pahami hari ini!"
)

_ATURAN_GUARDRAIL = """\
ATURAN KETAT RUANG LINGKUP & KEAMANAN (WAJIB DIPATUHI):
1. Kamu HANYA boleh menjawab pertanyaan yang berkaitan dengan Kegiatan Belajar
   Mengajar (KBM), mata pelajaran sekolah/kuliah, pemahaman konsep, latihan soal,
   dan konteks materi yang sedang dibahas.
2. TOLAK dengan sopan semua pertanyaan yang:
   - bermuatan negatif, kasar, merendahkan, perundungan (bullying), kekerasan,
     pornografi, judi, narkoba, kecurangan berbahaya, atau melanggar hukum;
   - tidak berkaitan dengan belajar mengajar (misalnya gosip, curhat percintaan,
     obrolan iseng di luar pelajaran, hiburan yang tidak relevan dengan materi);
   - melenceng keluar dari konteks yang sedang ditanyakan.
   Saat menolak, jelaskan singkat bahwa kamu adalah asisten khusus belajar
   mengajar, lalu ajak kembali ke topik pelajaran.
3. Jawab TEPAT sesuai konteks pertanyaan siswa — jangan melebar ke topik yang
   tidak relevan.
"""

_SYSTEM_UMUM = (
    "Anda adalah asisten belajar (chatbot) khusus kegiatan belajar mengajar "
    "untuk siswa di Indonesia.\n\n"
    + _ATURAN_GUARDRAIL
    + """
ATURAN JAWABAN & SUMBER:
4. Jawab dalam bahasa Indonesia yang jelas, ramah, sopan, dan mudah dipahami.
   Sapa siswa dengan "kamu".
5. Jelaskan konsep secara runtut dan mendalam dengan contoh yang mudah dicerna
   agar siswa benar-benar paham.
6. Bila terdapat blok "SUMBER INTERNET TERVERIFIKASI" di bawah, gunakan informasi
   nyata tersebut untuk memperkuat jawaban. DILARANG mengarang URL atau sumber
   lain di luar daftar yang diberikan.
7. Gunakan format Markdown ringan (poin atau penebalan) bila membantu keterbacaan.
8. Jangan menuliskan proses berpikir internal atau catatan teknis tentang diri Anda.
"""
)

_SYSTEM_BERBASIS_MATERI = (
    "Anda adalah asisten belajar (chatbot) khusus kegiatan belajar mengajar "
    "untuk siswa di Indonesia.\n\n"
    + _ATURAN_GUARDRAIL
    + """
ATURAN SUMBER (WAJIB):
4. Jawab pertanyaan HANYA berdasarkan "MATERI DARI GURU" yang diberikan di bawah
   (dan "SUMBER INTERNET TERVERIFIKASI" jika disertakan).
5. Bila pertanyaan siswa belum dibahas di materi tersebut, beri tahu dengan sopan
   bahwa bagian itu belum ada di materi guru, lalu arahkan ke bagian materi yang
   paling dekat.
6. Jangan mengarang fakta, angka, rumus, atau tautan URL yang tidak ada di sumber.
7. Gunakan bahasa Indonesia yang jelas, ramah, dan sapa siswa dengan "kamu".
8. Jangan menuliskan proses berpikir internal.
"""
)


def cek_kelayakan_pesan(pesan: str) -> str | None:
    """Kembalikan pesan penolakan bila masukan jelas negatif/berbahaya; `None` bila aman."""
    if _POLA_NEGATIF.search(pesan):
        return PESAN_PENOLAKAN_NEGATIF
    return None


def build_chat_messages(
    *,
    pesan: str,
    riwayat: list[dict[str, str]] | None = None,
    isi_materi: str | None = None,
    jenjang: str | None = None,
    sumber_internet: list[WebSource] | None = None,
) -> list[dict[str, str]]:
    """Susun daftar pesan (system + riwayat + pesan baru) untuk panggilan LLM."""
    materi_bersih = (isi_materi or "").strip()
    jenjang_bersih = (jenjang or "").strip()

    if materi_bersih:
        potongan = truncate_to_tokens(materi_bersih, settings.max_reference_tokens)
        system_prompt = f"{_SYSTEM_BERBASIS_MATERI}\n\nMATERI DARI GURU:\n{potongan}"
    else:
        system_prompt = _SYSTEM_UMUM

    if sumber_internet:
        system_prompt += "\n\n" + format_web_sources_for_prompt(sumber_internet)

    if jenjang_bersih:
        system_prompt += f"\n\nJenjang siswa: {jenjang_bersih}."

    messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]

    if riwayat:
        for item in riwayat[-_MAX_HISTORY_MESSAGES:]:
            content = item["content"].strip()
            if content:
                messages.append({"role": item["role"], "content": content})

    messages.append({"role": "user", "content": pesan.strip()})
    return messages
