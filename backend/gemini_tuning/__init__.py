"""Command entry points for dataset preparation and managed tuning."""
from pathlib import Path
import sys

_engine = Path(__file__).resolve().parents[1] / "fruit_engine"
__path__ = [str(_engine / "gemini_tuning")]
if str(_engine) not in sys.path:
    sys.path.insert(0, str(_engine))
