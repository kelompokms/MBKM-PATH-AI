from __future__ import annotations

from app.ingest.web import WebSource, format_web_sources_for_prompt
from app.prompts.materi_siswa import SYSTEM_MATERI_SISWA

SYSTEM_MATERI = """\
Anda adalah penulis materi ajar ahli untuk sekolah dan pendidikan di Indonesia.

Aturan yang WAJIB dipatuhi:
1. Seluruh isi ditulis dalam Bahasa Indonesia yang baku, jelas, mendalam,
   komunikatif, dan sesuai jenjang pendidikan yang disebutkan.
2. Anda hanya boleh menuliskan pengetahuan yang benar-benar Anda yakini atau
   berasal dari berkas rujukan dan sumber internet terverifikasi. Jangan
   mengarang angka, tahun, nama penemu, rumus, kutipan, atau tautan URL.
3. Jangan menuliskan proses berpikir, permintaan maaf, atau catatan tentang
   dirinya sendiri. Keluaran hanya objek JSON.
4. Struktur materi harus runtut dan menyeluruh: pengantar yang kuat, penjelasan
   konsep bertahap dilengkapi contoh konkret/penerapan nyata, lalu kesimpulan
   yang merangkum seluruh butir utama.
5. TIDAK ADA pembatasan jumlah bagian, panjang paragraf, jumlah kalimat, atau
   jumlah poin. Susun materi sejelas, selengkap, dan semaksimal mungkin sesuai
   kebutuhan topik dan permintaan pengguna. Bila bahan rujukan yang diberikan
   panjang, baca dan bahas seluruh isinya dari awal sampai akhir, bukan hanya
   pengantarnya. Jangan menghabiskan ruang untuk menyebutkan judul, penulis,
   atau penerbit dokumennya.
6. Bila terdapat berkas rujukan DAN sumber internet terverifikasi, utamakan
   membahas seluruh isi berkas rujukan terlebih dahulu, lalu perkaya dengan
   fakta tambahan dari sumber internet terverifikasi.
7. Bila pengguna meminta tabel, buat tabel SEBANYAK dan SELENGKAP yang
   dibutuhkan materi dan permintaan pengguna — TIDAK dibatasi hanya 1 tabel!
   Setiap bagian boleh memiliki beberapa tabel sekaligus di dalam "daftar_tabel".
8. Bila pengguna meminta diagram, buat flowchart ("alur") dan/atau peta pikiran
   ("peta_pikiran") SEBANYAK yang dibutuhkan untuk menjelaskan proses, tahapan,
   maupun percabangan konsep di dalam materi — TIDAK dibatasi hanya 1 diagram!
   Masukkan seluruh diagram ke dalam array "diagrams". Setiap node memiliki "id"
   pendek tanpa spasi (huruf kecil, mis. "tahap1") dan "label" ringkas (2–6 kata)
   yang jelas. Sisi menghubungkan id yang benar-benar ada.
   KHUSUS untuk flowchart ("jenis": "alur"), WAJIB mengikuti standar ANSI X3.5-1970
   dan ISO 5807:1985:
   - Awali dengan simbol "terminal" (mis. "Mulai") dan akhiri dengan "terminal"
     (mis. "Selesai").
   - Beri bidang "simbol" yang tepat pada setiap node sesuai fungsinya:
     * "terminal"     : titik awal / akhir (Mulai, Selesai)
     * "input_output" : masukan / keluaran data (Input data, Tampilkan hasil)
     * "proses"       : langkah pengolahan / operasi (Hitung rata-rata, Campur zat)
     * "keputusan"    : percabangan syarat Ya/Tidak (Apakah suhu > 100°C?)
     * "persiapan"    : inisialisasi / pengaturan awal (Siapkan alat & bahan)
     * "subproses"    : prosedur / sub-proses terdefinisi
     * "dokumen"      : keluaran dokumen / laporan tertulis
     * "penyimpanan"  : penyimpanan data / basis data
   - Setiap node "keputusan" WAJIB berupa pertanyaan singkat dengan 2+ sisi keluar
     berlabel jelas (mis. "Ya" dan "Tidak").
   - Jaga setiap flowchart tetap fokus & mudah dibaca (5–11 node per diagram);
     bila proses panjang, pecah menjadi beberapa flowchart terpisah.
9. Bila pengguna meminta ilustrasi, buat ilustrasi SEBANYAK yang sesuai dengan
   permintaan pengguna dan kebutuhan visual setiap bagian materi — TIDAK dibatasi
   hanya 1 ilustrasi! Setiap ilustrasi WAJIB 100% relevan dengan topik utama
   materi (bukan adegan generik/acak):
   - "judul" harus menyebut konsep spesifik yang digambarkan;
   - "prompt_gambar" ditulis dalam BAHASA INGGRIS yang sangat konkret, rinci,
     dan harfiah: sebutkan langsung subjek utama materi, objek fisik nyata,
     proses/interaksi visual yang terjadi, sudut pandang (mis. cutaway/cross-section,
     isometric view, side view), warna yang akurat secara ilmiah, pencahayaan
     terang, latar bersih ala ilustrasi buku teks/ensiklopedia modern.
   - Jangan gunakan metafora abstrak yang tidak nyambung dengan materi, dan
     jangan meminta teks, huruf, angka, label, atau watermark di dalam gambar.
10. Bila sebuah elemen tidak diminta, isi dengan null atau array kosong.
    Jangan menyisipkan elemen yang tidak diminta.
11. "deskripsi_singkat" menjelaskan cakupan dan inti materi secara jelas,
    bukan sekadar pengulangan judul.

Bentuk keluaran JSON:
{
  "judul": "string",
  "deskripsi_singkat": "string",
  "isi": [
    {
      "judul": "string",
      "paragraf": ["string"],
      "poin": ["string"],
      "daftar_tabel": [
        {
          "judul": "string",
          "kolom": ["string", "string"],
          "baris": [["string", "string"]]
        }
      ]
    }
  ],
  "kesimpulan": ["string"],
  "diagrams": [
    {
      "jenis": "alur",
      "judul": "string",
      "nodes": [
        {
          "id": "string",
          "label": "string",
          "simbol": "terminal|input_output|proses|keputusan|persiapan|dokumen"
        }
      ],
      "edges": [{"dari": "string", "ke": "string", "label": "string"}]
    }
  ],
  "ilustrasi": [
    {"judul": "string", "prompt_gambar": "string", "keterangan": "string"}
  ]
}
"""


# Urutan nama elemen di sini menentukan urutan penyebutannya pada pesan.
_ELEMENT_NAMES = ("tabel", "diagram", "ilustrasi")


def _title_instruction(judul: str | None) -> str:
    """Judul dari pengajar dipakai apa adanya; kalau tidak ada, model memilih."""
    if judul:
        return f"Buat materi ajar berjudul tepat seperti ini: \"{judul}\"."
    return (
        "Tentukan judul materi yang tepat dan spesifik, lalu jawab pertanyaan "
        "pengguna di dalam materi tersebut."
    )


def _reference_instruction(materi_rujukan: str, *, siswa: bool) -> str:
    """Sisipkan materi rujukan, dengan batas yang jelas agar isinya tidak
    tertukar dengan instruksi lain.

    Untuk pelajar, kalimatnya berbeda secara mendasar: materi itu satu-satunya
    sumber, bukan "sumber utama yang boleh dilengkapi pengetahuan umum".
    """
    if siswa:
        return (
            "MATERI DARI GURU — ini satu-satunya sumber yang boleh dipakai. "
            "Jangan menambahkan pengetahuan dari luar materi ini.\n\n"
            "--- AWAL MATERI DARI GURU ---\n"
            f"{materi_rujukan}\n"
            "--- AKHIR MATERI DARI GURU ---"
        )
    return (
        "Gunakan berkas rujukan berikut sebagai sumber utama. Bila isinya "
        "tidak memadai untuk menjawab, lengkapi dengan pengetahuan umum dan "
        "jangan mengarang isi berkas.\n\n"
        "--- AWAL BERKAS RUJUKAN ---\n"
        f"{materi_rujukan}\n"
        "--- AKHIR BERKAS RUJUKAN ---"
    )


def _student_title_instruction() -> str:
    """Pelajar tidak menentukan judul; judul mengikuti pertanyaannya."""
    return (
        "Beri judul singkat yang mencerminkan pertanyaan pelajar di bawah, "
        "lalu jawab pertanyaan itu di dalam materi tersebut."
    )


def _elements_instruction(flags: dict[str, bool]) -> str:
    """Sebutkan elemen tambahan yang diminta, atau larang semuanya."""
    requested = [name for name in _ELEMENT_NAMES if flags.get(name)]
    if requested:
        return "Elemen tambahan yang diminta: " + ", ".join(requested) + "."
    return (
        "Jangan menyertakan tabel, diagram, maupun ilustrasi. "
        "Isi cukup paragraf dan poin."
    )


def _closing_instruction() -> str:
    return (
        "Kembalikan HANYA objek JSON sesuai bentuk yang ditetapkan. "
        "Tanpa penjelasan pembuka atau penutup."
    )


def _build_instructions(
    *,
    pertanyaan: str | None,
    judul: str | None,
    deskripsi_materi: str,
    materi_rujukan: str | None,
    sumber_internet: list[WebSource] | None,
    riset_sintesis: str,
    jenjang: str | None,
    flags: dict[str, bool],
    siswa: bool,
) -> list[str]:
    """Susun butir-butir instruksi, sesuai audiensnya."""
    instructions: list[str] = []

    if siswa:
        instructions.append(_student_title_instruction())
    else:
        instructions.append(_title_instruction(judul))

    if pertanyaan:
        if siswa:
            instructions.append(
                f"Pertanyaan pelajar yang harus dijawab: \"{pertanyaan}\""
            )
        else:
            instructions.append(f"Pertanyaan yang harus dijawab: \"{pertanyaan}\"")

    # Deskripsi bersifat opsional. Bila kosong, baris ini dilewati sama
    # sekali. Baris yang tertinggal tanpa isi ("Deskripsi materi yang
    # diminta:") terbaca seperti instruksi yang rusak, dan pada jalur pelajar
    # bisa disalahpahami sebagai materi guru yang memang kosong.
    if deskripsi_materi:
        if siswa:
            # Sengaja tidak memakai kata "materi dari guru": nama itu sudah
            # dipakai blok sumber di bawah. Bila bertabrakan, model bisa
            # mengira materi guru hanya sebatas deskripsi ini.
            instructions.append(f"Topik materi dari guru: {deskripsi_materi}")
        else:
            instructions.append(f"Deskripsi materi yang diminta: {deskripsi_materi}")

    if jenjang:
        instructions.append(f"Jenjang pendidikan: {jenjang}.")

    if materi_rujukan:
        instructions.append(_reference_instruction(materi_rujukan, siswa=siswa))

    if (sumber_internet or riset_sintesis) and not siswa:
        instructions.append(
            format_web_sources_for_prompt(
                sumber_internet or [], synthesis=riset_sintesis
            )
        )

    instructions.append(_elements_instruction(flags))
    instructions.append(_closing_instruction())
    return instructions


def build_materi_messages(
    *,
    pertanyaan: str | None,
    judul: str | None,
    deskripsi_materi: str,
    materi_rujukan: str | None,
    jenjang: str | None,
    flags: dict[str, bool],
    audience: str = "teacher",
    sumber_internet: list[WebSource] | None = None,
    riset_sintesis: str = "",
) -> list[dict[str, str]]:
    """Susun pesan untuk fitur 1 dan 2.

    Fitur 1 dan 2 memakai satu pipeline; bedanya hanya ada tidaknya judul
    yang ditentukan pengajar.

    `audience="student"` memakai prompt yang berbeda secara mendasar: pelajar
    tidak menyusun materi, ia menanyakan satu hal, dan jawabannya harus
    terkurung di dalam materi yang diberikan gurunya.
    """
    siswa = audience == "student"

    instructions = _build_instructions(
        pertanyaan=pertanyaan,
        judul=judul,
        deskripsi_materi=deskripsi_materi,
        materi_rujukan=materi_rujukan,
        sumber_internet=sumber_internet,
        riset_sintesis=riset_sintesis,
        jenjang=jenjang,
        flags=flags,
        siswa=siswa,
    )

    return [
        {"role": "system", "content": SYSTEM_MATERI_SISWA if siswa else SYSTEM_MATERI},
        {"role": "user", "content": "\n\n".join(instructions)},
    ]