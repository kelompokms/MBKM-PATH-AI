"""Client OpenRouter Image API untuk ByteDance Seedream 5.0 Flash (2K) + Post-Processing.

Fitur:
- Payload 2K (`size: "2K"`, `aspect_ratio`, `response_format: "b64_json"`).
- Fallback otomatis bila respons berisi `url` (unduh via `requests` / `httpx`)
  maupun fallback ke `/chat/completions` (`modalities: ["image"]` + `image_config`)
  bila rute `/images/generations` belum aktif pada endpoint tertentu.
- Exponential Backoff Retry (maksimal 3 percobaan) untuk HTTP 429 & gangguan jaringan.
- Verifikasi integritas gambar menggunakan Pillow (`PIL`) sebelum disimpan dengan
  nama berkas unik berbasis timestamp + slug topik.
"""

from __future__ import annotations

import asyncio
import base64
import io
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import requests
from PIL import Image as PilImage

from educational_illustrator.config import IllustratorConfig

_RETRYABLE_STATUS = frozenset({408, 409, 425, 429, 500, 502, 503, 504})
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(text: str, fallback: str = "ilustrasi") -> str:
    slug = _SLUG_RE.sub("-", (text or "").lower()).strip("-")
    return slug[:60] or fallback


def _decode_b64(data_str: str) -> bytes:
    payload = data_str.split(",", 1)[1] if data_str.startswith("data:") else data_str
    return base64.b64decode(payload)


def _download_url_sync(url: str, timeout: float) -> bytes:
    """Unduh gambar dari URL memakai `requests` bila API mengembalikan URL."""
    resp = requests.get(url, timeout=timeout)
    resp.raise_for_status()
    return resp.content


def _extract_image_bytes_from_images_api(
    data: dict[str, Any], *, timeout: float
) -> bytes | None:
    items = data.get("data") or []
    if not items or not isinstance(items[0], dict):
        return None
    first = items[0]
    if first.get("b64_json"):
        return _decode_b64(str(first["b64_json"]))
    if first.get("url"):
        return _download_url_sync(str(first["url"]), timeout=timeout)
    return None


def _extract_image_bytes_from_chat_api(
    data: dict[str, Any], *, timeout: float
) -> bytes | None:
    choices = data.get("choices") or []
    if not choices or not isinstance(choices[0], dict):
        return None
    message = choices[0].get("message") or {}
    for item in message.get("images") or []:
        raw_url = None
        if isinstance(item, dict):
            raw_url = (item.get("image_url") or {}).get("url") or item.get("url")
        elif isinstance(item, str):
            raw_url = item
        if not raw_url:
            continue
        if raw_url.startswith("data:"):
            return _decode_b64(raw_url)
        if raw_url.startswith(("http://", "https://")):
            return _download_url_sync(raw_url, timeout=timeout)
    return None


def _verify_and_save_image(
    raw_bytes: bytes, *, output_dir: Path, topic_slug: str
) -> Path:
    """Verifikasi integritas gambar dengan Pillow lalu simpan sebagai PNG 2K."""
    if not raw_bytes:
        raise ValueError("Byte gambar kosong dari OpenRouter.")

    # Tahap 1: pastikan struktur biner gambar tidak korup.
    with PilImage.open(io.BytesIO(raw_bytes)) as probe:
        probe.verify()

    # Tahap 2: muat penuh & simpan ulang bersih.
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S_%f")[:19]
    filename = f"{stamp}_{_slugify(topic_slug)}.png"
    target = output_dir / filename

    with PilImage.open(io.BytesIO(raw_bytes)) as img:
        img.load()
        img.convert("RGB").save(target, format="PNG", optimize=True)

    return target


async def _post_with_retry(
    http: httpx.AsyncClient,
    url: str,
    *,
    headers: dict[str, str],
    payload: dict[str, Any],
    max_retries: int,
) -> httpx.Response:
    """Kirim POST dengan Exponential Backoff Retry (maks `max_retries` percobaan)."""
    last_exc: Exception | None = None
    attempts = max(1, max_retries)

    for attempt in range(1, attempts + 1):
        try:
            resp = await http.post(url, headers=headers, json=payload)
            if resp.status_code not in _RETRYABLE_STATUS:
                return resp
            last_exc = httpx.HTTPStatusError(
                f"HTTP {resp.status_code}: {resp.text[:200]}",
                request=resp.request,
                response=resp,
            )
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_exc = exc

        if attempt < attempts:
            backoff = min(2**attempt, 16)
            await asyncio.sleep(backoff)

    raise RuntimeError(
        f"Gagal memanggil OpenRouter setelah {attempts} percobaan: {last_exc}"
    ) from last_exc


async def render_illustration_bytes_async(
    *,
    visual_prompt: str,
    aspect_ratio: str = "16:9",
    config: IllustratorConfig,
    client: httpx.AsyncClient | None = None,
) -> bytes:
    """Render ilustrasi 2K lewat `bytedance-seed/seedream-5-0-flash` dan kembalikan bytes."""
    headers = {
        "Authorization": f"Bearer {config.api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": config.referer,
        "X-Title": config.title,
    }
    images_payload = {
        "model": config.image_model,
        "prompt": visual_prompt,
        "size": config.image_size,
        "aspect_ratio": aspect_ratio,
        "response_format": "b64_json",
    }

    owns_client = client is None
    http = client or httpx.AsyncClient(
        timeout=httpx.Timeout(config.request_timeout, connect=15.0)
    )
    try:
        resp = await _post_with_retry(
            http,
            f"{config.base_url}/images/generations",
            headers=headers,
            payload=images_payload,
            max_retries=config.max_retries,
        )

        raw_bytes: bytes | None = None
        if resp.status_code == 200:
            raw_bytes = await asyncio.to_thread(
                _extract_image_bytes_from_images_api,
                resp.json(),
                timeout=config.request_timeout,
            )

        # Fallback otomatis ke Chat Completions multimodal OpenRouter bila
        # `/images/generations` tidak tersedia (404/405) atau kosong.
        if raw_bytes is None and resp.status_code in {200, 400, 404, 405, 422}:
            chat_payload = {
                "model": config.image_model,
                "messages": [{"role": "user", "content": visual_prompt}],
                "modalities": ["image"],
                "image_config": {
                    "aspect_ratio": aspect_ratio,
                    "image_size": config.image_size,
                },
                "max_tokens": 8000,
                "temperature": 0.7,
            }
            chat_resp = await _post_with_retry(
                http,
                f"{config.base_url}/chat/completions",
                headers=headers,
                payload=chat_payload,
                max_retries=config.max_retries,
            )
            chat_resp.raise_for_status()
            raw_bytes = await asyncio.to_thread(
                _extract_image_bytes_from_chat_api,
                chat_resp.json(),
                timeout=config.request_timeout,
            )
        elif raw_bytes is None:
            resp.raise_for_status()

        if not raw_bytes:
            raise RuntimeError(
                "OpenRouter tidak mengembalikan data gambar (b64_json maupun url)."
            )
        return raw_bytes
    finally:
        if owns_client:
            await http.aclose()


async def render_illustration_async(
    *,
    visual_prompt: str,
    aspect_ratio: str = "16:9",
    topic_slug: str = "ilustrasi",
    config: IllustratorConfig,
    client: httpx.AsyncClient | None = None,
) -> Path:
    """Render gambar 2K, verifikasi dengan Pillow, lalu simpan ke `config.output_dir`."""
    raw_bytes = await render_illustration_bytes_async(
        visual_prompt=visual_prompt,
        aspect_ratio=aspect_ratio,
        config=config,
        client=client,
    )
    return await asyncio.to_thread(
        _verify_and_save_image,
        raw_bytes,
        output_dir=config.output_dir,
        topic_slug=topic_slug,
    )


def render_illustration(
    *,
    visual_prompt: str,
    aspect_ratio: str = "16:9",
    topic_slug: str = "ilustrasi",
    config: IllustratorConfig | None = None,
) -> Path:
    """Wrapper sinkron untuk `render_illustration_async`."""
    cfg = config or IllustratorConfig.from_env()
    return asyncio.run(
        render_illustration_async(
            visual_prompt=visual_prompt,
            aspect_ratio=aspect_ratio,
            topic_slug=topic_slug,
            config=cfg,
        )
    )
