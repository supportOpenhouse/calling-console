"""Runtime config loaded from environment variables (see `.env.example`).

JWT_SECRET and DATABASE_URL are required — the app refuses to start without
them (see backend/app.py).
"""
from __future__ import annotations

import os

from dotenv import load_dotenv

# Load backend/.env explicitly so secrets resolve regardless of the working
# directory; a root .env is honoured too but never overrides real env values.
_BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(_BACKEND_DIR, ".env"))
load_dotenv()

# DB
DATABASE_URL = os.environ.get("DATABASE_URL", "")

# Auth
JWT_SECRET = os.environ.get("JWT_SECRET", "")
JWT_ALGORITHM = "HS256"
JWT_EXPIRY_HOURS = 24 * 7
GOOGLE_OAUTH_CLIENT_ID = os.environ.get("GOOGLE_OAUTH_CLIENT_ID", "")
# "1" enables POST /api/auth/dev (local development only).
DEV_LOGIN = os.environ.get("DEV_LOGIN", "")
ALLOWED_EMAIL_DOMAIN = os.environ.get("ALLOWED_EMAIL_DOMAIN", "openhouse.in")

# CORS
FRONTEND_ORIGIN = os.environ.get("FRONTEND_ORIGIN", "http://localhost:5173")

# Bolna
BOLNA_API_KEY = os.environ.get("BOLNA_API_KEY", "")
BOLNA_BASE_URL = os.environ.get("BOLNA_BASE_URL", "https://api.bolna.ai")

# S3-compatible recording storage
R2_BLOB_PHONE_CALLS_BUCKET = os.environ.get("R2_BLOB_PHONE_CALLS_BUCKET", "")  # https://<account>.r2.cloudflarestorage.com/<bucket>
R2_ACCESS_KEY_ID = os.environ.get("R2_ACCESS_KEY_ID", "")
R2_SECRET_ACCESS_KEY = os.environ.get("R2_SECRET_ACCESS_KEY", "")
R2_PHONE_CALLS_PUBLIC_URL = os.environ.get("R2_PHONE_CALLS_PUBLIC_URL", "")
R2_KEY_PREFIX = os.environ.get("R2_KEY_PREFIX", "")  # empty in production, dev/ locally

# Direct_Inventory integration
INGEST_TOKEN = os.environ.get("INGEST_TOKEN", "")
DI_AI_CALLS_URL = os.environ.get("DI_AI_CALLS_URL", "")
DI_AI_CALLS_TOKEN = os.environ.get("DI_AI_CALLS_TOKEN", "")

# Properties DB (master_societies), read-only: the daily society list knowledge base (services/kb_societies.py).
# Unset = no refresh.
PROPERTIES_DATABASE_URL = os.environ.get("PROPERTIES_DATABASE_URL", "")

# Demand CRM, read-only: per-CP call variables on the Demand CP dataset (services/cp_enrich.py). Unset = off.
DEMAND_CRM_DATABASE_URL = os.environ.get("DEMAND_CRM_DATABASE_URL", "")

# Interakt (WhatsApp)
INTERAKT_API_KEY = os.environ.get("INTERAKT_API_KEY", "")
INTERAKT_FROM = os.environ.get("INTERAKT_FROM", "")

# Misc
SYNC_ENABLED = os.environ.get("SYNC_ENABLED", "1")
LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")
