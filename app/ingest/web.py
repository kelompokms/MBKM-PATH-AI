"""Pencarian referensi dan gambar edukatif dari internet yang terverifikasi.

Seluruh tautan yang dikembalikan modul ini berasal dari API terbuka yang nyata
(Wikipedia Indonesia/Inggris dan Wikimedia Commons) dan diverifikasi status
aksesnya (HTTP 200) sebelum dipakai oleh model atau dicantumkan di keluaran.

Dengan begitu, AI tidak pernah mengarang tautan palsu (link halusinasi), dan
jika server sedang tidak memiliki akses internet atau penyedia lambat, modul
ini mengembalikan daftar kosong tanpa menggagalkan proses utama.
"""

from __future__ import annotations

import asyncio
import io
import re
from dataclasses import dataclass
from urllib.parse import quote

import httpx
from PIL import Image as PilImage

from app.core.config import settings
from app.observability.logger import get_logger

logger = get_logger(__name__)

_USER_AGENT = "PATH-AI/0.1 (Educational Assistant; https://ai.pathclass.app)"
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")
_MAX_IMAGE_BYTES = 8 * 1024 * 1024
_MIN_IMAGE_WIDTH = 300


@dataclass(frozen=True)
class WebSource:
    """Satu sumber teks dari internet yang sudah diverifikasi dapat diakses."""

    judul: str
    url: str
    ringkasan: str


@dataclass(frozen=True)
class WebImage:
    """Satu gambar edukatif dari internet yang sudah diunduh & divalidasi."""

    judul: str
    keterangan: str
    url: str
    image: bytes


def _clean_text(text: str) -> str:
    without_tags = _HTML_TAG_RE.sub(" ", text or "")
    return _SPACE_RE.sub(" ", without_tags).strip()


async def _verify_url(client: httpx.AsyncClient, url: str) -> bool:
    """Pastikan tautan benar-benar nyata dan dapat diakses (HTTP 2xx)."""
    if not url or not url.startswith(("https://", "http://")):
        return False
    try:
        resp = await client.head(url, follow_redirects=True)
        if 200 <= resp.status_code < 400:
            return True
        if resp.status_code == 405:
            resp_get = await client.get(
                url, headers={"Range": "bytes=0-0"}, follow_redirects=True
            )
            return 200 <= resp_get.status_code < 400
    except Exception:
        return False
    return False


async def _search_wikipedia(
    client: httpx.AsyncClient, query: str, *, lang: str, limit: int
) -> list[WebSource]:
    """Cari artikel di Wikipedia (`id` atau `en`) lalu ambil ringkasannya."""
    api_url = f"https://{lang}.wikipedia.org/w/api.php"
    try:
        resp = await client.get(
            api_url,
            params={
                "action": "query",
                "list": "search",
                "srsearch": query,
                "srlimit": limit,
                "utf8": 1,
                "format": "json",
            },
        )
        if resp.status_code != 200:
            return []
        hits = resp.json().get("query", {}).get("search", [])
    except Exception as exc:
        logger.debug("Pencarian Wikipedia gagal", lang=lang, error=str(exc)[:120])
        return []

    async def fetch_summary(hit: dict) -> WebSource | None:
        title = str(hit.get("title") or "").strip()
        if not title:
            return None
        encoded = quote(title.replace(" ", "_"), safe="")
        summary_url = f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{encoded}"
        try:
            s_resp = await client.get(summary_url, follow_redirects=True)
            if s_resp.status_code != 200:
                return None
            data = s_resp.json()
        except Exception:
            return None

        page_url = (
            data.get("content_urls", {}).get("desktop", {}).get("page")
            or f"https://{lang}.wikipedia.org/wiki/{encoded}"
        )
        extract = _clean_text(data.get("extract") or hit.get("snippet") or "")
        if not extract:
            return None

        if not await _verify_url(client, page_url):
            return None

        return WebSource(
            judul=f"{title} — Wikipedia ({lang.upper()})",
            url=page_url,
            ringkasan=extract[:1200],
        )

    fetched = await asyncio.gather(*(fetch_summary(h) for h in hits[:limit]))
    return [item for item in fetched if item is not None]


async def search_web(query: str, *, max_results: int | None = None) -> list[WebSource]:
    """Cari referensi nyata & terverifikasi dari internet (Wikipedia ID lalu EN)."""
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
        sources = await _search_wikipedia(client, bersih, lang="id", limit=limit)
        if len(sources) < limit:
            sisa = limit - len(sources)
            extra = await _search_wikipedia(client, bersih, lang="en", limit=sisa)
            seen_urls = {s.url for s in sources}
            for item in extra:
                if item.url not in seen_urls:
                    sources.append(item)
                    seen_urls.add(item.url)

    return sources[:limit]


def _validate_and_normalize_image(raw: bytes) -> bytes | None:
    """Pastikan byte benar-benar gambar valid beresolusi cukup dan siap cetak."""
    if not raw or len(raw) > _MAX_IMAGE_BYTES:
        return None
    try:
        with PilImage.open(io.BytesIO(raw)) as img:
            width, height = img.size
            if width < _MIN_IMAGE_WIDTH or height < 180:
                return None
            out = io.BytesIO()
            img.convert("RGB").save(out, format="JPEG", quality=88)
            return out.getvalue()
    except Exception:
        return None


async def search_web_image(
    query: str, *, judul: str = "", keterangan: str = ""
) -> WebImage | None:
    """Cari 1 gambar edukatif nyata dari Wikimedia Commons yang valid & dapat diakses."""
    if not settings.web_search_enabled:
        return None
    bersih = _clean_text(query)
    if len(bersih) < 3:
        return None

    timeout = httpx.Timeout(settings.web_search_timeout, connect=4.0)
    api_url = "https://commons.wikimedia.org/w/api.php"

    try:
        async with httpx.AsyncClient(
            headers={"User-Agent": _USER_AGENT}, timeout=timeout
        ) as client:
            resp = await client.get(
                api_url,
                params={
                    "action": "query",
                    "generator": "search",
                    "gsrnamespace": 6,  # File: namespace
                    "gsrsearch": f"{bersih} filetype:bitmap",
                    "gsrlimit": 5,
                    "prop": "imageinfo",
                    "iiprop": "url|mime|size",
                    "iiurlwidth": 1200,
                    "format": "json",
                },
            )
            if resp.status_code != 200:
                return None
            pages = resp.json().get("query", {}).get("pages", {})
            if not isinstance(pages, dict):
                return None

            for page in pages.values():
                infos = page.get("imageinfo") or []
                if not infos:
                    continue
                info = infos[0]
                mime = str(info.get("mime") or "").lower()
                if mime not in {"image/jpeg", "image/png", "image/webp"}:
                    continue
                img_url = info.get("thumburl") or info.get("url")
                page_url = info.get("descriptionurl") or img_url
                if not img_url or not page_url:
                    continue

                img_resp = await client.get(img_url, follow_redirects=True)
                if img_resp.status_code != 200:
                    continue

                normalized = await asyncio.to_thread(
                    _validate_and_normalize_image, img_resp.content
                )
                if not normalized:
                    continue

                raw_title = str(page.get("title") or "").removeprefix("File:")
                return WebImage(
                    judul=judul or raw_title,
                    keterangan=keterangan or f"Ilustrasi: {judul or raw_title}",
                    url=page_url,
                    image=normalized,
                )
    except Exception as exc:
        logger.debug("Pencarian gambar web gagal", query=bersih[:60], error=str(exc)[:120])

    return None


def format_web_sources_for_prompt(sources: list[WebSource]) -> str:
    """Format daftar sumber internet terverifikasi untuk disisipkan ke prompt LLM."""
    if not sources:
        return ""
    lines = [
        "--- AWAL SUMBER INTERNET TERVERIFIKASI ---",
        "Seluruh tautan di bawah ini nyata dan sudah diverifikasi dapat diakses.",
        "Jangan mengarang tautan lain di luar daftar ini.",
        "",
    ]
    for idx, src in enumerate(sources, start=1):
        lines.append(f"[{idx}] {src.judul}")
        lines.append(f"URL: {src.url}")
        lines.append(f"Ringkasan: {src.ringkasan}")
        lines.append("")
    lines.append("--- AKHIR SUMBER INTERNET TERVERIFIKASI ---")
    return "\n".join(lines)
