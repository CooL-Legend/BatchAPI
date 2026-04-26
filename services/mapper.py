import json
import logging
import re

from config import supabase_client
from services.submit import BatchStateError
from storage.manifest import load_metadata, save_metadata

logger = logging.getLogger(__name__)

PRODUCT_ID_PATTERN = re.compile(r"\[PRODUCT_ID:([^\]]+)\]")
DB_BATCH_SIZE = 1000


def _extract_product_id(row: dict) -> str | None:
    try:
        parts = row["request"]["contents"][0]["parts"]
        for part in parts:
            text = part.get("text") or ""
            match = PRODUCT_ID_PATTERN.search(text)
            if match:
                return match.group(1)
    except (KeyError, IndexError, TypeError):
        pass
    return None


def _extract_response_text(row: dict) -> str | None:
    try:
        return row["response"]["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, TypeError):
        return None


def map_to_supabase(batch_id: str, dry_run: bool = False) -> dict:
    metadata = load_metadata(batch_id)
    if metadata["state"] not in {"retrieved", "mapped"}:
        raise BatchStateError(
            f"Batch {batch_id} is in state '{metadata['state']}', expected 'retrieved'"
        )

    results_path = metadata.get("local_results_path")
    if not results_path:
        raise FileNotFoundError(f"Batch {batch_id} has no local results file")

    updated = 0
    failed_ids: list[str] = []
    unknown_failures = 0
    buffer: list[dict] = []

    def _flush() -> int:
        if not buffer:
            return 0
        try:
            supabase_client.table("products").upsert(
                buffer, on_conflict="id"
            ).execute()
            n = len(buffer)
            logger.info(f"Bulk upsert: {n} rows")
            buffer.clear()
            return n
        except Exception as e:
            logger.error(f"Supabase bulk upsert failed for {len(buffer)} rows: {e}")
            failed_ids.extend(row["id"] for row in buffer)
            buffer.clear()
            return 0

    with open(results_path, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line:
                continue
            row = json.loads(line)
            if row.get("status"):
                logger.warning(f"Row error: {row['status']}")
                unknown_failures += 1
                continue

            product_id = _extract_product_id(row)
            if not product_id:
                unknown_failures += 1
                continue
            text = _extract_response_text(row)
            if not text:
                failed_ids.append(product_id)
                continue

            if dry_run:
                updated += 1
                continue

            buffer.append({"id": product_id, "garment_feature": text})
            if len(buffer) >= DB_BATCH_SIZE:
                updated += _flush()

    if not dry_run:
        updated += _flush()

    stats = {
        "updated": updated,
        "failed": len(failed_ids) + unknown_failures,
        "failed_product_ids": failed_ids,
        "dry_run": dry_run,
    }
    if not dry_run:
        metadata["mapping_stats"] = stats
        metadata["state"] = "mapped"
        save_metadata(metadata)
    logger.info(
        f"Batch {batch_id}: updated={updated} failed={stats['failed']} dry_run={dry_run}"
    )
    return {"batch_id": batch_id, **stats}
