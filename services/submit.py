import logging
from pathlib import Path

from google.genai.types import CreateBatchJobConfig

from config import BATCH_GCS_BUCKET, BATCH_GCS_PATH, GEMINI_MODEL, genai_client, storage_client
from storage.manifest import load_metadata, save_metadata, utcnow_iso

logger = logging.getLogger(__name__)


class BatchStateError(Exception):
    pass


def _upload_to_gcs(local_path: Path, blob_path: str) -> str:
    bucket = storage_client.bucket(BATCH_GCS_BUCKET)
    blob = bucket.blob(blob_path)
    blob.upload_from_filename(str(local_path), content_type="application/jsonl")
    uri = f"gs://{BATCH_GCS_BUCKET}/{blob_path}"
    logger.info(f"Uploaded {local_path} to {uri}")
    return uri


def submit_batch(batch_id: str) -> dict:
    metadata = load_metadata(batch_id)
    if metadata["state"] != "created":
        raise BatchStateError(
            f"Batch {batch_id} is in state '{metadata['state']}', expected 'created'"
        )

    input_blob = f"{BATCH_GCS_PATH}/input/{batch_id}.jsonl"
    gcs_input_uri = _upload_to_gcs(Path(metadata["local_input_path"]), input_blob)
    gcs_output_prefix = f"gs://{BATCH_GCS_BUCKET}/{BATCH_GCS_PATH}/output/{batch_id}/"

    logger.info(
        f"Submitting batch {batch_id}: model={GEMINI_MODEL}, src={gcs_input_uri}"
    )
    job = genai_client.batches.create(
        model=GEMINI_MODEL,
        src=gcs_input_uri,
        config=CreateBatchJobConfig(dest=gcs_output_prefix),
    )
    logger.info(f"Vertex job created: {job.name}, state={job.state}")

    metadata.update(
        {
            "state": "submitted",
            "gcs_input_uri": gcs_input_uri,
            "gcs_output_prefix": gcs_output_prefix,
            "vertex_job_name": job.name,
            "vertex_job_state": str(job.state),
            "submit_time": utcnow_iso(),
        }
    )
    save_metadata(metadata)
    return metadata
