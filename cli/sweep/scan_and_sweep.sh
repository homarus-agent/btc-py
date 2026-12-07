#!/usr/bin/env bash
#
# Scan the first N addresses of each BIP44/49/84/86 address type for a BIP39
# mnemonic, then sweep the first funded address to a destination you control.
#
# Usage:
#   ./scan_and_sweep.sh [-n COUNT] [-t TYPES] [--fee-rate SAT_VB] [--dry-run] \
#       <mnemonic|-> <destination>
#
# Pass "-" as the mnemonic to read it from stdin instead of the command line.

set -euo pipefail
umask 077

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
CLI_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd)"
SWEEP_HELPER="$SCRIPT_DIR/sweep_key.py"

COUNT=10
TYPES="p2pkh p2sh-p2wpkh p2wpkh p2tr"
FEE_RATE=""
DRY_RUN=0
MNEMONIC=""

usage() {
    cat <<'EOF'
Usage: scan_and_sweep.sh [options] <mnemonic|-> <destination>

Derives the first COUNT addresses for every requested address type, checks each
balance, and sweeps the first funded address to <destination>.

Options:
  -n, --count COUNT       Addresses per type (default: 10)
  -t, --types LIST        Comma-separated list of p2pkh,p2sh-p2wpkh,p2wpkh,p2tr
                          (also accepts 44,49,84,86). Default: all four
      --fee-rate SAT_VB   Fee rate in sat/vB (default: mempool.space estimate)
      --dry-run           Build and sign the sweep but do not broadcast it
  -h, --help              Show this help

The mnemonic is visible in shell history and the process list when passed as
an argument. Use "-" to read it from stdin:

  ./scan_and_sweep.sh - bc1qyouraddress... <<< "your mnemonic words"

Never run this against a seed you do not control.
EOF
}

die() {
    printf 'Error: %s\n' "$*" >&2
    exit 1
}

warn() {
    printf 'Warning: %s\n' "$*" >&2
}

cleanup() {
    unset MNEMONIC MNEMONIC_INPUT json found private_key found_key 2>/dev/null || true
}
trap cleanup EXIT

# --- options ---------------------------------------------------------------

while [[ $# -gt 0 ]]; do
    case "$1" in
        -n|--count)
            [[ $# -ge 2 ]] || die "$1 requires a value"
            COUNT="$2"
            shift 2
            ;;
        -t|--types)
            [[ $# -ge 2 ]] || die "$1 requires a value"
            TYPES="${2//,/ }"
            shift 2
            ;;
        --fee-rate)
            [[ $# -ge 2 ]] || die "$1 requires a value"
            FEE_RATE="$2"
            shift 2
            ;;
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        --)
            shift
            break
            ;;
        -)
            break
            ;;
        -*)
            die "unknown option: $1"
            ;;
        *)
            break
            ;;
    esac
done

[[ $# -eq 2 ]] || { usage; exit 2; }
MNEMONIC_INPUT="$1"
DESTINATION="$2"

[[ "$COUNT" =~ ^[1-9][0-9]*$ ]] || die "count must be a positive integer"
if [[ -n "$FEE_RATE" ]]; then
    [[ "$FEE_RATE" =~ ^[1-9][0-9]*$ ]] || die "fee rate must be a positive integer"
fi

if [[ "$MNEMONIC_INPUT" == "-" ]]; then
    IFS= read -r MNEMONIC || die "no mnemonic received on stdin"
    [[ -n "$MNEMONIC" ]] || die "empty mnemonic on stdin"
else
    MNEMONIC="$MNEMONIC_INPUT"
    warn "the mnemonic is visible in shell history and the process list; use '-' to read it from stdin"
fi

# Normalise the address type list.
normalised_types=()
for raw in $TYPES; do
    case "${raw,,}" in
        44|p2pkh|legacy|bip44)      normalised_types+=(p2pkh) ;;
        49|p2sh-p2wpkh|bip49)       normalised_types+=(p2sh-p2wpkh) ;;
        84|p2wpkh|bip84)            normalised_types+=(p2wpkh) ;;
        86|p2tr|taproot|bip86)      normalised_types+=(p2tr) ;;
        *) die "unknown address type: $raw" ;;
    esac
done
[[ ${#normalised_types[@]} -gt 0 ]] || die "no address types selected"
TYPES="${normalised_types[*]}"

# --- dependencies ----------------------------------------------------------

if [[ -n "${PYTHON:-}" ]]; then
    :
elif [[ -x "$CLI_DIR/.venv/bin/python" ]] \
    && "$CLI_DIR/.venv/bin/python" -c 'import bip_utils, embit' >/dev/null 2>&1; then
    PYTHON="$CLI_DIR/.venv/bin/python"
else
    PYTHON="python3"
fi
command -v "$PYTHON" >/dev/null 2>&1 || die "python not found"
command -v jq >/dev/null 2>&1 || die "jq is required"
"$PYTHON" -c 'import bip_utils, embit' >/dev/null 2>&1 || die \
    "missing Python dependencies; run: cd '$CLI_DIR' && uv pip install -r requirements.txt"

# Reject invalid or non-mainnet destinations before doing any network work.
"$PYTHON" - "$DESTINATION" <<'PY' || die "invalid destination address"
import sys

from embit import script
from embit.networks import NETWORKS

address = sys.argv[1]
try:
    destination_script = script.address_to_scriptpubkey(address)
except Exception as error:  # noqa: BLE001 - CLI validation
    print(f"cannot parse address: {error}", file=sys.stderr)
    raise SystemExit(1)

mainnet_address = destination_script.address(NETWORKS["main"])
if mainnet_address.lower() != address.lower():
    print("address is not a mainnet Bitcoin address", file=sys.stderr)
    raise SystemExit(1)
PY

# --- helpers ---------------------------------------------------------------

derive_script_for() {
    case "$1" in
        p2pkh)        printf '%s\n' "$CLI_DIR/derive/m-44h-0h-0h-0-i.py" ;;
        p2sh-p2wpkh)  printf '%s\n' "$CLI_DIR/derive/m-49h-0h-0h-0-i.py" ;;
        p2wpkh)       printf '%s\n' "$CLI_DIR/derive/m-84h-0h-0h-0-i.py" ;;
        p2tr)         printf '%s\n' "$CLI_DIR/derive/m-86h-0h-0h-i.py" ;;
    esac
}

type_label_for() {
    case "$1" in
        p2pkh)        printf 'BIP44' ;;
        p2sh-p2wpkh)  printf 'BIP49' ;;
        p2wpkh)       printf 'BIP84' ;;
        p2tr)         printf 'BIP86' ;;
    esac
}

balance_for() {
    local address="$1" balance provider attempt
    for attempt in 1 2; do
        for provider in mempool.space blockstream.info; do
            if balance="$("$PYTHON" "$CLI_DIR/explorers/$provider.py" "$address" 2>/dev/null)"; then
                printf '%s\n' "$balance"
                return 0
            fi
        done
        [[ "$attempt" -eq 1 ]] && sleep 1
    done
    return 1
}

# --- scan ------------------------------------------------------------------

printf '%-8s %-5s %-62s %14s\n' "TYPE" "INDEX" "ADDRESS" "BALANCE(SATS)"
scanned=0
found=""

for type in $TYPES; do
    derive_script="$(derive_script_for "$type")"
    label="$(type_label_for "$type")"
    [[ -f "$derive_script" ]] || die "missing derivation script: $derive_script"

    # The derivation scripts print private material, so keep the output in a
    # shell variable and never write it to disk.
    json="$("$PYTHON" "$derive_script" -n "$COUNT" "$MNEMONIC")"
    if ! jq -e --argjson n "$COUNT" '(.addresses | length) == $n' \
        >/dev/null 2>&1 <<<"$json"; then
        unset json
        die "could not derive addresses with $derive_script (invalid mnemonic?)"
    fi

    while IFS=$'\t' read -r index address private_key _wif; do
        if ! balance="$(balance_for "$address")"; then
            unset json
            die "could not check the balance of $address"
        fi
        [[ "$balance" =~ ^[0-9]+$ ]] || {
            unset json
            die "unexpected balance '$balance' for $address"
        }

        printf '%-8s %-5s %-62s %14s\n' "$label" "$index" "$address" "$balance"
        scanned=$((scanned + 1))

        if [[ "$balance" -gt 0 ]]; then
            found="$type|$index|$address|$private_key"
            break 2
        fi
    done < <(jq -r '.addresses[] | [.index, .address, .private_key, .wif] | @tsv' <<<"$json")
    unset json
done

if [[ -z "$found" ]]; then
    printf '\nNo funds found in %s address(es). Nothing to sweep.\n' "$scanned"
    exit 0
fi

IFS='|' read -r found_type found_index found_address found_key <<<"$found"
unset found
found_label="$(type_label_for "$found_type")"

cat <<EOF

Funded address found:
  type:        $found_label ($found_type)
  index:       $found_index
  address:     $found_address
  destination: $DESTINATION

Stopping the scan and sweeping this address.
EOF

sweep_args=(
    --private-key -
    --address-type "$found_type"
    --to "$DESTINATION"
    --expect-address "$found_address"
)
[[ -n "$FEE_RATE" ]] && sweep_args+=(--fee-rate "$FEE_RATE")
[[ "$DRY_RUN" -eq 1 ]] && sweep_args+=(--dry-run)

printf '%s\n' "$found_key" | "$PYTHON" "$SWEEP_HELPER" "${sweep_args[@]}"
