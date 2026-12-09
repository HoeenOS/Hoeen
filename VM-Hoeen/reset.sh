#!/bin/bash
# Back to the VM as it was built: what changed while it ran (hoeen-run.qcow2) is thrown away.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=vm.conf
source "$HERE/vm.conf"
rm -f "$VM_DIR/hoeen-run.qcow2" "$VM_DIR/OVMF_VARS.4m.fd"
echo "Reset: the next ./run.sh starts as built."
