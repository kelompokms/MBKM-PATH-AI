"""Perhitungan kemiripan jawaban antarsiswa, sepenuhnya deterministik.

Model bahasa tidak dipakai untuk menghitung angka di sini. Alasannya bukan
soal biaya, melainkan kepastian: persentase kemiripan adalah tuduhan yang
akan ditanyakan siswa dan orang tua. Angka yang berubah setiap kali
dijalankan tidak bisa dipertahankan.

Dua ukuran dipakai bersama karena masing-masing punya titik buta:

- **Jaccard pada shingle kata** menangkap penyalinan harfiah, termasuk
  ketika kata-kata diacak sedikit.
- **Cosine TF-IDF** menangkap kesamaan tema walau kalimatnya disusun ulang,
  karena kata umum diberi bobot rendah.

Rata-rata keduanya cukup stabil untuk memisahkan tiga wilayah: jelas berbeda,
jelas mirip, dan pita abu-abu. Hanya pita abu-abu yang diserahkan ke model
sebagai wasit, dan model tidak pernah menentukan angka akhir — ia hanya
menyempurnakan nilai yang sudah dihitung.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

_NON_WORD_RE = re.compile(r"[^\w\s]", re.UNICODE)
_WHITESPACE_RE = re.compile(r"\s+")
_WORD_SPAN_RE = re.compile(r"[^\W_]+", re.UNICODE)
_SENTENCE_SPAN_RE = re.compile(r"[^.!?\n]+(?:[.!?]+|$)")


@dataclass(frozen=True)
class MatchedSpan:
    """Rentang karakter pada jawaban asli siswa yang terdeteksi mirip."""

    start: int
    end: int
    partner_index: int
    partner_persentase: float

# Kata yang terlalu umum untuk membantu membedakan dua jawaban.
_STOPWORDS = frozenset(
    {
        "yang", "dan", "di", "ke", "dari", "untuk", "pada", "dengan",
        "ini", "itu", "adalah", "akan", "tidak", "juga", "dalam",
        "sebagai", "oleh", "atau", "karena", "bahwa", "telah", "sudah",
        "masih", "bisa", "dapat", "para", "lebih", "sangat", "serta",
        "namun", "tetapi", "sehingga", "apabila", "jika", "maka",
        "hal", "satu", "dua", "tiga", "kami", "kita", "anda", "saya",
        "mereka", "dia", "ia", "nya",
    }
)


@dataclass
class PairResult:
    a: int
    b: int
    jaccard: float
    cosine: float
    skor: float
    sumber: str = "deterministik"


@dataclass
class SimilarityReport:
    # `matriks[i][j]` = skor 0..1 antara siswa i dan j (bentuk simetris).
    matriks: list[list[float]] = field(default_factory=list)
    pasangan: list[PairResult] = field(default_factory=list)
    # Persentase kemiripan tertinggi untuk tiap siswa.
    tertinggi: list[float] = field(default_factory=list)
    # Indeks siswa dengan kemiripan tertinggi, untuk keterangan tambahan.
    pasangan_tertinggi: list[int | None] = field(default_factory=list)


def normalize(text: str) -> str:
    lowered = text.lower().replace("\u2019", "'").replace("\u2018", "'")
    return _WHITESPACE_RE.sub(" ", _NON_WORD_RE.sub(" ", lowered)).strip()


def tokenize(text: str) -> list[str]:
    return [word for word in normalize(text).split() if word]


def shingles(tokens: list[str], size: int) -> set[str]:
    """Himpunan potongan berurutan sepanjang `size` kata."""
    if len(tokens) < size:
        return {" ".join(tokens)} if tokens else set()
    return {" ".join(tokens[i : i + size]) for i in range(len(tokens) - size + 1)}


def jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 0.0
    if not a or not b:
        return 0.0
    intersection = len(a & b)
    union = len(a | b)
    return intersection / union if union else 0.0


def tfidf_vectors(documents: list[list[str]]) -> list[dict[str, float]]:
    """Vektor TF-IDF sederhana. Nol dependensi, cukup untuk ≤100 dokumen."""
    total_docs = len(documents)
    document_frequency: dict[str, int] = {}

    for tokens in documents:
        for term in set(tokens):
            document_frequency[term] = document_frequency.get(term, 0) + 1

    idf = {
        term: math.log((1 + total_docs) / (1 + freq)) + 1.0
        for term, freq in document_frequency.items()
    }

    vectors: list[dict[str, float]] = []
    for tokens in documents:
        counts: dict[str, int] = {}
        for token in tokens:
            if token in _STOPWORDS:
                continue
            counts[token] = counts.get(token, 0) + 1

        total = sum(counts.values())
        if total == 0:
            vectors.append({})
            continue

        vectors.append(
            {term: (count / total) * idf[term] for term, count in counts.items()}
        )

    return vectors


def cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    # Iterasi kamus yang lebih kecil agar perhitungan tetap ringan.
    if len(a) > len(b):
        a, b = b, a
    dot = sum(value * b.get(term, 0.0) for term, value in a.items())
    if dot == 0.0:
        return 0.0
    norm_a = math.sqrt(sum(value * value for value in a.values()))
    norm_b = math.sqrt(sum(value * value for value in b.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def build_pairs(
    texts: list[str], *, shingle_size: int = 5
) -> list[PairResult]:
    """Hitung skor untuk setiap pasangan unik (i < j)."""
    tokens = [tokenize(text) for text in texts]
    shingle_sets = [shingles(item, shingle_size) for item in tokens]
    vectors = tfidf_vectors(tokens)

    results: list[PairResult] = []
    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            jac = jaccard(shingle_sets[i], shingle_sets[j])
            cos = cosine(vectors[i], vectors[j])
            # Rata-rata sederhana: tidak ada alasan kuat memberi bobot
            # berbeda, dan bobot yang dikarang akan sulit dipertanggungjawabkan.
            score = round(0.5 * jac + 0.5 * cos, 4)
            results.append(
                PairResult(
                    a=i, b=j, jaccard=round(jac, 4), cosine=round(cos, 4), skor=score
                )
            )
    return results


def _pair_score(pair: PairResult) -> float:
    """Pengurut untuk `sorted`: dari pasangan paling mirip ke paling beda."""
    return pair.skor


def select_grey_band(
    pairs: list[PairResult],
    *,
    low: float,
    high: float,
    max_per_student: int,
) -> list[PairResult]:
    """Pilih pasangan yang diserahkan ke model.

    Hanya pasangan di antara `low` dan `high` yang ambigu. Kuota per siswa
    mencegah satu siswa dengan banyak kemiripan kecil menghabiskan seluruh
    anggaran panggilan model.
    """
    candidates = [pair for pair in pairs if low <= pair.skor <= high]
    candidates.sort(key=_pair_score, reverse=True)

    quota: dict[int, int] = {}
    selected: list[PairResult] = []

    for pair in candidates:
        if quota.get(pair.a, 0) >= max_per_student:
            continue
        if quota.get(pair.b, 0) >= max_per_student:
            continue
        quota[pair.a] = quota.get(pair.a, 0) + 1
        quota[pair.b] = quota.get(pair.b, 0) + 1
        selected.append(pair)

    return selected


def finalize(
    count: int, pairs: list[PairResult], *, low: float, high: float
) -> SimilarityReport:
    """Susun matriks akhir dan persentase tertinggi per siswa."""
    matrix = [[0.0] * count for _ in range(count)]

    for pair in pairs:
        matrix[pair.a][pair.b] = pair.skor
        matrix[pair.b][pair.a] = pair.skor

    highest = [0.0] * count
    partner: list[int | None] = [None] * count

    for index in range(count):
        best = 0.0
        best_partner: int | None = None
        for other in range(count):
            if other == index:
                continue
            if matrix[index][other] > best:
                best = matrix[index][other]
                best_partner = other
        highest[index] = round(best * 100, 2)
        partner[index] = best_partner

    return SimilarityReport(
        matriks=matrix, pasangan=pairs, tertinggi=highest, pasangan_tertinggi=partner
    )


def describe_similarity(persentase: float, *, low: float, high: float) -> str:
    """Keterangan singkat untuk laporan, memakai ambang yang sama."""
    if persentase >= high * 100:
        return "Kemiripan tinggi — perlu ditinjau pengajar"
    if persentase >= low * 100:
        return "Kemiripan sedang — perlu diperiksa"
    return "Kemiripan rendah"


def _word_spans(text: str) -> list[tuple[str, int, int]]:
    """Daftar (kata_kecil, awal, akhir) dengan posisi karakter di teks asli."""
    return [
        (match.group(0).lower(), match.start(), match.end())
        for match in _WORD_SPAN_RE.finditer(text)
    ]


def _content_words(text: str) -> set[str]:
    return {w for w in tokenize(text) if w not in _STOPWORDS and len(w) > 2}


def _sentence_paraphrase_spans(
    text_a: str,
    text_b: str,
    *,
    partner_index: int,
    partner_persentase: float,
) -> list[MatchedSpan]:
    """Tangkap kalimat parafrase ketika tidak ada kecocokan shingle persis."""
    b_sentences = [
        _content_words(m.group(0))
        for m in _SENTENCE_SPAN_RE.finditer(text_b)
        if m.group(0).strip()
    ]
    b_sentences = [words for words in b_sentences if len(words) >= 3]
    if not b_sentences:
        return []

    spans: list[MatchedSpan] = []
    for match in _SENTENCE_SPAN_RE.finditer(text_a):
        segment = match.group(0)
        if not segment.strip():
            continue
        words_a = _content_words(segment)
        if len(words_a) < 3:
            continue
        best_overlap = max(
            len(words_a & words_b) / len(words_a | words_b)
            for words_b in b_sentences
        )
        if best_overlap >= 0.35:
            lead = len(segment) - len(segment.lstrip())
            trail = len(segment) - len(segment.rstrip())
            spans.append(
                MatchedSpan(
                    start=match.start() + lead,
                    end=match.end() - trail,
                    partner_index=partner_index,
                    partner_persentase=partner_persentase,
                )
            )
    return spans


def find_matched_spans(
    texts: list[str],
    report: SimilarityReport,
    *,
    low: float,
    shingle_size: int = 5,
) -> list[list[MatchedSpan]]:
    """Temukan rentang teks yang terdeteksi mirip untuk setiap siswa.

    Setiap kata yang cocok dengan potongan kata (shingle) milik siswa lain
    diatribusikan ke siswa dengan skor kemiripan tertinggi. Bila pasangan
    memiliki skor >= `low` tetapi tidak punya shingle persis (parafrase),
    kalimat dengan irisan kosakata bermakna tinggi tetap ditandai.
    """
    span_shingle = max(3, min(shingle_size, 4))
    all_word_spans = [_word_spans(text) for text in texts]
    all_shingles = [
        shingles([w for w, _, _ in ws], span_shingle) for ws in all_word_spans
    ]

    result: list[list[MatchedSpan]] = []
    count = len(texts)

    for i in range(count):
        ws = all_word_spans[i]
        # Urutkan mitra dari kemiripan tertinggi agar atribusi paling kuat menang.
        partners = [
            (j, report.matriks[i][j])
            for j in range(count)
            if j != i and report.matriks[i][j] >= low
        ]
        partners.sort(key=lambda item: item[1], reverse=True)

        if not partners or not ws:
            result.append([])
            continue

        # Atribusi per indeks token: (partner_index, partner_persentase)
        claimed: dict[int, tuple[int, float]] = {}
        words_i = [w for w, _, _ in ws]

        for j, score in partners:
            pct = round(score * 100, 2)
            shingles_j = all_shingles[j]
            if not shingles_j:
                continue
            window_count = max(0, len(words_i) - span_shingle + 1)
            for idx in range(window_count):
                gram = " ".join(words_i[idx : idx + span_shingle])
                if gram in shingles_j:
                    for pos in range(idx, idx + span_shingle):
                        if pos not in claimed:
                            claimed[pos] = (j, pct)

        # Gabungkan token berdekatan dengan mitra yang sama menjadi satu rentang.
        spans: list[MatchedSpan] = []
        sorted_pos = sorted(claimed)
        for pos in sorted_pos:
            partner_idx, pct = claimed[pos]
            _, start, end = ws[pos]
            if (
                spans
                and spans[-1].partner_index == partner_idx
                and start - spans[-1].end <= 12
                and "\n\n" not in texts[i][spans[-1].end : start]
            ):
                prev = spans[-1]
                spans[-1] = MatchedSpan(
                    start=prev.start,
                    end=end,
                    partner_index=partner_idx,
                    partner_persentase=pct,
                )
            else:
                spans.append(
                    MatchedSpan(
                        start=start,
                        end=end,
                        partner_index=partner_idx,
                        partner_persentase=pct,
                    )
                )

        # Cadangan untuk parafrase murni (skor >= low tapi tidak ada shingle persis).
        if not spans:
            top_j, top_score = partners[0]
            spans = _sentence_paraphrase_spans(
                texts[i],
                texts[top_j],
                partner_index=top_j,
                partner_persentase=round(top_score * 100, 2),
            )

        result.append(spans)

    return result