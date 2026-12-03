import sys
from pathlib import Path

# opspilot_api lives in extensions/rest_api/, outside src/ (the M2 freeze hashes src/ only), so make it importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
