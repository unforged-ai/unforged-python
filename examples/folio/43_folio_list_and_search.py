"""List a folder, find records by name, and search inside documents.

    UNFORGED_API_KEY=unf_... python 43_folio_list_and_search.py clients "notice period"
"""

import sys

from unforged import Unforged

folder, words = sys.argv[1:3]
folio = Unforged().folio

for record in folio.records.list(folder, recursive=True):
    print(f"{record.path}  {record.size} bytes  kept until {record.earliest_delete}")

for hit in folio.search(words.split()[0], folder=folder):
    print(f"name match: {hit.record.path}")

found = folio.search(f'"{words}"', content=True, folder=folder)
for hit in found:
    print(f"{hit.record.path} pages {hit.pages}")
    for snippet in hit.snippets or []:
        print(f"  p{snippet.page}: {snippet.marked()}")
if found.not_searchable:
    print(f"{found.not_searchable} records aren't searchable yet, so check again later")
