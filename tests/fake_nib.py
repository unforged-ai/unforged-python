#!/usr/bin/env python3
import json
import os
import sys

argv = sys.argv[1:]
if os.environ.get("FAKE_NIB_LOG"):
    with open(os.environ["FAKE_NIB_LOG"], "a") as fh:
        fh.write(json.dumps(argv) + "\n")
    with open(os.environ["FAKE_NIB_LOG"] + ".licence", "w") as fh:
        fh.write(os.environ.get("UNFORGED_LICENSE", ""))
if os.environ.get("FAKE_NIB_STAT"):
    perms = {
        a: [os.stat(os.path.dirname(a)).st_mode & 0o777, os.stat(a).st_mode & 0o777]
        for a in argv if os.path.isfile(a)
    }
    with open(os.environ["FAKE_NIB_LOG"] + ".stat", "w") as fh:
        json.dump(perms, fh)
code = int(os.environ.get("FAKE_NIB_EXIT", "0"))
messages = {
    1: "error: reading q.png: No such file or directory",
    3: "No valid licence. Set UNFORGED_LICENSE or pass --license-file.",
    4: "Your licence doesn't include this command.",
}
if code:
    print(messages.get(code, "usage"), file=sys.stderr)
    sys.exit(code)
if "--license-file" in argv:
    i = argv.index("--license-file")
    del argv[i : i + 2]
cmd = argv[0]
if cmd == "licence":
    print(json.dumps({
        "id": "lic_01E2E", "kind": "trial", "issued_to": "Test Customer Ltd", "issued_by": "Unforged",
        "valid_from": "2026-10-01", "valid_until": "2027-09-30", "works_until": "2027-10-01",
        "includes": ["verify", "extract"], "state": "trial",
    }))
    print("Your trial ends on 30 Sep 2027.", file=sys.stderr)
elif cmd == "verify":
    refs = [argv[i + 1] for i, a in enumerate(argv) if a == "--ref"]
    crops = argv[argv.index("--save-crops") + 1] if "--save-crops" in argv else None
    sig = {
        "index": 0, "page": 1, "box": [10, 20, 300, 90], "match_probability": 0.91,
        "band": [0.86, 0.95], "per_reference": [0.9 - i / 100 for i in range(len(refs))],
        "flags": [], "decision": "APPROVE", "reasons": ["matches the references"],
        "best_match": True, "quality": {"ok": True, "issues": []},
    }
    if crops:
        os.makedirs(crops, exist_ok=True)
        sig["crop"] = os.path.join(crops, "q-1.png")
        open(sig["crop"], "wb").write(b"\x89PNG")
    out = {
        "model": "nib-2.5", "trial": True, "decision": "APPROVE", "input_type": "signature_image",
        "pages": 1, "notes": [], "signatures": [sig],
        "references": [{"file": r, "page": 1, "box": [0, 0, 400, 120]} for r in refs],
        "policy": "assist@1", "licensed_to": "Test Customer Ltd",
    }
    print(json.dumps(out, indent=2))
elif cmd == "extract-signature":
    out = argv[argv.index("--out") + 1]
    files = argv[1 : argv.index("--out")]
    os.makedirs(out, exist_ok=True)
    manifest = []
    for f in files:
        crop = os.path.splitext(os.path.basename(f))[0] + "-p1-1.png"
        open(os.path.join(out, crop), "wb").write(b"\x89PNG")
        manifest.append({
            "file": f, "input_type": "scan", "pages": 1, "status": "ok", "notes": [],
            "trial": True, "licensed_to": "Test Customer Ltd",
            "signatures": [{"page": 1, "box": [5, 6, 7, 8], "score": 0.97, "crop": crop}],
        })
    json.dump(manifest, open(os.path.join(out, "manifest.json"), "w"))
    print(f"wrote {len(files)} crops", file=sys.stderr)
else:
    sys.exit(2)
