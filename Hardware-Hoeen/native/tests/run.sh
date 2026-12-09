#!/bin/bash
# all tests of the C services
set -e
cd "$(dirname "$0")"
for t in ./*.sh; do [ "$t" = ./run.sh ] && continue; echo "== $t"; "$t"; done
