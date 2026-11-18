#!/bin/bash
# rec LOGNAME COMMAND...: run COMMAND under bash, append the UTC time, the command and its output to LOGNAME.log
R=$(cd "$(dirname "$0")" && pwd)
log="$R/$1.log"; shift
{ echo "=== $(date -u +%Y-%m-%dT%H:%M:%S.%3NZ 2>/dev/null || date -u +%Y-%m-%dT%H:%M:%SZ) \$ $*"; } >> "$log"
out=$(bash -c "$*" 2>&1); rc=$?
printf '%s\n' "$out" >> "$log"; echo "--- exit $rc" >> "$log"
printf '%s\n--- exit %s\n' "$out" "$rc"
