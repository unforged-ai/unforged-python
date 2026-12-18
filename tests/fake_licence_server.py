"""A stand-in licence server: a shell script that answers like ``unforged-licence-server`` and
writes down what it was given."""

import os

SCRIPT = """#!/bin/sh
printf '%s\\n' "$@" > '{log}/args'
printf '%s' "$UNFORGED_LICENSE" > '{log}/licence-env'
printf '%s|%s|%s' "$UNFORGED_SERVER_PASS" "$UNFORGED_MAIN_LICENSE" "$UNFORGED_STATE_DIR" > '{log}/setup-env'
out=''; prev=''
for a in "$@"; do [ "$prev" = --out ] && out="$a"; prev="$a"; done
if [ -n "$out" ]; then echo token > "$out"; dirname "$out" > '{log}/out-dir'; ls -ld "$(dirname "$out")" > '{log}/out-perms'; fi
{body}
"""

ISSUE_AND_LIST = """case "$1" in
issue) cat <<'EOF'
{"id":"sll_9","for":"Leeds branch","includes":["verify","extract"],"valid_from":"2000-01-01","valid_until":"9999-01-07","file":"x","licence":"stand.in.licence"}
EOF
;;
list) echo '[{"id":"sll_9","for":"Leeds branch","includes":["verify"],"valid_from":"2000-01-01","valid_until":"9999-01-07"}]';;
esac"""


def write_server(folder: str, body: str) -> str:
    path = os.path.join(folder, "bin")
    with open(path, "w") as fh:
        fh.write(SCRIPT.replace("{log}", folder).replace("{body}", body))
    os.chmod(path, 0o755)
    return path


def answer(text: str) -> str:
    return f"cat <<'EOF'\n{text}\nEOF"
