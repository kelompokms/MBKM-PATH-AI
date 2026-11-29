"""Test penyusunan PDF: isi harus benar-benar sampai ke halaman."""

from __future__ import annotations

import io

import pymupdf
from app.domain.documents import IllustrationImage, MaterialDocument, ReportDocument
from app.domain.schemas import (
    DiagramEdge,
    DiagramNode,
    DiagramSpec,
    MaterialSection,
    TableSpec,
)
from app.engines.diagrams import build_layout, split_flowchart_pages
from app.render.pdf import build_material_pdf, build_report_pdf, pdf_page_count
from app.render.pptx import build_material_pptx
from PIL import Image as PilImage
from pptx import Presentation


def _text_of(pdf_bytes: bytes) -> str:
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
        return "\n".join(page.get_text() for page in document)


def _png(width: int = 160, height: int = 90) -> bytes:
    """PNG kecil untuk menguji penempatan gambar."""
    buffer = io.BytesIO()
    PilImage.new("RGB", (width, height), (43, 95, 140)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_materi_pdf_berisi_kepala_isi_dan_kesimpulan() -> None:
    document = MaterialDocument(
        judul="Fotosintesis pada Tumbuhan Hijau",
        deskripsi_singkat="Penjelasan ringkas proses fotosintesis untuk kelas VII.",
        pertanyaan="Mengapa tumbuhan membutuhkan cahaya matahari?",
        isi=[
            MaterialSection(
                judul="Pengertian Fotosintesis",
                paragraf=[
                    "Fotosintesis adalah proses tumbuhan mengubah cahaya menjadi energi kimia."
                ],
                poin=["Berlangsung di kloroplas", "Menghasilkan glukosa dan oksigen"],
                tabel=TableSpec(
                    judul="Komponen utama",
                    kolom=["Komponen", "Peran"],
                    baris=[["Klorofil", "Menangkap cahaya"], ["Air", "Bahan baku"]],
                ),
            )
        ],
        kesimpulan=["Fotosintesis menghubungkan energi cahaya dengan kehidupan."],
        diagram=DiagramSpec(
            jenis="alur",
            judul="Alur fotosintesis",
            nodes=[
                DiagramNode(id="a", label="Cahaya matahari"),
                DiagramNode(id="b", label="Klorofil"),
                DiagramNode(id="c", label="Glukosa"),
            ],
            edges=[
                DiagramEdge(dari="a", ke="b"),
                DiagramEdge(dari="b", ke="c"),
            ],
        ),
    )

    pdf = build_material_pdf(document)
    text = _text_of(pdf)

    assert pdf.startswith(b"%PDF")
    assert "Fotosintesis pada Tumbuhan Hijau" in text
    assert "Pengertian Fotosintesis" in text
    assert "Kesimpulan" in text
    assert "Halaman 1 dari" in text
    assert "Klorofil" in text
    assert pdf_page_count(pdf) >= 1


def test_laporan_pdf_memuat_kepala_tetap_dan_tabel() -> None:
    document = ReportDocument(
        judul="Analisis Capaian Hasil Belajar Siswa",
        pengajar="Bu Ratna",
        mata_pelajaran="Biologi",
        kelas="VII A",
        tugas="Ulangan Harian 1",
        deskripsi=["Sebagian besar siswa memahami konsep dasar dengan baik."],
        kolom=[
            "No",
            "Email",
            "Nama Siswa",
            "Nilai",
            "Keterangan Hasil Capaian",
            "Saran untuk Siswa",
        ],
        baris=[
            ["1", "ani@sekolah.id", "Ani", "88", "Sangat Baik", "Pertahankan."],
            ["2", "budi@sekolah.id", "Budi", "64", "Cukup", "Latih soal hitungan."],
        ],
        lebar_kolom=[0.06, 0.22, 0.16, 0.08, 0.18, 0.30],
        kolom_tengah=[0, 3],
    )

    pdf = build_report_pdf(document)
    text = _text_of(pdf)

    assert "Analisis Capaian Hasil Belajar Siswa" in text
    assert "Bu Ratna" in text
    assert "Ulangan Harian 1" in text
    assert "ani@sekolah.id" in text
    assert "Sangat Baik" in text


def test_tabel_panjang_berlanjut_ke_halaman_berikut() -> None:
    rows = [
        [str(index), f"siswa{index}@sekolah.id", f"Siswa {index}", str(60 + index % 40), "Baik", "—"]
        for index in range(1, 61)
    ]
    document = ReportDocument(
        judul="Analisis Capaian Hasil Belajar Siswa",
        pengajar="Bu Ratna",
        mata_pelajaran="Biologi",
        kelas="VII A",
        tugas="Ulangan Harian 1",
        deskripsi=["Ringkasan."],
        kolom=["No", "Email", "Nama Siswa", "Nilai", "Keterangan", "Saran"],
        baris=rows,
        lebar_kolom=[0.06, 0.24, 0.16, 0.08, 0.16, 0.30],
        kolom_tengah=[0, 3],
    )

    pdf = build_report_pdf(document)

    assert pdf_page_count(pdf) > 1
    text = _text_of(pdf)
    # Header tabel harus diulang di halaman berikutnya.
    assert text.count("Nama Siswa") > 1
    assert "siswa60@sekolah.id" in text


def test_materi_dengan_ilustrasi() -> None:
    document = MaterialDocument(
        judul="Siklus Air",
        deskripsi_singkat="Penjelasan siklus air.",
        isi=[MaterialSection(judul="Penguapan", paragraf=["Air menguap karena panas."])],
        kesimpulan=["Air terus berputar."],
        ilustrasi=[
            IllustrationImage(
                judul="Siklus air", keterangan="Ilustrasi siklus air.", image=_png()
            )
        ],
    )

    pdf = build_material_pdf(document)

    assert pdf.startswith(b"%PDF")
    assert pdf_page_count(pdf) >= 1


def test_diagram_peta_pikiran_tidak_error() -> None:
    document = MaterialDocument(
        judul="Peta Pikiran Ekosistem",
        deskripsi_singkat="Ringkasan ekosistem.",
        isi=[MaterialSection(judul="Komponen", paragraf=["Produsen dan konsumen."])],
        kesimpulan=["Ekosistem saling bergantung."],
        diagram=DiagramSpec(
            jenis="peta_pikiran",
            judul="Ekosistem",
            nodes=[
                DiagramNode(id="pusat", label="Ekosistem"),
                DiagramNode(id="p", label="Produsen"),
                DiagramNode(id="k", label="Konsumen"),
                DiagramNode(id="pg", label="Pengurai"),
            ],
            edges=[
                DiagramEdge(dari="pusat", ke="p"),
                DiagramEdge(dari="pusat", ke="k"),
                DiagramEdge(dari="pusat", ke="pg"),
            ],
        ),
    )

    pdf = build_material_pdf(document)

    assert pdf.startswith(b"%PDF")


def test_peta_pikiran_bertingkat_bebas_tumpuk_dan_muat_halaman() -> None:
    spec = DiagramSpec(
        jenis="peta_pikiran",
        judul="Klasifikasi Makhluk Hidup",
        nodes=[
            DiagramNode(id="root", label="Makhluk Hidup"),
            DiagramNode(id="b1", label="Tumbuhan"),
            DiagramNode(id="b2", label="Hewan"),
            DiagramNode(id="b3", label="Jamur"),
            DiagramNode(id="l1", label="Berbiji"),
            DiagramNode(id="l2", label="Paku-pakuan"),
            DiagramNode(id="l3", label="Vertebrata"),
            DiagramNode(id="l4", label="Avertebrata"),
            DiagramNode(id="l5", label="Uniseluler"),
            DiagramNode(id="l6", label="Multiseluler"),
        ],
        edges=[
            DiagramEdge(dari="root", ke="b1"),
            DiagramEdge(dari="root", ke="b2"),
            DiagramEdge(dari="root", ke="b3"),
            DiagramEdge(dari="b1", ke="l1"),
            DiagramEdge(dari="b1", ke="l2"),
            DiagramEdge(dari="b2", ke="l3"),
            DiagramEdge(dari="b2", ke="l4"),
            DiagramEdge(dari="b3", ke="l5"),
            DiagramEdge(dari="b3", ke="l6"),
        ],
    )

    max_width = 491.0
    layout = build_layout(spec, max_width=max_width)

    assert len(layout.boxes) == 10
    assert len(layout.links) == 9

    root_box = layout.box("root")
    assert root_box is not None and root_box.level == 0
    for bid in ("b1", "b2", "b3"):
        box = layout.box(bid)
        assert box is not None and box.level == 1
    for lid in ("l1", "l2", "l3", "l4", "l5", "l6"):
        box = layout.box(lid)
        assert box is not None and box.level == 2

    for box in layout.boxes:
        assert box.x >= -1e-6
        assert box.x + box.width <= max_width + 1.0

    for i, box_a in enumerate(layout.boxes):
        for box_b in layout.boxes[i + 1 :]:
            separated = (
                box_a.x + box_a.width <= box_b.x + 1e-6
                or box_b.x + box_b.width <= box_a.x + 1e-6
                or box_a.y + box_a.height <= box_b.y + 1e-6
                or box_b.y + box_b.height <= box_a.y + 1e-6
            )
            assert separated, f"Kotak {box_a.key} dan {box_b.key} saling menumpuk!"


def test_variasi_tema_pdf_dan_pptx_serta_sumber_gambar() -> None:
    sumber_gambar = "https://openverse.org/image/contoh-diagram-hidrologi"
    for tema_nama in ("samudra", "rimba", "terakota", "violet", "minimalis"):
        document = MaterialDocument(
            judul=f"Siklus Air ({tema_nama})",
            deskripsi_singkat="Penjelasan siklus air lengkap dengan visual terselip.",
            tema=tema_nama,
            isi=[
                MaterialSection(
                    judul="Tahap Penguapan",
                    paragraf=["Air permukaan menguap akibat energi panas matahari."],
                    poin=["Evaporasi dari laut", "Transpirasi dari tumbuhan"],
                ),
                MaterialSection(
                    judul="Tahap Kondensasi dan Presipitasi",
                    paragraf=["Uap air mendingin menjadi awan lalu turun sebagai hujan."],
                    poin=["Pembentukan awan", "Hujan dan infiltrasi"],
                ),
            ],
            kesimpulan=["Siklus air menjaga ketersediaan air tawar di bumi."],
            diagrams=[
                DiagramSpec(
                    jenis="peta_pikiran",
                    judul="Peta Pikiran Siklus Air",
                    nodes=[
                        DiagramNode(id="a", label="Siklus Air"),
                        DiagramNode(id="b", label="Evaporasi"),
                        DiagramNode(id="c", label="Kondensasi"),
                        DiagramNode(id="d", label="Presipitasi"),
                    ],
                    edges=[
                        DiagramEdge(dari="a", ke="b"),
                        DiagramEdge(dari="a", ke="c"),
                        DiagramEdge(dari="a", ke="d"),
                    ],
                ),
                DiagramSpec(
                    jenis="alur",
                    judul="Alur Proses Hujan",
                    nodes=[
                        DiagramNode(id="s1", label="Penguapan"),
                        DiagramNode(id="s2", label="Awan"),
                        DiagramNode(id="s3", label="Hujan"),
                    ],
                    edges=[
                        DiagramEdge(dari="s1", ke="s2"),
                        DiagramEdge(dari="s2", ke="s3"),
                    ],
                ),
            ],
            ilustrasi=[
                IllustrationImage(
                    judul="Diagram Siklus Hidrologi",
                    keterangan="Ilustrasi alur penguapan hingga hujan.",
                    image=_png(),
                    sumber_url=sumber_gambar,
                )
            ],
        )

        pdf_bytes = build_material_pdf(document)
        assert pdf_bytes.startswith(b"%PDF")
        pdf_text = _text_of(pdf_bytes)
        assert "Sumber gambar:" in pdf_text
        assert sumber_gambar in pdf_text

        pptx_bytes, slide_count = build_material_pptx(document, jenjang="SMP Kelas VII")
        prs = Presentation(io.BytesIO(pptx_bytes))
        assert slide_count == len(prs.slides) >= 6
        slide_texts = "\n".join(
            shape.text
            for slide in prs.slides
            for shape in slide.shapes
            if shape.has_text_frame
        )
        assert "Sumber gambar:" in slide_texts
        assert sumber_gambar in slide_texts


def test_flowchart_ansi_iso_ortogonal_dan_bebas_tumpuk() -> None:
    spec = DiagramSpec(
        jenis="alur",
        judul="Prosedur Pengujian Suhu Larutan",
        nodes=[
            DiagramNode(id="mulai", label="Mulai", simbol="terminal"),
            DiagramNode(id="siap", label="Siapkan alat ukur", simbol="persiapan"),
            DiagramNode(id="inp", label="Input suhu awal", simbol="input_output"),
            DiagramNode(id="proc", label="Hitung selisih suhu", simbol="proses"),
            DiagramNode(id="cek", label="Apakah suhu stabil?", simbol="keputusan"),
            DiagramNode(id="db", label="Simpan ke basis data", simbol="penyimpanan"),
            DiagramNode(id="dok", label="Cetak laporan hasil", simbol="dokumen"),
            DiagramNode(id="akhir", label="Selesai", simbol="terminal"),
        ],
        edges=[
            DiagramEdge(dari="mulai", ke="siap"),
            DiagramEdge(dari="siap", ke="inp"),
            DiagramEdge(dari="inp", ke="proc"),
            DiagramEdge(dari="proc", ke="cek"),
            DiagramEdge(dari="cek", ke="inp", label="Tidak"),
            DiagramEdge(dari="cek", ke="db", label="Ya"),
            DiagramEdge(dari="db", ke="dok"),
            DiagramEdge(dari="dok", ke="akhir"),
        ],
    )

    layout = build_layout(spec, max_width=491.0)
    assert len(layout.boxes) == 8
    assert len(layout.links) == 8

    # 1) Nol tumpang tindih antar simbol.
    for i, box_a in enumerate(layout.boxes):
        for box_b in layout.boxes[i + 1 :]:
            separated = (
                box_a.x + box_a.width <= box_b.x + 1e-6
                or box_b.x + box_b.width <= box_a.x + 1e-6
                or box_a.y + box_a.height <= box_b.y + 1e-6
                or box_b.y + box_b.height <= box_a.y + 1e-6
            )
            assert separated, f"Simbol {box_a.key} dan {box_b.key} saling menumpuk!"

    # 2) Seluruh segmen garis flowchart wajib 100% ortogonal (horizontal/vertikal).
    reverse_links = [lnk for lnk in layout.links if lnk.is_reverse]
    assert len(reverse_links) == 1
    assert reverse_links[0].source == "cek" and reverse_links[0].target == "inp"
    assert len(reverse_links[0].points) >= 4

    for lnk in layout.links:
        assert len(lnk.points) >= 2
        for (x1, y1), (x2, y2) in zip(lnk.points, lnk.points[1:], strict=False):
            assert abs(x1 - x2) < 1e-3 or abs(y1 - y2) < 1e-3

    # 3) PDF & PPTX merender legenda ANSI/ISO, label cabang, dan ujung panah nyata.
    doc = MaterialDocument(
        judul="Praktikum Pengukuran Suhu",
        deskripsi_singkat="Langkah praktikum dengan flowchart standar ANSI/ISO.",
        isi=[MaterialSection(judul="Prosedur", paragraf=["Ikuti alur pengujian."])],
        kesimpulan=["Pengukuran berulang memastikan data akurat."],
        diagrams=[spec],
    )
    pdf_bytes = build_material_pdf(doc)
    assert pdf_bytes.startswith(b"%PDF")
    pdf_text = _text_of(pdf_bytes)
    assert "Standar ANSI/ISO:" in pdf_text
    assert "Ya" in pdf_text and "Tidak" in pdf_text

    pptx_bytes, _ = build_material_pptx(doc, jenjang="SMA Kelas X")
    prs = Presentation(io.BytesIO(pptx_bytes))
    all_xml = "\n".join(slide._element.xml for slide in prs.slides)
    assert "tailEnd" in all_xml
    slide_texts = "\n".join(
        shape.text
        for slide in prs.slides
        for shape in slide.shapes
        if shape.has_text_frame
    )
    assert "Simbol ANSI X3.5 / ISO 5807:" in slide_texts
    assert "Ya" in slide_texts and "Tidak" in slide_texts


def test_flowchart_panjang_dipecah_dengan_konektor_ansi() -> None:
    nodes = [DiagramNode(id="n0", label="Mulai", simbol="terminal")]
    nodes.extend(
        DiagramNode(id=f"n{i}", label=f"Langkah {i}", simbol="proses")
        for i in range(1, 8)
    )
    nodes.append(DiagramNode(id="n8", label="Selesai", simbol="terminal"))
    edges = [DiagramEdge(dari=f"n{i}", ke=f"n{i + 1}") for i in range(8)]

    spec = DiagramSpec(jenis="alur", judul="Alur Panjang", nodes=nodes, edges=edges)
    parts = split_flowchart_pages(spec, max_layers=6)

    assert len(parts) == 2
    assert any(n.simbol == "konektor" and n.label == "A" for n in parts[0].nodes)
    assert any(n.simbol == "konektor" and n.label == "A" for n in parts[1].nodes)

