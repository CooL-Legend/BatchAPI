import logging

from config import genai_client
from storage.manifest import (
    list_batches,
    load_metadata,
    remove_manifest_entry,
    save_metadata,
    utcnow_iso,
)

logger = logging.getLogger(__name__)

STATE_MAP = {
    "JOB_STATE_QUEUED": "running",
    "JOB_STATE_PENDING": "running",
    "JOB_STATE_RUNNING": "running",
    "JOB_STATE_SUCCEEDED": "succeeded",
    "JOB_STATE_PARTIALLY_SUCCEEDED": "partial",
    "JOB_STATE_FAILED": "failed",
    "JOB_STATE_CANCELLED": "cancelled",
}

TERMINAL_LOCAL_STATES = {"retrieved", "mapped", "failed", "cancelled"}

TERMINAL_STATES = {
    "JOB_STATE_SUCCEEDED",
    "JOB_STATE_FAILED",
    "JOB_STATE_CANCELLED",
    "JOB_STATE_PARTIALLY_SUCCEEDED",
}


def list_batch_jobs() -> list:
    return list(genai_client.batches.list())


def get_batch_status(job_name: str) -> dict:
    job = genai_client.batches.get(name=job_name)
    return {
        "name": job.name,
        "state": str(job.state),
        "model": getattr(job, "model", None),
        "create_time": str(getattr(job, "create_time", "")),
        "update_time": str(getattr(job, "update_time", "")),
    }


def cancel_batch_job(job_name: str) -> None:
    genai_client.batches.cancel(name=job_name)
    logger.info(f"Cancelled job: {job_name}")


def _map_vertex_state(vertex_state: str, current: str) -> str:
    for key, mapped in STATE_MAP.items():
        if key in vertex_state:
            # Never walk back from a post-completion local state
            if current in {"retrieved", "mapped"} and mapped == "succeeded":
                return current
            return mapped
    return current


def refresh_status(batch_id: str) -> dict:
    metadata = load_metadata(batch_id)
    job_name = metadata.get("vertex_job_name")
    if not job_name:
        logger.info(f"Batch {batch_id} has no vertex job yet, skipping refresh")
        return metadata

    job = genai_client.batches.get(name=job_name)
    vertex_state = str(job.state)
    new_state = _map_vertex_state(vertex_state, metadata["state"])

    metadata["vertex_job_state"] = vertex_state
    if new_state != metadata["state"]:
        logger.info(
            f"Batch {batch_id}: {metadata['state']} -> {new_state} ({vertex_state})"
        )
        metadata["state"] = new_state
        if new_state in {"succeeded", "partial", "failed", "cancelled"} and not metadata.get("complete_time"):
            metadata["complete_time"] = utcnow_iso()
    save_metadata(metadata)
    return metadata


def refresh_all_statuses() -> list[dict]:
    refreshed = []
    for summary in list_batches():
        if summary["state"] in TERMINAL_LOCAL_STATES:
            refreshed.append(summary)
            continue
        try:
            metadata = refresh_status(summary["batch_id"])
            refreshed.append(metadata)
        except FileNotFoundError:
            logger.warning(f"Pruning stale manifest entry: {summary['batch_id']}")
            remove_manifest_entry(summary["batch_id"])
        except Exception as e:
            logger.error(f"Failed to refresh {summary['batch_id']}: {e}")
            refreshed.append(summary)
    return refreshed
