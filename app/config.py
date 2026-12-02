"""Settings. Thresholds here decide statuses, not the model."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
# gemini-2.5-flash is closed to new API keys; 3.5 Flash is the current default.
MODEL = os.getenv("MODEL", "gemini-3.5-flash")
MODEL_FALLBACKS = ["gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-flash-latest"]

PARTS_BY_DEPTH = {"quick": 3, "standard": 5, "deep": 7}
PARTS_DEFAULT = 5

# Two numbers on the same unit are flagged when max/min is above this (1.25 = 25% apart).
CONFLICT_RATIO = float(os.getenv("CONFLICT_RATIO", "1.25"))
# Data older than this many years only counts as "Partly backed".
OLD_DATA_YEARS = int(os.getenv("OLD_DATA_YEARS", "3"))
# Searches for a part that comes back with no data or one origin: at most this many extra rounds.
MAX_RETRY = int(os.getenv("MAX_RETRY", "2"))
MAX_PARALLEL = int(os.getenv("MAX_PARALLEL", "4"))

# MOCK=1, or no API key, serves the sample run through the same pipeline code.
MOCK = os.getenv("MOCK", "0") == "1" or not GEMINI_API_KEY
MOCK_DELAY = float(os.getenv("MOCK_DELAY", "0.6"))

RUNS_DIR = ROOT / "runs"
RUNS_DIR.mkdir(exist_ok=True)
