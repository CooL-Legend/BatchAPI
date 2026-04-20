import fcntl
import json
import secrets
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from config import BATCHES_DIR

MANIFEST_PATH = BATCHES_DIR / "manifest.json"
SUMMARY_FIELDS = ("batch_id", "created_at", "product_count", "state", "vertex_job_state")


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_batch_id() -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    return f"batch_{ts}_{secrets.token_hex(3)}"


def batch_dir(batch_id: str) -> Path:
    return BATCHES_DIR / batch_id


def metadata_path(batch_id: str) -> Path:
    return batch_dir(batch_id) / "metadata.json"


@contextmanager
def _locked(path: Path, mode: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, mode) as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        try:
            yield f
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def load_manifest() -> dict:
    if not MANIFEST_PATH.exists():
        return {"version": 1, "updated_at": utcnow_iso(), "batches": []}
    with _locked(MANIFEST_PATH, "r") as f:
        return json.load(f)


def save_manifest(manifest: dict) -> None:
    manifest["updated_at"] = utcnow_iso()
    with _locked(MANIFEST_PATH, "w") as f:
        json.dump(manifest, f, indent=2)


def upsert_manifest_entry(metadata: dict) -> None:
    summary = {k: metadata.get(k) for k in SUMMARY_FIELDS}
    manifest = load_manifest()
    existing = next(
        (i for i, b in enumerate(manifest["batches"]) if b["batch_id"] == summary["batch_id"]),
        None,
    )
    if existing is None:
        manifest["batches"].append(summary)
    else:
        manifest["batches"][existing] = summary
    save_manifest(manifest)


def load_metadata(batch_id: str) -> dict:
    path = metadata_path(batch_id)
    if not path.exists():
        raise FileNotFoundError(f"Batch not found: {batch_id}")
    with _locked(path, "r") as f:
        return json.load(f)


def save_metadata(metadata: dict) -> None:
    metadata["updated_at"] = utcnow_iso()
    path = metadata_path(metadata["batch_id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    with _locked(path, "w") as f:
        json.dump(metadata, f, indent=2)
    upsert_manifest_entry(metadata)


def list_batches() -> list[dict]:
    return load_manifest()["batches"]


def remove_manifest_entry(batch_id: str) -> None:
    manifest = load_manifest()
    before = len(manifest["batches"])
    manifest["batches"] = [
        b for b in manifest["batches"] if b["batch_id"] != batch_id
    ]
    if len(manifest["batches"]) != before:
        save_manifest(manifest)
