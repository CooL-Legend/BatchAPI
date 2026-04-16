import json
import logging
import re

from config import storage_client, supabase_client, GCS_BUCKET, BATCH_GCS_PATH

logger = logging.getLogger(__name__)

PRODUCT_ID_PATTERN = re.compile(r"\[PRODUCT_ID:([^\]]+)\]")


def read_output_lines(job) -> list[dict]:
    """Read output JSONL lines from GCS after a batch job completes."""
    bucket = storage_client.bucket(GCS_BUCKET)
    output_prefix = f"{BATCH_GCS_PATH}/output/"

    blobs = list(bucket.list_blobs(prefix=output_prefix))
    prediction_blobs = [b for b in blobs if b.name.endswith(".jsonl")]

    if not prediction_blobs:
        logger.error(f"No output JSONL files found under gs://{GCS_BUCKET}/{output_prefix}")
        return []

    all_lines = []
    for blob in prediction_blobs:
        logger.info(f"Reading output: gs://{GCS_BUCKET}/{blob.name}")
        content = blob.download_as_text()
        for line in content.strip().split("\n"):
            if line.strip():
                all_lines.append(json.loads(line))

    logger.info(f"Read {len(all_lines)} output lines")
    return all_lines


def _extract_product_id(result: dict) -> str | None:
    """Extract product ID from the [PRODUCT_ID:xxx] marker in the echoed request."""
    try:
        parts = result["request"]["contents"][0]["parts"]
        for part in parts:
            text = part.get("text", "")
            match = PRODUCT_ID_PATTERN.search(text)
            if match:
                return match.group(1)
    except (KeyError, IndexError):
        pass
    return None


def _extract_response_text(result: dict) -> str | None:
    """Extract the generated text from the batch response."""
    try:
        return result["response"]["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, TypeError):
        return None


def parse_and_update(output_lines: list[dict]) -> dict[str, str]:
    """Parse batch output and update Supabase with garment information."""
    results = {}
    errors = 0

    for line in output_lines:
        # Check for request-level errors
        status = line.get("status", "")
        if status:
            logger.warning(f"Request error: {status}")
            errors += 1
            continue

        product_id = _extract_product_id(line)
        if not product_id:
            logger.warning("Could not extract product ID from output line, skipping")
            errors += 1
            continue

        response_text = _extract_response_text(line)
        if not response_text:
            logger.warning(f"No response text for product {product_id}, skipping")
            errors += 1
            continue

        # Update Supabase
        try:
            supabase_client.table("products").update(
                {"garment_feature": response_text}
            ).eq("id", product_id).execute()
            results[product_id] = response_text
        except Exception as e:
            logger.error(f"Failed to update Supabase for product {product_id}: {e}")
            errors += 1

    logger.info(f"Updated {len(results)} products, {errors} errors")
    return results


def process_batch_results(job) -> dict[str, str]:
    """Read output from GCS and update Supabase."""
    output_lines = read_output_lines(job)
    return parse_and_update(output_lines)
