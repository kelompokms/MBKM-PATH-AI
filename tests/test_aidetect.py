"""Test penilaian heuristik indikasi AI."""

from __future__ import annotations

from app.domain.aidetect import analyze, band_for

SANTUAI = (
    "menurut gue sih fotosintesis itu ya proces tumbuhan bikin makanan pake "
    "cahaya matahari. gak tau deh kalo detailnya, yang penting tumbuhan butuh "
    "cahaya. gw pernah liat di kebun nenek, daun yang kena matahari lebih ijo. "
    "bener gak sih? hehe. intinya gitu deh yang gw inget dari pelajaran kemarin."
)

RAPIH = (
    "Fotosintesis merupakan proses biologis yang mengubah energi cahaya "
    "menjadi energi kimia. Proses tersebut berlangsung di dalam kloroplas "
    "pada sel tumbuhan hijau. Selain itu, fotosintesis menghasilkan glukosa "
    "yang berfungsi sebagai sumber energi utama bagi tumbuhan. Dengan "
    "demikian, fotosintesis menjadi dasar bagi hampir seluruh rantai makanan "
    "di permukaan bumi. Oleh karena itu, keberadaan cahaya matahari menjadi "
    "faktor yang sangat menentukan. Penting untuk diketahui bahwa proses ini "
    "juga melepaskan oksigen ke atmosfer. Dapat disimpulkan bahwa fotosintesis "
    "memiliki peran yang tidak tergantikan dalam kehidupan."
)

PENDEK = "Fotosintesis itu penting."


def test_tulisan_santai_berada_di_band_rendah() -> None:
    hasil = analyze(SANTUAI)

    assert hasil.skor < 35
    assert hasil.band == "Rendah"


def test_tulisan_rapih_menghasilkan_skor_lebih_tinggi() -> None:
    santai = analyze(SANTUAI)
    rapih = analyze(RAPIH)

    assert rapih.skor > santai.skor
    assert rapih.skor >= 35


def test_bukti_menyebutkan_alasan_yang_bisa_dibaca() -> None:
    hasil = analyze(RAPIH)

    assert hasil.bukti()
    assert any("frasa penghubung" in item.lower() for item in hasil.bukti())


def test_teks_terlalu_pendek_tidak_dinilai_ekstrem() -> None:
    hasil = analyze(PENDEK)

    assert hasil.band == "Sedang"
    assert hasil.bukti() == []
    assert "terlalu pendek" in hasil.sinyal[0].keterangan.lower()


def test_ambang_band_mengikuti_konfigurasi() -> None:
    assert band_for(10) == "Rendah"
    assert band_for(50) == "Sedang"
    assert band_for(90) == "Tinggi"


def test_skor_selalu_dalam_rentang_nol_sampai_seratus() -> None:
    for teks in (SANTUAI, RAPIH, PENDEK):
        hasil = analyze(teks)
        assert 0.0 <= hasil.skor <= 100.0


def test_sorotan_kalimat_ai_menandai_kalimat_formal_dan_menghasilkan_pdf() -> None:
    from app.domain.aidetect import find_ai_suspicious_spans
    from app.domain.documents import AiUsageEvidenceDocument, AiUsageHighlight
    from app.render.pdf import build_ai_usage_evidence_pdf

    teks = (
        "Secara fundamental, fotosintesis merupakan mekanisme biokimia esensial "
        "di mana organisme autotrof mengonversi energi cahaya menjadi energi kimia "
        "dalam bentuk glukosa secara komprehensif. "
        "Kalau menurut aku sih ini gampang banget dipahami pas praktikum kemarin."
    )
    spans = find_ai_suspicious_spans(teks, overall_score=75.0)
    assert len(spans) == 1
    assert "Secara fundamental" in teks[spans[0].start : spans[0].end]
    assert spans[0].alasan

    doc = AiUsageEvidenceDocument(
        pengajar="Ratna",
        mata_pelajaran="Biologi",
        kelas="VII A",
        tugas="UH 1",
        nama_siswa="Dedi Pratama",
        email_siswa="dedi@sekolah.id",
        persentase_indikasi=75.0,
        band="Tinggi",
        dinilai_model=False,
        bukti_ringkas=["Frasa formal khas AI terdeteksi"],
        teks_asli=teks,
        sorotan=[
            AiUsageHighlight(
                start=s.start,
                end=s.end,
                skor=s.skor,
                tingkat=s.tingkat,
                alasan=s.alasan,
            )
            for s in spans
        ],
    )
    pdf_bytes = build_ai_usage_evidence_pdf(doc)
    assert pdf_bytes.startswith(b"%PDF")