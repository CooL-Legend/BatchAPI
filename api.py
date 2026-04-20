import logging
import sys

from fastapi import FastAPI, HTTPException

from models import (
    BatchDetail,
    BatchList,
    BatchSummary,
    CreateResponse,
    MapRequest,
    MapResponse,
    RetrieveResponse,
)
from services.create import create_batches
from services.mapper import map_to_supabase
from services.retrieve import retrieve_results
from services.status import refresh_all_statuses, refresh_status
from services.submit import BatchStateError, submit_batch
from storage.manifest import list_batches, load_metadata

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)

app = FastAPI(title="BatchAPI", description="Garment-feature batch pipeline", version="1.0")


def _to_summary(meta: dict) -> BatchSummary:
    return BatchSummary(
        batch_id=meta["batch_id"],
        created_at=meta["created_at"],
        product_count=meta["product_count"],
        state=meta["state"],
        vertex_job_state=meta.get("vertex_job_state"),
    )


@app.post("/batches", response_model=CreateResponse)
def post_batches():
    metadatas = create_batches()
    return CreateResponse(batches=[_to_summary(m) for m in metadatas])


@app.get("/batches", response_model=BatchList)
def get_batches():
    return BatchList(batches=[BatchSummary(**b) for b in list_batches()])


@app.get("/batches/status", response_model=BatchList)
def get_all_status():
    results = refresh_all_statuses()
    return BatchList(batches=[_to_summary(m) for m in results])


@app.get("/batches/{batch_id}", response_model=BatchDetail)
def get_batch(batch_id: str):
    try:
        return BatchDetail(**load_metadata(batch_id))
    except FileNotFoundError:
        raise HTTPException(404, f"Batch {batch_id} not found")


@app.post("/batches/{batch_id}/submit", response_model=BatchDetail)
def post_submit(batch_id: str):
    try:
        return BatchDetail(**submit_batch(batch_id))
    except FileNotFoundError:
        raise HTTPException(404, f"Batch {batch_id} not found")
    except BatchStateError as e:
        raise HTTPException(409, str(e))


@app.get("/batches/{batch_id}/status", response_model=BatchDetail)
def get_status(batch_id: str):
    try:
        return BatchDetail(**refresh_status(batch_id))
    except FileNotFoundError:
        raise HTTPException(404, f"Batch {batch_id} not found")


@app.post("/batches/{batch_id}/retrieve", response_model=RetrieveResponse)
def post_retrieve(batch_id: str):
    try:
        return RetrieveResponse(**retrieve_results(batch_id))
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    except BatchStateError as e:
        raise HTTPException(409, str(e))


@app.post("/batches/{batch_id}/map", response_model=MapResponse)
def post_map(batch_id: str, req: MapRequest):
    try:
        return MapResponse(**map_to_supabase(batch_id, dry_run=req.dry_run))
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    except BatchStateError as e:
        raise HTTPException(409, str(e))
