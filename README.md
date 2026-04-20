# BatchAPI — Garment Information Extraction

A FastAPI service that extracts structured garment information (fit, fabric, neckline, sleeve, hem, etc.) from product images at scale using Google's Gemini Batch Prediction API on Vertex AI (`gemini-3.1-flash-lite`) and writes results back to Supabase.

The pipeline is split into **5 independent HTTP endpoints** backed by **local state**, so each stage can be driven, inspected, and retried on its own.

---

## Architecture

### High-level flow

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                            FastAPI service (api.py)                          │
│                                                                              │
│   POST /batches                 ──► services/create.py   (1) create           │
│   POST /batches/{id}/submit     ──► services/submit.py   (2) submit           │
│   GET  /batches/{id}/status     ──► services/status.py   (3) status           │
│   POST /batches/{id}/retrieve   ──► services/retrieve.py (4) retrieve         │
│   POST /batches/{id}/map        ──► services/mapper.py   (5) map              │
│                                                                              │
│                      storage/manifest.py  (file-locked state I/O)            │
└──────────────┬────────────────────────────────────────────┬──────────────────┘
               │                                            │
               ▼                                            ▼
   ┌────────────────────────────┐             ┌──────────────────────────────┐
   │  Local filesystem          │             │   External systems           │
   │  batches/                  │             │                              │
   │    manifest.json           │             │   Supabase — products table  │
   │    <batch_id>/             │             │   Vertex AI — batch jobs     │
   │      metadata.json         │             │   GCS — tryown-media bucket  │
   │      input.jsonl           │             │                              │
   │      results.jsonl         │             │                              │
   └────────────────────────────┘             └──────────────────────────────┘
```

### Detailed data flow

```
                        ┌───────────────────────────┐
                        │  Supabase `products`      │
                        │  garment_feature IS NULL  │
                        └─────────────┬─────────────┘
                                      │ (1) POST /batches
                                      ▼
        ┌──────────────────────────────────────────────────────────┐
        │  services/create.py                                      │
        │  • Pull products (respect limit)                         │
        │  • Download + resize + base64-encode up to 5 images      │
        │  • Chunk into batches of `chunk_size` (default 1000)     │
        │  • Write local batches/<batch_id>/input.jsonl            │
        │  • metadata.json  state = "created"                      │
        └─────────────┬────────────────────────────────────────────┘
                      │ (2) POST /batches/{id}/submit
                      ▼
        ┌──────────────────────────────────────────────────────────┐
        │  services/submit.py                                      │
        │  • Upload input.jsonl ─► gs://…/input/<batch_id>.jsonl   │
        │  • genai.batches.create(model=gemini-3.1-flash-lite,     │
        │                         src, dest=output/<batch_id>/)    │
        │  • metadata.json  state = "submitted"                    │
        │                    vertex_job_name, gcs URIs persisted   │
        └─────────────┬────────────────────────────────────────────┘
                      │ (Vertex AI runs the job asynchronously)
                      │ (3) GET /batches/{id}/status   (on demand)
                      ▼
        ┌──────────────────────────────────────────────────────────┐
        │  services/status.py                                      │
        │  • genai.batches.get(name=vertex_job_name)               │
        │  • Map Vertex state → local state                        │
        │      RUNNING/PENDING/QUEUED      → "running"             │
        │      SUCCEEDED                   → "succeeded"           │
        │      PARTIALLY_SUCCEEDED         → "partial"             │
        │      FAILED / CANCELLED          → "failed" / "cancelled"│
        └─────────────┬────────────────────────────────────────────┘
                      │ when state ∈ {"succeeded","partial"}
                      │ (4) POST /batches/{id}/retrieve
                      ▼
        ┌──────────────────────────────────────────────────────────┐
        │  services/retrieve.py                                    │
        │  • List *.jsonl under gs://…/output/<batch_id>/          │
        │  • Concatenate into batches/<batch_id>/results.jsonl     │
        │  • metadata.json  state = "retrieved"                    │
        └─────────────┬────────────────────────────────────────────┘
                      │ (5) POST /batches/{id}/map
                      ▼
        ┌──────────────────────────────────────────────────────────┐
        │  services/mapper.py                                      │
        │  • Read results.jsonl line by line                       │
        │  • Extract [PRODUCT_ID:<uuid>] marker from echoed request│
        │  • Extract response text from candidates[0]              │
        │  • Update Supabase: products.garment_feature             │
        │  • metadata.json  state = "mapped", mapping_stats filled │
        └──────────────────────────────────────────────────────────┘

State machine:
   created → submitted → running → succeeded / partial → retrieved → mapped
                                 ╲ failed / cancelled  (terminal)
```

---

## Project Structure

```
BatchAPI/
├── api.py                    FastAPI app — route handlers
├── main.py                   uvicorn launcher (python main.py)
├── config.py                 .env loading, Vertex/GCS/Supabase clients, paths
├── prompt.py                 Garment analysis prompt template
├── models.py                 Pydantic request/response schemas
├── dashboard.py              Streamlit dashboard for monitoring Vertex jobs
├── services/
│   ├── create.py             (1) Fetch products, build & write input.jsonl
│   ├── submit.py             (2) Upload to GCS + submit Vertex job
│   ├── status.py             (3) Refresh job state + job utilities
│   ├── retrieve.py           (4) Download results.jsonl from GCS
│   └── mapper.py             (5) Parse results → update Supabase
├── storage/
│   └── manifest.py           File-locked manifest & metadata I/O
├── batches/                  Local state (gitignored)
│   ├── manifest.json         Index of every batch
│   └── <batch_id>/
│       ├── metadata.json     Full per-batch state
│       ├── input.jsonl       Request payload (base64 images + prompt)
│       └── results.jsonl     Vertex AI output (after /retrieve)
├── requirements.txt
└── .env                      Credentials (not committed)
```

---

## Data Shapes

### `input.jsonl` — one line per product (Vertex AI Gemini batch format)

```json
{
  "request": {
    "contents": [
      {
        "role": "user",
        "parts": [
          {"inlineData": {"data": "<base64-jpeg>", "mimeType": "image/jpeg"}},
          {"inlineData": {"data": "<base64-jpeg>", "mimeType": "image/jpeg"}},
          {"text": "[PRODUCT_ID:uuid-here]\n<formatted garment prompt>"}
        ]
      }
    ]
  }
}
```

- Up to 5 images per product (resized to 1024px, JPEG q=90).
- `[PRODUCT_ID:<uuid>]` prefix is the correlation key — Vertex echoes the request back on output, so we recover `product_id` without relying on order.

### `results.jsonl` — Vertex AI output (one line per input row)

```json
{
  "request":  { "contents": [ /* echoed input */ ] },
  "response": {
    "candidates": [
      {"content": {"parts": [{"text": "GARMENT TYPE: crew-neck t-shirt\n..."}]}}
    ]
  },
  "status": ""
}
```

`status` is non-empty on per-row errors (quota, safety, etc.); those rows are skipped during mapping.

### `batches/manifest.json` — index of every batch

```json
{
  "version": 1,
  "updated_at": "2026-04-17T15:45:12Z",
  "batches": [
    {
      "batch_id": "batch_20260417T152301_a1b2c3",
      "created_at": "2026-04-17T15:23:01Z",
      "product_count": 1000,
      "state": "retrieved",
      "vertex_job_state": "JOB_STATE_SUCCEEDED"
    }
  ]
}
```

### `batches/<batch_id>/metadata.json` — full per-batch state

```json
{
  "batch_id": "batch_20260417T152301_a1b2c3",
  "created_at": "2026-04-17T15:23:01Z",
  "updated_at": "2026-04-17T15:45:12Z",
  "state": "running",
  "product_count": 1000,
  "product_ids": ["uuid-1", "uuid-2", "..."],
  "skipped_product_ids": ["uuid-x"],
  "local_input_path": "batches/batch_20260417T152301_a1b2c3/input.jsonl",
  "local_results_path": null,
  "gcs_input_uri": "gs://tryown-media/garment-batch/input/batch_20260417T152301_a1b2c3.jsonl",
  "gcs_output_prefix": "gs://tryown-media/garment-batch/output/batch_20260417T152301_a1b2c3/",
  "vertex_job_name": "projects/…/locations/us-central1/batchPredictionJobs/123",
  "vertex_job_state": "JOB_STATE_RUNNING",
  "submit_time": "2026-04-17T15:30:00Z",
  "complete_time": null,
  "mapping_stats": null
}
```

After `/map`: `mapping_stats = {"updated": 998, "failed": 2, "failed_product_ids": [...], "dry_run": false}`.

---

## API Reference

| Method | Path | Purpose | Body | Response |
|---|---|---|---|---|
| POST | `/batches` | Create new local batches from unprocessed products | `{"limit": int?, "chunk_size": 1000}` | `CreateResponse` |
| GET  | `/batches` | List everything in the manifest | — | `BatchList` |
| GET  | `/batches/status` | Refresh all non-terminal batches from Vertex AI | — | `BatchList` |
| GET  | `/batches/{batch_id}` | Full metadata for one batch | — | `BatchDetail` |
| POST | `/batches/{batch_id}/submit` | Upload to GCS + submit Vertex job | — | `BatchDetail` |
| GET  | `/batches/{batch_id}/status` | Refresh from Vertex AI | — | `BatchDetail` |
| POST | `/batches/{batch_id}/retrieve` | Download results JSONL to local disk | — | `RetrieveResponse` |
| POST | `/batches/{batch_id}/map` | Parse `results.jsonl` and update Supabase | `{"dry_run": false}` | `MapResponse` |

Error codes:
- `404` — unknown `batch_id`, or expected file missing on disk / GCS
- `409` — batch is in a state incompatible with the requested operation (e.g. `/map` before `/retrieve`)

Interactive docs: `http://localhost:8000/docs` (Swagger UI auto-generated by FastAPI).

---

## Setup

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

Or with conda:

```bash
conda env create -f environment.yml
conda activate gemini-batch
pip install fastapi "uvicorn[standard]" "pydantic>=2"
```

### 2. Configure `.env`

```env
# Google Cloud — Service Account
GOOGLE_CLIENT_EMAIL="your-sa@project.iam.gserviceaccount.com"
GOOGLE_PRIVATE_KEY="-----BEGIN PRIVATE KEY-----\n...\n-----END PRIVATE KEY-----\n"
GOOGLE_PROJECT_ID="your-gcp-project-id"

# Gemini
GEMINI_MODEL=gemini-3.1-flash-lite

# Google Cloud Storage
GCS_BUCKET=your-gcs-bucket

# Supabase
NEXT_PUBLIC_SUPABASE_URL=https://your-project.supabase.co
SUPABASE_SERVICE_ROLE_KEY=your-service-role-key
```

### 3. Supabase `products` table

| Column | Type | Description |
|---|---|---|
| `id` | uuid | Primary key |
| `all_image_urls` | text | Pipe-delimited image URLs (`url1 \| url2 \| url3`) |
| `title` | text | Product title |
| `gender` | text | Gender category |
| `garment_feature` | text | Output — populated by `/map` |

---

## Usage

### Start the server

```bash
python main.py
# or with autoreload:
RELOAD=true python main.py
```

Server listens on `0.0.0.0:8000` by default. Override with `HOST` / `PORT` env vars.

### End-to-end walkthrough

```bash
# 1) Create a couple of small batches from unprocessed products
curl -XPOST localhost:8000/batches \
  -H 'Content-Type: application/json' \
  -d '{"limit": 10, "chunk_size": 5}'

# 2) Submit one to Vertex AI
curl -XPOST localhost:8000/batches/batch_20260417T152301_a1b2c3/submit

# 3) Poll status (Vertex jobs typically take minutes to tens of minutes)
curl localhost:8000/batches/batch_20260417T152301_a1b2c3/status
# or refresh every non-terminal batch in one call:
curl localhost:8000/batches/status

# 4) Once state is "succeeded" or "partial", download the results
curl -XPOST localhost:8000/batches/batch_20260417T152301_a1b2c3/retrieve

# 5) Dry-run the Supabase mapping first to sanity-check counts
curl -XPOST localhost:8000/batches/batch_20260417T152301_a1b2c3/map \
  -H 'Content-Type: application/json' \
  -d '{"dry_run": true}'

# 6) Then commit it
curl -XPOST localhost:8000/batches/batch_20260417T152301_a1b2c3/map \
  -H 'Content-Type: application/json' \
  -d '{"dry_run": false}'
```

The pipeline is **idempotent** — `/batches` only picks up products where `garment_feature IS NULL`, so re-running skips what's already done. `/retrieve` and `/map` can be replayed safely (results file is overwritten; mapping re-updates the same rows).

### Streamlit dashboard (Vertex job inspection)

```bash
streamlit run dashboard.py
```

Lists every Vertex batch job (across all batch_ids), with color-coded status, detail panel, and a cancel button for running jobs.

---

## Configuration knobs

| Variable | Default | Location | Description |
|---|---|---|---|
| `MAX_IMAGES_PER_PRODUCT` | 5 | `services/create.py` | Max images per product |
| `MAX_IMAGE_DIM` | 1024 | `services/create.py` | Resize threshold |
| `JPEG_QUALITY` | 90 | `services/create.py` | JPEG encoding quality |
| `DOWNLOAD_WORKERS` | 10 | `services/create.py` | Parallel image download threads |
| `DEFAULT_CHUNK_SIZE` | 1000 | `services/create.py` | Products per batch (overridable per-request) |
| `GEMINI_MODEL` | `gemini-3.1-flash-lite` | `.env` | Model used for all batch jobs |
