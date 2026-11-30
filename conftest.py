"""Pytest bootstrap: make the repo root importable so `lookup` resolves."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
