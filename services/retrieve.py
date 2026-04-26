import logging
from urllib.parse import urlparse

from config import storage_client
from services.submit import BatchStateError
from storage.manifest import batch_dir, load_metadata, save_metadata

logger = logging.getLogger(__name__)

RETRIEVABLE_STATES = {"succeeded", "partial"}


def _bucket_and_prefix_from_uri(gcs_uri: str) -> tuple[str, str]:
    parsed = urlparse(gcs_uri)
    return parsed.netloc, parsed.path.lstrip("/")


def retrieve_results(batch_id: str) -> dict:
    metadata = load_metadata(batch_id)
    if metadata["state"] not in RETRIEVABLE_STATES:
        raise BatchStateError(
            f"Batch {batch_id} is in state '{metadata['state']}', "
            f"expected one of {sorted(RETRIEVABLE_STATES)}"
        )

    prefix_uri = metadata["gcs_output_prefix"]
    bucket_name, prefix = _bucket_and_prefix_from_uri(prefix_uri)
    bucket = storage_client.bucket(bucket_name)
    blobs = [b for b in bucket.list_blobs(prefix=prefix) if b.name.endswith(".jsonl")]
    if not blobs:
        raise FileNotFoundError(f"No output JSONL found under {prefix_uri}")

    results_path = batch_dir(batch_id) / "results.jsonl"
    rows = 0
    with open(results_path, "w", encoding="utf-8") as out:
        for blob in blobs:
            logger.info(f"Downloading gs://{bucket_name}/{blob.name}")
            content = blob.download_as_text()
            for line in content.strip().split("\n"):
                if line.strip():
                    out.write(line + "\n")
                    rows += 1

    metadata["local_results_path"] = str(results_path)
    metadata["state"] = "retrieved"
    save_metadata(metadata)
    logger.info(f"Wrote {rows} rows to {results_path}")
    return {"batch_id": batch_id, "rows": rows, "path": str(results_path)}
