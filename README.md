# Gemini Batch API — Garment Information Extraction

Extract structured garment information (fit, fabric, neckline, sleeve, hem, etc.) from product images at scale using Google's Gemini Batch Prediction API on Vertex AI.

## How It Works

```
Supabase (products table)
        │
        ▼
┌─────────────────────┐
│  Fetch unprocessed   │  products where garment_feature IS NULL
│  products            │
└────────┬────────────┘
         │
         ▼
┌─────────────────────┐
│  Download images     │  first 5 from all_image_urls (pipe-delimited)
│  Base64 encode       │  resize to 1024px, JPEG compress
│  Build JSONL         │  inline images + formatted prompt per product
└────────┬────────────┘
         │
         ▼
┌─────────────────────┐
│  Upload JSONL to GCS │  gs://bucket/garment-batch/input/batch_0.jsonl
└────────┬────────────┘
         │
         ▼
┌─────────────────────┐
│  Submit Vertex AI    │  async batchPredictionJobs
│  Batch Job           │  polls every 60s until complete
└────────┬────────────┘
         │
         ▼
┌─────────────────────┐
│  Parse output JSONL  │  from gs://bucket/garment-batch/output/
│  Update Supabase     │  write garment_feature column
└─────────────────────┘
```

## Project Structure

```
├── config.py             # Loads .env, initializes Vertex AI / GCS / Supabase clients
├── prompt.py             # Garment analysis prompt template
├── generate_jsonl.py     # Fetches products, downloads images, builds batch JSONL
├── submit_batch.py       # Submits batch job, polls status, utility functions
├── process_results.py    # Parses output from GCS, updates Supabase
├── main.py               # Orchestrates the full pipeline
├── dashboard.py          # Streamlit dashboard for monitoring batch jobs
├── environment.yml       # Conda environment definition
├── requirements.txt      # Pip dependencies
└── .env                  # Credentials (not committed)
```

## Setup

### 1. Create conda environment

```bash
conda env create -f environment.yml
conda activate gemini-batch
```

### 2. Configure `.env`

Create a `.env` file with the following variables:

```env
# Google Cloud — Service Account
GOOGLE_CLIENT_EMAIL="your-sa@project.iam.gserviceaccount.com"
GOOGLE_PRIVATE_KEY="-----BEGIN PRIVATE KEY-----\n...\n-----END PRIVATE KEY-----\n"
GOOGLE_PROJECT_ID="your-gcp-project-id"

# Gemini
GEMINI_MODEL=gemini-2.5-flash

# Google Cloud Storage
GCS_BUCKET=your-gcs-bucket

# Supabase
NEXT_PUBLIC_SUPABASE_URL=https://your-project.supabase.co
SUPABASE_SERVICE_ROLE_KEY=your-service-role-key
```

### 3. Supabase table

The pipeline reads from and writes to a `products` table with these columns:

| Column | Type | Description |
|---|---|---|
| `id` | uuid | Primary key |
| `all_image_urls` | text | Pipe-delimited image URLs (`url1 \| url2 \| url3`) |
| `title` | text | Product title (e.g. "Slim Fit Cotton T-Shirt") |
| `gender` | text | Gender category (e.g. "Men", "Women") |
| `garment_feature` | text | Output — populated by this pipeline |

## Usage

### Run the batch pipeline

```bash
python main.py
```

This will:
1. Fetch all products where `garment_feature` is NULL
2. Download and encode their images
3. Upload a JSONL batch file to GCS
4. Submit an async batch prediction job to Vertex AI
5. Poll until completion
6. Parse results and update Supabase

The pipeline is **idempotent** — re-running skips already-processed products.

### Monitor with Streamlit dashboard

```bash
streamlit run dashboard.py
```

Features:
- View all batch jobs with color-coded status
- Inspect job details
- Cancel running jobs
- Preview results for completed jobs

### Utility functions

```python
from submit_batch import list_batch_jobs, get_batch_status, cancel_batch_job

# List all batch jobs
jobs = list_batch_jobs()

# Check status of a specific job
status = get_batch_status("projects/.../batchPredictionJobs/123")

# Cancel a running job
cancel_batch_job("projects/.../batchPredictionJobs/123")
```

## Configuration

| Variable | Default | Description |
|---|---|---|
| `MAX_IMAGES_PER_PRODUCT` | 5 | Max images to process per product |
| `MAX_IMAGE_DIM` | 1024 | Max image dimension (resized if larger) |
| `CHUNK_SIZE` | 1000 | Products per batch job |
| `DOWNLOAD_WORKERS` | 10 | Parallel image download threads |

These can be modified in `generate_jsonl.py`.
