"""Locate read-only application resources independently of the working directory."""
from pathlib import Path
import sys

# In a checkout the resources sit beside src/. PyInstaller puts them in _internal.
RESOURCE_ROOT = Path(sys._MEIPASS) if hasattr(sys, "_MEIPASS") else Path(__file__).resolve().parents[1]
