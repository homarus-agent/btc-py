#!/usr/bin/env bash
#
# run_lines.sh
#
# Reads each line from a text file and passes it to a program via stdin,
# along with any fixed arguments.
#
# Usage:
#   ./run_lines.sh <input_file> <program> [argument...]
#
# Example:
#   ./run_lines.sh input.txt ./myprogram --verbose
#
# This runs, for every line in input.txt:
#   echo "<line>" | ./myprogram --verbose
#
# A line that fails does not stop the run: every failure is reported on stderr
# and the script exits non-zero once all lines have been processed.

# Exit if a command fails, on unset variables, or on pipe errors
set -euo pipefail

# We need an input file and a program; everything after them is forwarded
if [ "$#" -lt 2 ]; then
    echo "Usage: $0 <input_file> <program> [argument...]" >&2
    exit 1
fi

INPUT_FILE="$1"
PROGRAM="$2"
shift 2
ARGS=("$@")

# Make sure the input file exists and is readable
if [ ! -r "$INPUT_FILE" ]; then
    echo "Error: cannot read file '$INPUT_FILE'" >&2
    exit 1
fi

# Read the file line by line.
#   IFS=      -> preserves leading/trailing whitespace
#   -r        -> prevents backslash interpretation
#   || [ -n ] -> also handles a last line with no trailing newline
#   < /dev/null on the program's stdin is NOT used; instead we pipe the line in,
#   and the file itself is read on file descriptor 3 so the program can't
#   accidentally consume the rest of the file.
line=""
line_no=0
failures=0

while IFS= read -r line <&3 || [ -n "$line" ]; do
    line_no=$((line_no + 1))

    # Never echo the line itself: it may hold a mnemonic.
    printf '==> input line %d\n' "$line_no" >&2

    status=0
    if ((${#ARGS[@]} > 0)); then
        printf '%s\n' "$line" | "$PROGRAM" "${ARGS[@]}" || status=$?
    else
        printf '%s\n' "$line" | "$PROGRAM" || status=$?
    fi

    if ((status != 0)); then
        printf 'warning: input line %d exited %d; continuing\n' \
            "$line_no" "$status" >&2
        failures=$((failures + 1))
    fi
done 3< "$INPUT_FILE"

if ((failures > 0)); then
    printf 'error: %d of %d input lines failed\n' "$failures" "$line_no" >&2
    exit 1
fi
