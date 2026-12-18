"""Find every signature in a batch of documents and save each as a PNG, offline.

    python 23_offline_extract_signatures.py ./unforged-nib out/ scans/*.pdf
"""

import sys

from unforged import Unforged

binary, out, *documents = sys.argv[1:]

client = Unforged(mode="offline", binary=binary)
for doc in client.nib.extract_signatures(documents, out):
    if doc.status != "ok":
        print(f"{doc.file}: {doc.status}")
        continue
    print(f"{doc.file}: {len(doc.signatures)} signatures over {doc.pages} pages")
    for s in doc.signatures:
        print(f"  page {s.page} {s.box} score {s.score:.2f} -> {s.crop}")
