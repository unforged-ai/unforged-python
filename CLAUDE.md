# Working in this repo

Unforged for Python (UNF-332, UNF-1144): one client for the Unforged API and the offline binaries
(`unforged-nib`, `unforged-loupe`). The platform repo's `CLAUDE.md` holds the full house rules;
these are the ones that apply here.

## No ticket, no work

- Every change has a Linear ticket (team `UNF`). Branches are `<kind>/UNF-<n>-slug`; commit
  subjects and PR titles carry the ID. Merge with `--no-ff`. `scripts/ticket-ids` enforces it
  (pre-push: `git config core.hooksPath .githooks`, and ci.yml's `ticket-ids` job).

## The SDK's own rules

- Standard library only, Python 3.9 and up.
- The same call works online and offline wherever it can; a call one mode can't make raises
  `NotSupportedError` saying what to do instead.
- Offline, the SDK never stores reference signatures (UNF-332), and the licence reaches a binary
  through its environment, never its command line.
- Keep in step with the Rust SDK (unforged-ai/unforged-rust).
- The README is customer-facing: what the customer does and sees, never our internals or vendors.

## Checks and releases

- `PYTHONPATH=src python3 -m unittest discover -s tests -t .`; set `UNFORGED_CONFORMANCE_DIR`
  to the platform repo's `conformance/` to play the shared scenarios too.
- A release: bump `src/unforged/_version.py`, give `CHANGELOG.md` a `## <version>` section, merge,
  then Run workflow on `release` with that version. It publishes to PyPI and tags `v<version>`.
