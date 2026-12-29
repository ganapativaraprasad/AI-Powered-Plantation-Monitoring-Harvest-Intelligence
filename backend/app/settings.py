import os
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]


class Settings:
    def __init__(self):
        values = {**dotenv_values(ROOT / "backend/.env"), **os.environ}
        self.organization_timezone = values.get("ORGANIZATION_TIMEZONE", "Asia/Kolkata")
        self.environment = values.get("APP_ENV", "development")
        self.mongodb_uri = values.get("MONGODB_URI", "mongodb://127.0.0.1:27017")
        self.database = values.get("MONGODB_DATABASE", "plantation_intelligence")
        self.secret = values.get("JWT_SECRET_KEY", "")
        self.origins = tuple(value.strip().rstrip("/") for value in values.get(
            "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if value.strip())
        self.secure_cookie = self.environment != "development"
        self.access_minutes = 20
        self.refresh_days = 14
        self.max_upload = 20 * 1024 * 1024
        self.tree_provider = (values.get("TREE_COUNT_PROVIDER") or "gemini").strip().lower()
        self.tree_gemini_api_key = (values.get("TREE_COUNT_GEMINI_API_KEY") or "").strip()
        self.tree_gemini_verification_model = (values.get("TREE_COUNT_GEMINI_VERIFICATION_MODEL") or "").strip()
        self.tree_local_dir = (values.get("TREE_COUNT_LOCAL_DIR") or "").strip()
        self.tree_local_python = (values.get("TREE_COUNT_LOCAL_PYTHON") or "").strip()
