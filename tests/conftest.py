"""
Test config — makes the project root importable so ``import coord_parser``
works when pytest is invoked from anywhere.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
