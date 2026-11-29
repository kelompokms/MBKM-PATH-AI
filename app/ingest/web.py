"""Pencarian artikel jurnal ilmiah & web akademik terverifikasi untuk Deep Research.

Sengaja TIDAK memakai Wikipedia. Sumber utama berasal dari basis data jurnal
dan publikasi ilmiah terbuka yang nyata dan dapat diakses:
1. **OpenAlex API (`api.openalex.org`)** — >250 juta artikel jurnal peer-reviewed
   internasional & Indonesia (termasuk jurnal SINTA/Garuda ber-DOI) lengkap
   dengan abstrak, nama jurnal, penulis, tahun, dan tautan DOI/penerbit.
2. **Crossref API (`api.crossref.org`)** — registri resmi DOI jurnal ilmiah
   dengan metadata judul, jurnal, tahun, abstrak, dan tautan DOI nyata.
3. **DuckDuckGo Web Akademik + pembacaan halaman asli** — menyaring domain
   Wikipedia dan memprioritaskan repositori kampus (`.ac.id`, `.edu`), jurnal,
   dan artikel ilmiah, lalu mengekstrak isi bacaan bersihnya.
4. **Ekstraksi anotasi `url_citation` OpenRouter** — menyaring domain Wikipedia
   dan memverifikasi setiap tautan (HTTP 2xx) sebelum dipakai.
"""

from __future__ import annotations

import asyncio
import html
import io
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urlparse

import httpx
from PIL import Image as PilImage

from app.core.config import settings
from app.observability.logger import get_logger

logger = get_logger(__name__)

_USER_AGENT = (
    "PATH-AI/0.2 (Educational Journal Research; mailto:support@pathclass.app)"
)
_SCRIPT_STYLE_RE = re.compile(
    r"<(script|style|noscript|svg|nav|footer|header|aside)[^>]*>.*?</\1>",
    re.IGNORECASE | re.DOTALL,
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")
_DDG_LINK_RE = re.compile(
    r'<a[^>]+class="[^"]*result__a[^"]*"[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)
_DDG_SNIPPET_RE = re.compile(
    r'class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</(?:a|div|span)>',
    re.IGNORECASE | re.DOTALL,
)
_BLOCKED_HOSTS = (
    "wikipedia.org",
    "wikimedia.org",
    "wiktionary.org",
    "duckduckgo.com",
    "youtube.com",
    "youtu.be",
    "tiktok.com",
    "instagram.com",
    "facebook.com",
    "pinterest.com",
    "shutterstock.com",
    "gettyimages.com",
    "istockphoto.com",
    "alamy.com",
    "dreamstime.com",
    "123rf.com",
    "vecteezy.com",
)
_WORD_RE = re.compile(r"[a-zA-Z]{3,}")
_EN_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "from", "into", "that", "this", "showing",
        "clean", "modern", "style", "vector", "illustration", "educational",
        "textbook", "diagram", "background", "white", "bright", "soft", "light",
        "lighting", "high", "resolution", "detailed", "accurate", "clear",
        "view", "scene", "image", "picture", "visual", "scientific", "color",
        "colors", "palette", "studio", "flat", "isometric", "cutaway",
    }
)
_MAX_HTML_BYTES = 260_000
_MAX_PAGE_CHARS = 2_400
_MAX_IMAGE_BYTES = 8 * 1024 * 1024
_MIN_IMAGE_WIDTH = 500
_MIN_IMAGE_HEIGHT = 280


@dataclass(frozen=True)
class WebSource:
    """Satu sumber artikel jurnal/ilmiah yang sudah diverifikasi dapat diakses."""

    judul: str
    url: str
    ringkasan: str


@dataclass(frozen=True)
class WebImage:
    """Gambar cadangan terverifikasi (dipertahankan untuk kompatibilitas modul)."""

    judul: str
    keterangan: str
    url: str
    image: bytes


def _is_blocked_url(url: str) -> bool:
    host = urlparse(url).netloc.lower()
    return any(blocked in host for blocked in _BLOCKED_HOSTS)


def _clean_text(text: str) -> str:
    unescaped = html.unescape(text or "")
    without_tags = _HTML_TAG_RE.sub(" ", unescaped)
    return _SPACE_RE.sub(" ", without_tags).strip()


def _extract_readable_html(raw_html: str) -> str:
    cleaned = _SCRIPT_STYLE_RE.sub(" ", raw_html[:_MAX_HTML_BYTES])
    return _clean_text(cleaned)[:_MAX_PAGE_CHARS]


def _unwrap_ddg_url(href: str) -> str:
    raw = html.unescape(href.strip())
    if raw.startswith("//"):
        raw = "https:" + raw
    parsed = urlparse(raw)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        qs = parse_qs(parsed.query)
        target = (qs.get("uddg") or [""])[0]
        if target:
            return unquote(target)
    return raw


def _reconstruct_openalex_abstract(inverted_index: dict | None) -> str:
    """Susun ulang abstrak artikel OpenAlex dari format inverted index."""
    if not isinstance(inverted_index, dict) or not inverted_index:
        return ""
    pairs: list[tuple[int, str]] = []
    for word, positions in inverted_index.items():
        if not isinstance(positions, list):
            continue
        for pos in positions:
            if isinstance(pos, int):
                pairs.append((pos, str(word)))
    pairs.sort(key=lambda item: item[0])
    return " ".join(word for _, word in pairs)


async def verify_url(client: httpx.AsyncClient, url: str) -> bool:
    """Pastikan tautan nyata, bukan Wikipedia, dan dapat diakses (HTTP 2xx/3xx)."""
    if not url or not url.startswith(("https://", "http://")):
        return False
    if _is_blocked_url(url):
        return False
    try:
        resp = await client.head(url, follow_redirects=True)
        if 200 <= resp.status_code < 400:
            return True
        if resp.status_code in {403, 405}:
            resp_get = await client.get(
                url, headers={"Range": "bytes=0-1024"}, follow_redirects=True
            )
            return 200 <= resp_get.status_code < 400
    except Exception:
        return False
    return False


async def _fetch_page_text(client: httpx.AsyncClient, url: str) -> str | None:
    if not url.startswith(("https://", "http://")) or _is_blocked_url(url):
        return None
    try:
        resp = await client.get(url, follow_redirects=True)
        if resp.status_code != 200:
            return None
        content_type = resp.headers.get("content-type", "").lower()
        if "text/html" not in content_type and "text/plain" not in content_type:
            return None
        return _extract_readable_html(resp.text)
    except Exception:
        return None


async def _search_openalex(
    client: httpx.AsyncClient, query: str, *, limit: int
) -> list[WebSource]:
    """Cari artikel jurnal peer-reviewed melalui OpenAlex API."""
    try:
        resp = await client.get(
            "https://api.openalex.org/works",
            params={
                "search": query,
                "per-page": limit + 2,
                "filter": "type:article|review|book-chapter",
                "sort": "relevance_score:desc",
            },
        )
        if resp.status_code != 200:
            return []
        works = resp.json().get("results") or []
    except Exception as exc:
        logger.debug("Pencarian OpenAlex gagal", error=str(exc)[:120])
        return []

    async def build_one(work: dict) -> WebSource | None:
        title = _clean_text(str(work.get("display_name") or ""))
        if not title:
            return None

        primary = work.get("primary_location") or {}
        source_info = primary.get("source") or {}
        journal = _clean_text(str(source_info.get("display_name") or ""))
        year = work.get("publication_year")

        doi = str(work.get("doi") or "").strip()
        landing = str(primary.get("landing_page_url") or "").strip()
        oa_url = str((work.get("open_access") or {}).get("oa_url") or "").strip()
        url = oa_url or landing or doi
        if not url.startswith(("https://", "http://")) or _is_blocked_url(url):
            return None

        abstract = _reconstruct_openalex_abstract(work.get("abstract_inverted_index"))
        if not abstract:
            concepts = [
                str(c.get("display_name"))
                for c in (work.get("concepts") or [])[:5]
                if isinstance(c, dict) and c.get("display_name")
            ]
            if not concepts:
                return None
            abstract = f"Topik utama artikel: {', '.join(concepts)}."

        if not await verify_url(client, url):
            if doi and doi != url and await verify_url(client, doi):
                url = doi
            else:
                return None

        label_parts = [title]
        meta = " ".join(p for p in (journal, f"({year})" if year else "") if p)
        if meta:
            label_parts.append(meta)

        return WebSource(
            judul=" — ".join(label_parts),
            url=url,
            ringkasan=abstract[:_MAX_PAGE_CHARS],
        )

    fetched = await asyncio.gather(*(build_one(w) for w in works[: limit + 2]))
    return [src for src in fetched if src is not None][:limit]


async def _search_crossref(
    client: httpx.AsyncClient, query: str, *, limit: int
) -> list[WebSource]:
    """Cari artikel jurnal ilmiah & DOI resmi melalui Crossref API."""
    try:
        resp = await client.get(
            "https://api.crossref.org/works",
            params={
                "query": query,
                "rows": limit + 2,
                "filter": "type:journal-article",
                "select": "DOI,title,container-title,abstract,published,URL",
            },
        )
        if resp.status_code != 200:
            return []
        items = resp.json().get("message", {}).get("items") or []
    except Exception as exc:
        logger.debug("Pencarian Crossref gagal", error=str(exc)[:120])
        return []

    async def build_one(item: dict) -> WebSource | None:
        titles = item.get("title") or []
        title = _clean_text(str(titles[0])) if titles else ""
        if not title:
            return None

        doi = str(item.get("DOI") or "").strip()
        url = f"https://doi.org/{doi}" if doi else str(item.get("URL") or "").strip()
        if not url.startswith(("https://", "http://")) or _is_blocked_url(url):
            return None

        containers = item.get("container-title") or []
        journal = _clean_text(str(containers[0])) if containers else ""
        date_parts = (item.get("published") or {}).get("date-parts") or [[]]
        year = date_parts[0][0] if date_parts and date_parts[0] else ""

        abstract = _clean_text(str(item.get("abstract") or ""))
        if not abstract:
            abstract = f"Artikel jurnal ilmiah dari {journal or 'penerbit akademik'}."

        if not await verify_url(client, url):
            return None

        meta = " ".join(p for p in (journal, f"({year})" if year else "") if p)
        judul = f"{title} — {meta}" if meta else title
        return WebSource(judul=judul, url=url, ringkasan=abstract[:_MAX_PAGE_CHARS])

    fetched = await asyncio.gather(*(build_one(i) for i in items[: limit + 2]))
    return [src for src in fetched if src is not None][:limit]


async def _search_duckduckgo_academic(
    client: httpx.AsyncClient, query: str, *, limit: int
) -> list[WebSource]:
    """Cari artikel jurnal & repositori ilmiah lewat DuckDuckGo (tanpa Wikipedia)."""
    academic_query = f"{query} jurnal OR artikel ilmiah -site:wikipedia.org"
    try:
        resp = await client.post(
            "https://html.duckduckgo.com/html/",
            data={"q": academic_query, "kl": "id-id"},
            follow_redirects=True,
        )
        if resp.status_code != 200:
            return []
        body = resp.text
    except Exception as exc:
        logger.debug("Pencarian DuckDuckGo akademik gagal", error=str(exc)[:120])
        return []

    links = _DDG_LINK_RE.findall(body)
    snippets = _DDG_SNIPPET_RE.findall(body)
    candidates: list[tuple[str, str, str]] = []
    seen: set[str] = set()

    for idx, (raw_href, raw_title) in enumerate(links):
        url = _unwrap_ddg_url(raw_href)
        if (
            not url.startswith(("https://", "http://"))
            or url in seen
            or _is_blocked_url(url)
        ):
            continue
        seen.add(url)
        title = _clean_text(raw_title)
        snippet = _clean_text(snippets[idx]) if idx < len(snippets) else ""
        if title:
            candidates.append((title, url, snippet))
        if len(candidates) >= limit + 2:
            break

    async def enrich(item: tuple[str, str, str]) -> WebSource | None:
        title, url, snippet = item
        page_text = await _fetch_page_text(client, url)
        if page_text and len(page_text) >= 120:
            return WebSource(judul=title, url=url, ringkasan=page_text)
        if snippet and await verify_url(client, url):
            return WebSource(judul=title, url=url, ringkasan=snippet)
        return None

    fetched = await asyncio.gather(*(enrich(c) for c in candidates))
    return [src for src in fetched if src is not None][:limit]


async def search_web(query: str, *, max_results: int | None = None) -> list[WebSource]:
    """Cari artikel jurnal ilmiah nyata & terverifikasi (OpenAlex, Crossref, DDG)."""
    if not settings.web_search_enabled:
        return []
    bersih = _clean_text(query)
    if len(bersih) < 3:
        return []

    limit = max(1, max_results or settings.web_search_max_results)
    timeout = httpx.Timeout(settings.web_search_timeout, connect=4.0)

    async with httpx.AsyncClient(
        headers={"User-Agent": _USER_AGENT}, timeout=timeout
    ) as client:
        oa_task = _search_openalex(client, bersih, limit=limit)
        cr_task = _search_crossref(client, bersih, limit=max(2, limit // 2))
        ddg_task = _search_duckduckgo_academic(client, bersih, limit=max(2, limit // 2))
        oa_res, cr_res, ddg_res = await asyncio.gather(oa_task, cr_task, ddg_task)

        combined: list[WebSource] = []
        seen: set[str] = set()
        for src in (*oa_res, *cr_res, *ddg_res):
            if src.url not in seen and not _is_blocked_url(src.url):
                seen.add(src.url)
                combined.append(src)

    return combined[:limit]


async def search_web_multi(
    queries: list[str], *, max_total: int = 8
) -> list[WebSource]:
    """Jalankan beberapa kueri riset jurnal secara paralel (Deep Research)."""
    if not settings.web_search_enabled or not queries:
        return []

    unique_queries = list(
        dict.fromkeys(q.strip() for q in queries if q and q.strip())
    )[:5]
    per_query = max(
        2, (max_total + len(unique_queries) - 1) // max(1, len(unique_queries))
    )

    results = await asyncio.gather(
        *(search_web(q, max_results=per_query) for q in unique_queries),
        return_exceptions=True,
    )

    merged: list[WebSource] = []
    seen_urls: set[str] = set()
    for batch in results:
        if not isinstance(batch, list):
            continue
        for src in batch:
            if src.url not in seen_urls and not _is_blocked_url(src.url):
                seen_urls.add(src.url)
                merged.append(src)
                if len(merged) >= max_total:
                    return merged
    return merged


async def verify_and_filter_sources(sources: list[WebSource]) -> list[WebSource]:
    """Verifikasi daftar sumber agar hanya tautan jurnal/web aktif yang lolos."""
    eligible = [s for s in sources if not _is_blocked_url(s.url)]
    if not eligible:
        return []
    timeout = httpx.Timeout(settings.web_search_timeout, connect=4.0)
    async with httpx.AsyncClient(
        headers={"User-Agent": _USER_AGENT}, timeout=timeout
    ) as client:
        checks = await asyncio.gather(*(verify_url(client, s.url) for s in eligible))
    return [src for src, ok in zip(eligible, checks, strict=True) if ok]


def extract_openrouter_citations(raw: dict | None) -> list[WebSource]:
    """Ambil daftar `url_citation` nyata dari respons OpenRouter (non-Wikipedia)."""
    if not isinstance(raw, dict):
        return []
    choices = raw.get("choices") or []
    if not choices or not isinstance(choices[0], dict):
        return []
    message = choices[0].get("message") or {}
    annotations = message.get("annotations") or []

    sources: list[WebSource] = []
    seen: set[str] = set()
    for item in annotations:
        if not isinstance(item, dict):
            continue
        if item.get("type") != "url_citation":
            continue
        cit = item.get("url_citation") or {}
        url = str(cit.get("url") or "").strip()
        if (
            not url.startswith(("https://", "http://"))
            or url in seen
            or _is_blocked_url(url)
        ):
            continue
        seen.add(url)
        title = _clean_text(str(cit.get("title") or urlparse(url).netloc))
        content = _clean_text(str(cit.get("content") or ""))
        sources.append(WebSource(judul=title or url, url=url, ringkasan=content[:1200]))
    return sources


def _extract_image_keywords(text: str) -> list[str]:
    """Ambil kata kunci subjek nyata (buang kata gaya/stopword) untuk Openverse."""
    words = [
        w.lower()
        for w in _WORD_RE.findall(text or "")
        if w.lower() not in _EN_STOPWORDS
    ]
    return list(dict.fromkeys(words))[:6]


def _openverse_is_relevant(keywords: list[str], item: dict) -> bool:
    """Pastikan judul/tag gambar Openverse benar-benar cocok dengan subjek materi."""
    if not keywords:
        return False
    title = str(item.get("title") or "").lower()
    tags = " ".join(
        str(t.get("name") or "").lower()
        for t in (item.get("tags") or [])
        if isinstance(t, dict)
    )
    haystack = f"{title} {tags}"
    hits = sum(1 for kw in keywords if kw in haystack)
    needed = 2 if len(keywords) >= 2 else 1
    return hits >= needed


def _validate_and_normalize_image(raw: bytes) -> bytes | None:
    """Pastikan byte benar-benar gambar valid beresolusi cukup dan bebas korup."""
    if not raw or len(raw) > _MAX_IMAGE_BYTES:
        return None
    try:
        with PilImage.open(io.BytesIO(raw)) as img:
            width, height = img.size
            if width < _MIN_IMAGE_WIDTH or height < _MIN_IMAGE_HEIGHT:
                return None
            out = io.BytesIO()
            img.convert("RGB").save(out, format="JPEG", quality=90)
            return out.getvalue()
    except Exception:
        return None


async def search_web_image(
    query: str, *, judul: str = "", keterangan: str = ""
) -> WebImage | None:
    """Cari 1 gambar edukatif bebas hak cipta dari Openverse API (tanpa API key).

    Menyaring domain Wikipedia/Wikimedia serta situs stok ber-watermark, hanya
    menerima gambar yang judul/tag-nya relevan dengan kata kunci subjek dan
    beresolusi minimal 500×280 px. Mengembalikan `None` bila tidak ada yang
    cocok agar pipeline otomatis fallback ke Seedream 5.0 Flash 2K.
    """
    if not settings.web_search_enabled:
        return None

    keywords = _extract_image_keywords(query)
    if not keywords:
        return None
    base_q = " ".join(keywords[:4])
    candidate_queries = [f"{base_q} diagram", base_q]

    timeout = httpx.Timeout(settings.web_search_timeout, connect=4.0)
    try:
        async with httpx.AsyncClient(
            headers={"User-Agent": _USER_AGENT}, timeout=timeout
        ) as client:
            for search_q in candidate_queries:
                resp = await client.get(
                    "https://api.openverse.org/v1/images/",
                    params={
                        "q": search_q,
                        "page_size": 8,
                        "mature": "false",
                        "aspect_ratio": "wide,square",
                        "size": "medium,large",
                    },
                )
                if resp.status_code != 200:
                    continue
                results = resp.json().get("results") or []

                for item in results:
                    if not isinstance(item, dict):
                        continue
                    source_name = str(item.get("source") or "").lower()
                    if "wikimedia" in source_name or "wikipedia" in source_name:
                        continue

                    img_url = str(item.get("url") or "").strip()
                    landing_url = str(
                        item.get("foreign_landing_url") or img_url
                    ).strip()
                    if (
                        not img_url.startswith(("https://", "http://"))
                        or _is_blocked_url(img_url)
                        or _is_blocked_url(landing_url)
                    ):
                        continue
                    if img_url.lower().endswith(".svg"):
                        continue
                    if not _openverse_is_relevant(keywords, item):
                        continue

                    img_resp = await client.get(img_url, follow_redirects=True)
                    if img_resp.status_code != 200:
                        continue
                    normalized = await asyncio.to_thread(
                        _validate_and_normalize_image, img_resp.content
                    )
                    if not normalized:
                        continue

                    raw_title = _clean_text(str(item.get("title") or ""))
                    return WebImage(
                        judul=judul or raw_title or base_q,
                        keterangan=keterangan or f"Ilustrasi: {judul or raw_title}",
                        url=landing_url,
                        image=normalized,
                    )
    except Exception as exc:
        logger.debug("Pencarian gambar Openverse gagal", error=str(exc)[:120])

    return None


def format_web_sources_for_prompt(
    sources: list[WebSource], *, synthesis: str = ""
) -> str:
    """Format hasil Deep Research artikel jurnal + tautan terverifikasi untuk prompt LLM."""
    if not sources and not synthesis:
        return ""
    lines = [
        "--- AWAL HASIL DEEP RESEARCH ARTIKEL JURNAL & ILMIAH TERVERIFIKASI ---",
        "Seluruh sumber di bawah ini adalah artikel jurnal/ilmiah nyata yang sudah "
        "diverifikasi dapat diakses (bukan Wikipedia).",
        "Gunakan temuan, data, dan contoh konkretnya untuk memperkaya materi.",
        "DILARANG mengarang tautan URL lain di luar daftar ini.",
        "",
    ]
    if synthesis.strip():
        lines.append("RANGKUMAN TEMUAN RISET JURNAL:")
        lines.append(synthesis.strip())
        lines.append("")
    for idx, src in enumerate(sources, start=1):
        lines.append(f"[{idx}] {src.judul}")
        lines.append(f"URL: {src.url}")
        if src.ringkasan:
            lines.append(f"Abstrak/Isi: {src.ringkasan}")
        lines.append("")
    lines.append("--- AKHIR HASIL DEEP RESEARCH ARTIKEL JURNAL & ILMIAH TERVERIFIKASI ---")
    return "\n".join(lines)
