import os
import re
import textwrap
from pathlib import Path
from dotenv import load_dotenv
from google.oauth2 import service_account
from google import genai
from google.cloud import storage
from supabase import create_client

load_dotenv()

# --- Google Cloud credentials ---
GOOGLE_CLIENT_EMAIL = os.environ["GOOGLE_CLIENT_EMAIL"].strip('"').strip("'")
GOOGLE_PROJECT_ID = os.environ["GOOGLE_PROJECT_ID"].strip('"').strip("'")

# Clean the private key: strip non-base64 chars and re-wrap (matches original inference code)
_pk_raw = os.environ["GOOGLE_PRIVATE_KEY"].strip('"').strip("'").replace("\\n", "\n")
_pk_raw = _pk_raw.replace("-----BEGIN PRIVATE KEY-----", "").replace("-----END PRIVATE KEY-----", "")
_base64_chars = re.sub(r"[^A-Za-z0-9+/=]", "", _pk_raw)
_wrapped_key = "\n".join(textwrap.wrap(_base64_chars, 64))
GOOGLE_PRIVATE_KEY = f"-----BEGIN PRIVATE KEY-----\n{_wrapped_key}\n-----END PRIVATE KEY-----\n"

sa_info = {
    "type": "service_account",
    "project_id": GOOGLE_PROJECT_ID,
    "private_key": GOOGLE_PRIVATE_KEY,
    "client_email": GOOGLE_CLIENT_EMAIL,
    "token_uri": "https://oauth2.googleapis.com/token",
}

credentials = service_account.Credentials.from_service_account_info(sa_info)
credentials = credentials.with_scopes(["https://www.googleapis.com/auth/cloud-platform"])

# --- Clients ---
genai_client = genai.Client(
    vertexai=True,
    project=GOOGLE_PROJECT_ID,
    location="global",
    credentials=credentials,
)

storage_client = storage.Client(
    project=GOOGLE_PROJECT_ID,
    credentials=credentials,
)

SUPABASE_URL = os.environ["NEXT_PUBLIC_SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
supabase_client = create_client(SUPABASE_URL, SUPABASE_KEY)

# --- Constants ---
GCS_BUCKET = os.environ["GCS_BUCKET"]
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-pro").split("#")[0].strip()
BATCH_GCS_BUCKET = "refleckt-media"
BATCH_GCS_PATH = "batchAPI"
BATCHES_DIR = Path(__file__).parent / "batches"
BATCHES_DIR.mkdir(exist_ok=True)
