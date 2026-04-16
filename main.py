import logging
import sys
import time

from generate_jsonl import fetch_products, chunk_products, build_jsonl_lines, upload_jsonl
from submit_batch import run_batch
from process_results import process_batch_results

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)

DELAY_BETWEEN_BATCHES = 10  # seconds between batch submissions to avoid 429


def main():
    # Step 1: Fetch unprocessed products from Supabase
    logger.info("Fetching unprocessed products from Supabase...")
    products = fetch_products()

    if not products:
        logger.info("No unprocessed products found. Nothing to do.")
        return

    logger.info(f"Found {len(products)} products to process")

    # Step 2: Chunk products into small batches (Gemini API is synchronous)
    chunks = chunk_products(products)
    logger.info(f"Split into {len(chunks)} batch(es) of ~50 products each")

    total_updated = 0

    # Step 3: Process each batch
    for i, chunk in enumerate(chunks):
        logger.info(f"--- Batch {i + 1}/{len(chunks)} ({len(chunk)} products) ---")

        # Build JSONL (downloads images, base64-encodes them)
        logger.info("Building JSONL (downloading and encoding images)...")
        jsonl_lines = build_jsonl_lines(chunk)

        if not jsonl_lines:
            logger.warning(f"Batch {i + 1}: No valid JSONL lines generated, skipping")
            continue

        # Upload JSONL to GCS
        jsonl_uri = upload_jsonl(jsonl_lines, batch_index=i)

        # Submit batch job and wait for completion
        logger.info("Submitting batch job...")
        job = run_batch(jsonl_uri)

        # Parse results and update Supabase
        logger.info("Processing results...")
        results = process_batch_results(job)

        total_updated += len(results)
        logger.info(f"Batch {i + 1} complete: {len(results)} products updated")

        # Delay between batches to avoid rate limits
        if i < len(chunks) - 1:
            logger.info(f"Waiting {DELAY_BETWEEN_BATCHES}s before next batch...")
            time.sleep(DELAY_BETWEEN_BATCHES)

    logger.info(f"=== All done. {total_updated} products updated total. ===")


if __name__ == "__main__":
    main()
