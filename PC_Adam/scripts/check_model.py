import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "fog-node"))
from plan import line_plan, baseline_rate, pieces_saved_per_min  # noqa: E402

for b in ["NORMAL", "RALENTI", "ATTENTION", "PANNE"]:
    st = {"A": "NORMAL", "B": b, "C": "NORMAL"}
    print(b, line_plan(120, st), baseline_rate(120, st), pieces_saved_per_min(120, st))