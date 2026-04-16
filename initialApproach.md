Ready for review
Select text to add comments on the plan
Gemini Batch API for Garment Information Extraction
Context
We need to extract garment information (fit, fabric, neckline, etc.) from product images stored in Supabase, using Gemini's Batch Prediction API on Vertex AI. The single-inference code already works — this plan scales it to process all products via the batch API, with results written back to the garment_information column.

Key constraint discovered: The Batch API does not accept HTTP image URLs directly. We'll base64-encode images inline in the JSONL to avoid managing thousands of image files in GCS. Only the JSONL file itself and the output go through GCS.

File Structure
BatchAPI/
├── .env                  # Already exists — credentials and config
├── requirements.txt      # Dependencies
├── config.py             # Load .env, build credentials, init clients
├── prompt.py             # GARMENT_PROMPT template
├── generate_jsonl.py     # Fetch products, download images, build JSONL, upload to GCS
├── submit_batch.py       # Submit batch job, poll for completion
├── process_results.py    # Read output from GCS, parse responses, update Supabase
└── main.py               # Orchestrator
File-by-File Plan
1. requirements.txt
google-genai
google-cloud-storage
google-auth
supabase
python-dotenv
requests
Pillow
2. config.py — Auth & Client Initialization
Load .env via dotenv
Build service account credentials from GOOGLE_CLIENT_EMAIL, GOOGLE_PRIVATE_KEY, GOOGLE_PROJECT_ID
Handle escaped newlines in private key: .replace("\\n", "\n")
Initialize three clients as module-level singletons:
genai_client — genai.Client(vertexai=True, project=PROJECT_ID, location="us-central1", credentials=credentials)
storage_client — storage.Client(project=PROJECT_ID, credentials=credentials)
supabase_client — create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)
Export constants: GCS_BUCKET, GEMINI_MODEL, BATCH_GCS_PATH (hardcoded to garment-batch/ to keep batch files separate from existing vton-uploads/person)
3. prompt.py — Prompt Template
Contains the GARMENT_PROMPT string (from user's existing code) with {title} and {garment_type} placeholders
format_prompt(title, gender) → formats prompt with garment_type derived as f"{gender}'s {title}"
4. generate_jsonl.py — Build Batch Input
fetch_products():

Query Supabase: product table, columns id, all_image_urls, title, gender
Filter: .is_("garment_information", "null") — only unprocessed products (idempotent)
build_jsonl(products):

For each product:
Download first 5 images from all_image_urls via requests.get()
Resize to max 1024px (using PIL, matching existing code)
JPEG compress and base64-encode each image
Build JSONL line with the product's id in the top-level id field:
{
  "request": {
    "contents": [{
      "role": "user",
      "parts": [
        {"inlineData": {"data": "<base64>", "mimeType": "image/jpeg"}},
        {"inlineData": {"data": "<base64>", "mimeType": "image/jpeg"}},
        {"text": "<formatted prompt>"}
      ]
    }]
  }
}
Skip products where all image downloads fail
Use concurrent.futures.ThreadPoolExecutor(max_workers=10) for parallel image downloads (I/O-bound bottleneck)
Chunk products into groups of ~500 to keep each JSONL under ~500MB (5 images × ~100KB base64 each × 500 products ≈ 250MB)
upload_jsonl(jsonl_content, batch_index):

Upload to gs://{GCS_BUCKET}/garment-batch/input/batch_{batch_index}.jsonl
Return the GCS URI
Product ID correlation: We embed the product id as a prefix marker [PRODUCT_ID:<id>] in the text prompt. When parsing output, we extract it via regex from the echoed request. This is more robust than relying on line ordering.

5. submit_batch.py — Submit & Poll
submit_batch_job(input_uri):

job = genai_client.batches.create(
    model=GEMINI_MODEL,
    src=input_uri,
    config=CreateBatchJobConfig(
        dest=f"gs://{GCS_BUCKET}/garment-batch/output/"
    ),
)
wait_for_completion(job_name, poll_interval=60):

Poll genai_client.batches.get(name=job.name) every 60s
Log timestamp + state on each poll
Terminal states: JOB_STATE_SUCCEEDED, JOB_STATE_FAILED, JOB_STATE_CANCELLED, JOB_STATE_PARTIALLY_SUCCEEDED
Raise on failure, warn on partial success
6. process_results.py — Parse Output & Update Supabase
read_output(job):

List blobs in gs://{GCS_BUCKET}/garment-batch/output/ ending with .jsonl
Download and parse each line
parse_and_update(output_lines):

For each output line:
Extract product ID from the [PRODUCT_ID:<id>] marker in the echoed request text
Extract response text from response.candidates[0].content.parts[0].text
Skip lines with error status, log them
Update Supabase: product.update({"garment_information": response_text}).eq("id", product_id)
Track and report success/failure counts
7. main.py — Orchestrator
Step 1: Fetch unprocessed products from Supabase
Step 2: Chunk into groups of ~500
Step 3: For each chunk:
   a. Build JSONL (download images, base64 encode)
   b. Upload JSONL to GCS
   c. Submit batch job
   d. Poll until complete
   e. Parse results, update Supabase
Step 4: Print summary
Important Notes
Model compatibility: Current .env has GEMINI_MODEL=gemini-3.1-flash-image-preview. If this preview model isn't supported by batch API, we'll fall back to gemini-2.5-flash.
Inline base64 in Vertex AI batch: If Vertex AI batch doesn't support inlineData in JSONL (docs only show fileData examples), we have a fallback: upload images to GCS and use fileData.fileUri. The code structure stays the same — only generate_jsonl.py changes.
Idempotent: Re-running the pipeline skips already-processed products (filters on garment_information IS NULL).
Verification
Run with a small test: filter to 2-3 specific product IDs first
Check the generated JSONL file contents (download from GCS and inspect)
Verify batch job reaches JOB_STATE_SUCCEEDED
Check output JSONL for valid responses
Verify garment_information column is populated in Supabase
Add Comment