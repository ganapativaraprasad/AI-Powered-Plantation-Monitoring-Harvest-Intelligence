"""Compatibility launcher for the Streamlit workbench."""
from pathlib import Path
import runpy
import sys

engine = Path(__file__).resolve().parent / "backend" / "fruit_engine"
sys.path.insert(0, str(engine))
runpy.run_path(str(engine / "app.py"), run_name="__main__")
