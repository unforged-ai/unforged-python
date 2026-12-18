"""See and change how long check history is kept and whether Nib learns from confirmed signatures.

    UNFORGED_API_KEY=unf_... python 64_history_and_learning_settings.py 30
"""

import sys

import unforged
from unforged import Unforged

days = int(sys.argv[1])
settings = Unforged().nib.settings

print(f"history kept: {settings.history().history_retention} days")
print(f"now kept: {settings.set_history(days).history_retention} days")

learning = settings.learning()
print(f"learning: {learning.reference_learning}, up to {learning.max_learned} per person")
try:
    settings.set_learning("confirmed_only", max_learned=10)
    print("learning from confirmed signatures is on")
except unforged.ConflictError as e:
    if e.code != "learning_terms_required":
        raise
    print("turning learning on needs the terms accepted in the dashboard first")
