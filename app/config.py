import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", "/tmp/pdf_uploads"))
OUTPUT_DIR = Path(os.getenv("OUTPUT_DIR", "/tmp/pdf_outputs"))

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

APP_HOST = os.getenv("APP_HOST", "0.0.0.0")
APP_PORT = int(os.getenv("APP_PORT", "5000"))
APP_DEBUG = os.getenv("APP_DEBUG", "false").lower() == "true"
SECRET_KEY = os.getenv("SECRET_KEY", "change-me-in-production")

MAX_UPLOAD_SIZE_MB = int(os.getenv("MAX_UPLOAD_SIZE_MB", "100"))
MAX_UPLOAD_SIZE_BYTES = MAX_UPLOAD_SIZE_MB * 1024 * 1024

DEFAULT_TARGET_SIZE_MB = float(os.getenv("DEFAULT_TARGET_SIZE_MB", "5"))
MIN_TARGET_SIZE_MB = float(os.getenv("MIN_TARGET_SIZE_MB", "0.1"))
MAX_TARGET_SIZE_MB = float(os.getenv("MAX_TARGET_SIZE_MB", "50"))

DEFAULT_SPLIT_PAGES = int(os.getenv("DEFAULT_SPLIT_PAGES", "10"))
MIN_SPLIT_PAGES = int(os.getenv("MIN_SPLIT_PAGES", "1"))
MAX_SPLIT_PAGES = int(os.getenv("MAX_SPLIT_PAGES", "500"))
MAX_SUGGESTED_PARTS = int(os.getenv("MAX_SUGGESTED_PARTS", "3"))
MIN_SUGGESTED_PARTS = int(os.getenv("MIN_SUGGESTED_PARTS", "2"))

GS_DPI_START = int(os.getenv("GS_DPI_START", "150"))
GS_DPI_MIN = int(os.getenv("GS_DPI_MIN", "36"))
GS_DPI_STEP = int(os.getenv("GS_DPI_STEP", "10"))
GS_QUALITY_START = float(os.getenv("GS_QUALITY_START", "0.85"))
GS_QUALITY_MIN = float(os.getenv("GS_QUALITY_MIN", "0.3"))
GS_QUALITY_STEP = float(os.getenv("GS_QUALITY_STEP", "0.05"))
GS_TIMEOUT_SECONDS = int(os.getenv("GS_TIMEOUT_SECONDS", "90"))
MAX_COMPRESSION_ITERATIONS = int(os.getenv("MAX_COMPRESSION_ITERATIONS", "10"))
SPLIT_COMPRESSION_THRESHOLD = float(os.getenv("SPLIT_COMPRESSION_THRESHOLD", "5"))

FILE_RETENTION_MINUTES = int(os.getenv("FILE_RETENTION_MINUTES", "30"))
ALLOWED_EXTENSIONS = {".pdf"}

APP_TITLE = os.getenv("APP_TITLE", "Outil interne CACEM")
APP_DESCRIPTION = os.getenv(
    "APP_DESCRIPTION",
    "Outil interne à la CACEM — aucun fichier n'est conservé.",
)
