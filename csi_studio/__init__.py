"""Recording and preprocessing only; no classifier or fall detector."""
import os
from pathlib import Path
# Keep generated font/cache files inside the project on Windows and the Pi.
os.environ.setdefault("MPLCONFIGDIR", str(Path(__file__).resolve().parent.parent / ".cache" / "matplotlib"))
__version__ = "0.1.0"
