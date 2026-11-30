"""Make source imports consistent when runners are executed directly."""
from pathlib import Path
import sys

source = str(Path(__file__).resolve().parent.parent / "src")
if source not in sys.path:
    sys.path.insert(0, source)
