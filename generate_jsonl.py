import base64
import io
import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from PIL import Image

from config import supabase_client, storage_client, GCS_BUCKET, BATCH_GCS_PATH
from prompt import format_prompt

logger = logging.getLogger(__name__)

MAX_IMAGES_PER_PRODUCT = 5
MAX_IMAGE_DIM = 1024
JPEG_QUALITY = 90
DOWNLOAD_TIMEOUT = 20
DOWNLOAD_WORKERS = 10
CHUNK_SIZE = 1000


def fetch_products():
    """Fetch products from Supabase that don't have garment_feature yet."""
    response = (
        supabase_client.table("products")
        .select("id, all_image_urls, title, gender")
        .is_("garment_feature", "null")
        .execute()
    )
    logger.info(f"Fetched {len(response.data)} unprocessed products")
    return response.data


def _download_and_encode_image(url: str) -> str | None:
    """Download an image URL, resize, and return base64-encoded JPEG string."""
    try:
        resp = requests.get(url, timeout=DOWNLOAD_TIMEOUT)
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
    """Parse all_image_urls which may be a pipe-delimited string or a list."""
    if not raw:
        return []
    if isinstance(raw, list):
        return raw
    return [url.strip() for url in raw.split("|") if url.strip()]


def _process_product_images(image_urls) -> list[str]:
    """Download and base64-encode up to MAX_IMAGES_PER_PRODUCT images for a product."""
    urls = _parse_image_urls(image_urls)[:MAX_IMAGES_PER_PRODUCT]
    encoded = []
    for url in urls:
        b64 = _download_and_encode_image(url)
        if b64:
            encoded.append(b64)
    return encoded


def build_jsonl_lines(products: list[dict]) -> list[str]:
    """Build JSONL lines for a list of products, downloading images in parallel."""
    lines = []
    skipped = 0

    # Prepare all image download tasks
    product_futures = {}
    with ThreadPoolExecutor(max_workers=DOWNLOAD_WORKERS) as executor:
        for product in products:
            future = executor.submit(
                _process_product_images, product.get("all_image_urls", [])
            )
            product_futures[future] = product

        for future in as_completed(product_futures):
            product = product_futures[future]
            try:
                encoded_images = future.result()
            except Exception as e:
                logger.error(f"Error processing product {product['id']}: {e}")
                skipped += 1
                continue

            if not encoded_images:
                logger.warning(f"No images for product {product['id']}, skipping")
                skipped += 1
                continue

            # Build parts: images first, then text prompt
            parts = []
            for b64_data in encoded_images:
                parts.append({
                    "inlineData": {
                        "data": b64_data,
                        "mimeType": "image/jpeg",
                    }
                })

            prompt_text = (
                f"[PRODUCT_ID:{product['id']}]\n"
                + format_prompt(product.get("title", ""), product.get("gender", ""))
            )
            parts.append({"text": prompt_text})

            line = {
                "request": {
                    "contents": [
                        {
                            "role": "user",
                            "parts": parts,
                        }
                    ]
                }
            }
            lines.append(json.dumps(line, ensure_ascii=False))

    logger.info(f"Built {len(lines)} JSONL lines, skipped {skipped} products")
    return lines


def upload_jsonl(jsonl_lines: list[str], batch_index: int = 0) -> str:
    """Upload JSONL content to GCS and return the gs:// URI."""
    content = "\n".join(jsonl_lines)
    blob_path = f"{BATCH_GCS_PATH}/input/batch_{batch_index}.jsonl"

    bucket = storage_client.bucket(GCS_BUCKET)
    blob = bucket.blob(blob_path)
    blob.upload_from_string(content, content_type="application/jsonl")

    gcs_uri = f"gs://{GCS_BUCKET}/{blob_path}"
    logger.info(f"Uploaded JSONL to {gcs_uri} ({len(jsonl_lines)} lines)")
    return gcs_uri


def chunk_products(products: list[dict], chunk_size: int = CHUNK_SIZE) -> list[list[dict]]:
    """Split products into chunks."""
    return [products[i : i + chunk_size] for i in range(0, len(products), chunk_size)]
