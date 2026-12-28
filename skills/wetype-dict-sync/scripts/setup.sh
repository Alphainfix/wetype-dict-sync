#!/bin/bash
# One-time setup: compile the four small Swift helpers into the state folder (default ~/.wetype-dict-sync) and
# run the self-check. Nothing is downloaded, nothing is installed system-wide and WeType is not touched.
#
# Needs: python3 and swiftc (Xcode Command Line Tools: `xcode-select --install`).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
state="${WETYPE_SYNC_HOME:-$HOME/.wetype-dict-sync}"

for tool in python3 swiftc; do
  command -v "$tool" >/dev/null || { echo "missing: $tool (install the Xcode Command Line Tools: xcode-select --install)"; exit 1; }
done
mkdir -p "$state/bin"
chmod 700 "$state"

swiftc -O "$here/poke.swift" -o "$state/bin/poke"
for t in tok pos ner; do
  swiftc -O "$here/nl/$t.swift" -o "$state/bin/$t"
done
echo "helpers: poke tok pos ner built in $state/bin"
if [ -e "$state/imefuse" ]; then
  echo "note: $state/imefuse is not used: the imefuse modules these tools need are part of the skill (scripts/vendor)."
fi
python3 "$here/status.py" check || true
