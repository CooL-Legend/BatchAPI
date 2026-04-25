import base64
import io
import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import cast
from urllib.parse import urlparse

import requests
from PIL import Image, ImageFile

ImageFile.LOAD_TRUNCATED_IMAGES = True

from config import supabase_client
from prompt import format_prompt
from storage.manifest import (
    batch_dir,
    new_batch_id,
    save_metadata,
    utcnow_iso,
)

logger = logging.getLogger(__name__)

MAX_IMAGES_PER_PRODUCT = 5
MAX_IMAGE_DIM = 1024
JPEG_QUALITY = 90
DOWNLOAD_TIMEOUT = 20
DOWNLOAD_WORKERS = 10
DEFAULT_CHUNK_SIZE = 50_000
SUPABASE_PAGE_SIZE = 1000
IMAGE_WIDTH_HINT = 1024
IMAGE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
}
NON_IMAGE_EXTS = (".m3u8", ".mp4", ".mov", ".webm", ".m4v", ".ts", ".mpd")


def _is_likely_image_url(url: str) -> bool:
    return not urlparse(url).path.lower().endswith(NON_IMAGE_EXTS)


def fetch_unprocessed_products(limit: int | None = None) -> list[dict]:
    all_rows: list[dict] = []
    offset = 0
    while True:
        page_size = SUPABASE_PAGE_SIZE
        if limit is not None:
            remaining = limit - len(all_rows)
            if remaining <= 0:
                break
            page_size = min(SUPABASE_PAGE_SIZE, remaining)
        resp = (
            supabase_client.table("products")
            .select("id, all_image_urls, title, product_type")
            .is_("garment_feature", "null")
            .range(offset, offset + page_size - 1)
            .execute()
        )
        page = cast(list[dict], resp.data or [])
        all_rows.extend(page)
        logger.info(
            f"Fetched page offset={offset} rows={len(page)} total={len(all_rows)}"
        )
        if len(page) < page_size:
            break
        offset += page_size
    return all_rows


def _download_and_encode_image(url: str) -> str | None:
    try:
        url = url.replace("{width}", str(IMAGE_WIDTH_HINT))
        resp = requests.get(url, timeout=DOWNLOAD_TIMEOUT, headers=IMAGE_HEADERS)
        resp.raise_for_status()
        img = Image.open(io.BytesIO(resp.content)).convert("RGB")
        if max(img.size) > MAX_IMAGE_DIM:
            img.thumbnail((MAX_IMAGE_DIM, MAX_IMAGE_DIM), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=JPEG_QUALITY)
        return base64.b64encode(buf.getvalue()).decode("utf-8")
    except Exception as e:
        logger.warning(f"Failed to download/encode image {url}: {e}")
        return None


def _parse_image_urls(raw) -> list[str]:
    if not raw:
        return []
    if isinstance(raw, list):
        urls = raw
    else:
        urls = [url.strip() for url in raw.split("|") if url.strip()]
    return [u for u in urls if _is_likely_image_url(u)]


def _process_product_images(image_urls) -> list[str]:
    urls = _parse_image_urls(image_urls)[:MAX_IMAGES_PER_PRODUCT]
    encoded = []
    for url in urls:
        b64 = _download_and_encode_image(url)
        if b64:
            encoded.append(b64)
    return encoded


def _build_request_line(product: dict, encoded_images: list[str]) -> str:
    parts = [
        {"inlineData": {"data": b64, "mimeType": "image/jpeg"}}
        for b64 in encoded_images
    ]
    prompt_text = (
        f"[PRODUCT_ID:{product['id']}]\n"
        + format_prompt(product.get("title", ""), product.get("product_type", ""))
    )
    parts.append({"text": prompt_text})

    line = {"request": {"contents": [{"role": "user", "parts": parts}]}}
    return json.dumps(line, ensure_ascii=False)


def _write_batch(chunk: list[dict]) -> dict:
    batch_id = new_batch_id()
    target_dir = batch_dir(batch_id)
    target_dir.mkdir(parents=True, exist_ok=True)
    input_path = target_dir / "input.jsonl"

    product_ids: list[str] = []
    skipped_ids: list[str] = []
    futures_to_product = {}

    with ThreadPoolExecutor(max_workers=DOWNLOAD_WORKERS) as executor:
        for product in chunk:
            fut = executor.submit(
                _process_product_images, product.get("all_image_urls", [])
            )
            futures_to_product[fut] = product

        with open(input_path, "w", encoding="utf-8") as f:
            for fut in as_completed(futures_to_product):
                product = futures_to_product[fut]
                pid = product["id"]
                try:
                    encoded = fut.result()
                except Exception as e:
                    logger.error(f"Error processing product {pid}: {e}")
                    skipped_ids.append(pid)
                    continue
                if not encoded:
                    logger.warning(f"No images for product {pid}, skipping")
                    skipped_ids.append(pid)
                    continue
                f.write(_build_request_line(product, encoded) + "\n")
                product_ids.append(pid)

    metadata = {
        "batch_id": batch_id,
        "created_at": utcnow_iso(),
        "updated_at": utcnow_iso(),
        "state": "created",
        "product_count": len(product_ids),
        "product_ids": product_ids,
        "skipped_product_ids": skipped_ids,
        "local_input_path": str(input_path),
        "local_results_path": None,
        "gcs_input_uri": None,
        "gcs_output_prefix": None,
        "vertex_job_name": None,
        "vertex_job_state": None,
        "submit_time": None,
        "complete_time": None,
        "mapping_stats": None,
    }
    save_metadata(metadata)
    logger.info(
        f"Created batch {batch_id}: {len(product_ids)} products, {len(skipped_ids)} skipped"
    )
    return metadata


def create_batches(limit: int | None = None) -> list[dict]:
    products = fetch_unprocessed_products(limit=limit)
    if not products:
        logger.info("No unprocessed products found")
        return []
    chunks = [
        products[i : i + DEFAULT_CHUNK_SIZE]
        for i in range(0, len(products), DEFAULT_CHUNK_SIZE)
    ]
    logger.info(f"Creating {len(chunks)} batch(es) of up to {DEFAULT_CHUNK_SIZE} products")
    return [_write_batch(chunk) for chunk in chunks]
