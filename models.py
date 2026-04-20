from typing import Optional

from pydantic import BaseModel


class MapRequest(BaseModel):
    dry_run: bool = False


class BatchSummary(BaseModel):
    batch_id: str
    created_at: str
    product_count: int
    state: str
    vertex_job_state: Optional[str] = None


class BatchDetail(BaseModel):
    batch_id: str
    created_at: str
    updated_at: str
    state: str
    product_count: int
    product_ids: list[str]
    skipped_product_ids: list[str] = []
    local_input_path: Optional[str] = None
    local_results_path: Optional[str] = None
    gcs_input_uri: Optional[str] = None
    gcs_output_prefix: Optional[str] = None
    vertex_job_name: Optional[str] = None
    vertex_job_state: Optional[str] = None
    submit_time: Optional[str] = None
    complete_time: Optional[str] = None
    mapping_stats: Optional[dict] = None


class BatchList(BaseModel):
    batches: list[BatchSummary]


class CreateResponse(BaseModel):
    batches: list[BatchSummary]


class RetrieveResponse(BaseModel):
    batch_id: str
    rows: int
    path: str


class MapResponse(BaseModel):
    batch_id: str
    updated: int
    failed: int
    failed_product_ids: list[str] = []
    dry_run: bool = False
