import os
from pathlib import Path

from dotenv import load_dotenv

APP_DIR = Path(__file__).resolve().parent
BASE_DIR = APP_DIR.parent  # backend/

load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR.parent / ".env")

DATA_DIR = Path(os.getenv("DATA_DIR", BASE_DIR / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

KB_DIR = BASE_DIR / "knowledge_base"
EVAL_DIR = BASE_DIR / "eval"
MODELS_YAML = APP_DIR / "models.yaml"
ESTIMATOR_WEIGHTS = APP_DIR / "core" / "estimator_weights.json"
STATIC_DIR = Path(os.getenv("STATIC_DIR", BASE_DIR / "static"))
DB_PATH = DATA_DIR / "neuroroute.db"

# How long (seconds) an interactive request will wait on a rate limit before falling back
INTERACTIVE_PATIENCE = float(os.getenv("INTERACTIVE_PATIENCE", "4"))
