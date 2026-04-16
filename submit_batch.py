import logging
import time
from datetime import datetime

from google.genai.types import CreateBatchJobConfig

from config import genai_client, GEMINI_MODEL, GCS_BUCKET, BATCH_GCS_PATH

logger = logging.getLogger(__name__)

TERMINAL_STATES = {
    "JOB_STATE_SUCCEEDED",
    "JOB_STATE_FAILED",
    "JOB_STATE_CANCELLED",
    "JOB_STATE_PARTIALLY_SUCCEEDED",
}


def submit_batch_job(input_jsonl_uri: str) -> object:
    """Submit an async batch prediction job via Vertex AI."""
    dest_uri = f"gs://{GCS_BUCKET}/{BATCH_GCS_PATH}/output/"

    logger.info(f"Submitting batch job: model={GEMINI_MODEL}, src={input_jsonl_uri}, dest={dest_uri}")

    job = genai_client.batches.create(
        model=GEMINI_MODEL,
        src=input_jsonl_uri,
        config=CreateBatchJobConfig(dest=dest_uri),
    )

    logger.info(f"Batch job created: {job.name}, state: {job.state}")
    return job


def wait_for_completion(job, poll_interval: int = 60):
    """Poll the batch job until it reaches a terminal state."""
    logger.info(f"Polling job {job.name} every {poll_interval}s...")

    while str(job.state) not in TERMINAL_STATES and job.state not in TERMINAL_STATES:
        time.sleep(poll_interval)
        job = genai_client.batches.get(name=job.name)
        logger.info(f"[{datetime.now().isoformat()}] Job {job.name}: {job.state}")

    state = str(job.state)
    if "FAILED" in state:
        raise RuntimeError(f"Batch job failed: {job.name}, state={job.state}")
    if "CANCELLED" in state:
        raise RuntimeError(f"Batch job cancelled: {job.name}")
    if "PARTIALLY" in state:
        logger.warning(f"Batch job partially succeeded: {job.name}. Some requests may have failed.")

    logger.info(f"Batch job complete: {job.name}, state={job.state}")
    return job


def run_batch(input_jsonl_uri: str, poll_interval: int = 60):
    """Submit a batch job and wait for it to complete."""
    job = submit_batch_job(input_jsonl_uri)
    return wait_for_completion(job, poll_interval)


# --- Utility functions ---

def list_batch_jobs() -> list:
    """List all batch jobs."""
    jobs = list(genai_client.batches.list())
    logger.info(f"Found {len(jobs)} batch job(s)")
    return jobs


def get_batch_status(job_name: str) -> dict:
    """Get the current status of a batch job by name."""
    job = genai_client.batches.get(name=job_name)
    return {
        "name": job.name,
        "state": str(job.state),
        "model": getattr(job, "model", None),
        "create_time": str(getattr(job, "create_time", "")),
        "update_time": str(getattr(job, "update_time", "")),
    }


def cancel_batch_job(job_name: str):
    """Cancel a running batch job."""
    genai_client.batches.cancel(name=job_name)
    logger.info(f"Cancelled job: {job_name}")
