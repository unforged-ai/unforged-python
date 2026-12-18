"""Check a document against reference files you pass with the check, without enrolling anyone.

Useful when the references live in your own system and you don't want us to keep them.

    python 02_reference_files_per_check.py application.pdf card.png passport.pdf
"""

import sys

from unforged import Unforged

document, *references = sys.argv[1:]

client = Unforged()
result = client.nib.verify(document, references=references)

print(result.decision)
for score in result.best_match.per_reference if result.best_match else []:
    print(f"  {score.ref}: {score.probability:.2f}")
