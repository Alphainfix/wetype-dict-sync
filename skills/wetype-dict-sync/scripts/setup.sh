#!/bin/bash
# One-time setup: fetch imefuse at the commit these tools were written against, and compile the four small
# Swift helpers. Everything goes into the state folder (default ~/.wetype-dict-sync); nothing is installed
# system-wide and WeType is not touched.
#
# imefuse (MIT licence) is someone else's code, downloaded from GitHub and then run on this Mac by these tools:
# tell the user what is fetched and from where, and get their yes, before running this. Only the pinned commit
# is accepted; a checkout of your own choosing goes in through IMEFUSE_HOME.
#
# Needs: git, python3 and swiftc (Xcode Command Line Tools: `xcode-select --install`).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
state="${WETYPE_SYNC_HOME:-$HOME/.wetype-dict-sync}"
pin=949f959b2e9b2d2e55762ab4bbb577fc2bc664a4
repo=https://github.com/panda-z519/imefuse

for tool in git python3 swiftc; do
  command -v "$tool" >/dev/null || { echo "missing: $tool (install the Xcode Command Line Tools: xcode-select --install)"; exit 1; }
done
mkdir -p "$state/bin"
chmod 700 "$state"

if [ -n "${IMEFUSE_HOME:-}" ]; then
  echo "imefuse: using IMEFUSE_HOME=$IMEFUSE_HOME (your own checkout; not compared with the pinned commit)"
elif [ -e "$state/imefuse" ]; then
  at="$(git -C "$state/imefuse" rev-parse HEAD 2>/dev/null || true)"
  if [ "$at" != "$pin" ] || ! git -C "$state/imefuse" diff --quiet HEAD; then
    echo "$state/imefuse is not a clean checkout of the commit these tools were written against ($pin)."
    echo "Move it away and run setup.sh again, or set IMEFUSE_HOME to use a checkout of your own choosing."
    exit 1
  fi
  echo "imefuse: already in $state/imefuse at $pin"
else
  tmp="$(mktemp -d "$state/imefuse.fetching.XXXXXX")"
  trap 'rm -rf "$tmp"' EXIT
  git clone --quiet "$repo" "$tmp/imefuse"
  git -C "$tmp/imefuse" checkout --quiet --detach "$pin"
  [ "$(git -C "$tmp/imefuse" rev-parse HEAD)" = "$pin" ] || { echo "could not check out $pin from $repo"; exit 1; }
  mv "$tmp/imefuse" "$state/imefuse"
  echo "imefuse: fetched $repo at $pin into $state/imefuse"
fi

swiftc -O "$here/poke.swift" -o "$state/bin/poke"
for t in tok pos ner; do
  swiftc -O "$here/nl/$t.swift" -o "$state/bin/$t"
done
echo "helpers: poke tok pos ner built in $state/bin"
python3 "$here/status.py" check || true
