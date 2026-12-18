"""Check every document in a folder against one person and write a CSV report (online or offline).

    python 33_folder_to_csv_report.py documents/ card.png report.csv
"""

import csv
import os
import sys

import unforged
from unforged import Unforged

folder, card, report = sys.argv[1:4]
client = Unforged()

with open(report, "w", newline="") as fh:
    out = csv.writer(fh)
    out.writerow(["file", "decision", "match_probability", "reasons"])
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if not os.path.isfile(path):
            continue
        try:
            r = client.nib.verify(path, references=[card], reference=name)
            best = r.best_match
            out.writerow([name, r.decision, best.match_probability if best else "", "; ".join(best.reasons) if best else ""])
        except unforged.CheckFailedError as e:
            out.writerow([name, "ERROR", "", e.detail])
print(f"wrote {report}")
