#!/bin/bash
# Builds and installs omdrop-owl, AirDrop's radio part (AWDL in userspace through OWL), from its pinned upstream
# commit with the patches in patches/. With --if-changed only when the commit or the patches changed since the last
# install. Run as your normal user; makepkg uses sudo itself.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/airshare-hoeen
REPO=https://github.com/t4t5/omdrop-owl.git
COMMIT=13e822177d15791291b230502c443b99c2597a5f            # 0.1.1
HELPER=/usr/lib/omdrop/omdrop-discoverable
TREE=$CACHE/omdrop-owl

# the cache of the earlier MacTahoe AirDrop: built already
OLD_CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/mactahoe-airdrop
if [ -d "$OLD_CACHE" ] && [ ! -e "$CACHE" ]; then
    mv "$OLD_CACHE" "$CACHE"
fi

stamp="$COMMIT $(cat "$HERE"/patches/omdrop-owl-*.patch | sha256sum | cut -d' ' -f1)"
if [ "${1:-}" = --if-changed ] && [ -x "$HELPER" ] && [ "$(cat "$CACHE/omdrop-owl.stamp" 2>/dev/null)" = "$stamp" ]; then
    echo "omdrop-owl is up to date"
    exit 0
fi

mkdir -p "$CACHE"
[ -d "$TREE/.git" ] || git clone -q "$REPO" "$TREE"
git -C "$TREE" cat-file -e "$COMMIT^{commit}" 2>/dev/null || git -C "$TREE" fetch -q origin
git -C "$TREE" checkout -q --force "$COMMIT"
git -C "$TREE" clean -qfdx
for p in "$HERE"/patches/omdrop-owl-*.patch; do
    git -C "$TREE" apply "$p"
done
# a fresh working copy each time: one from before the cache moved points at its old place
(cd "$TREE" && makepkg --force --cleanbuild --syncdeps --install --noconfirm)
echo "$stamp" > "$CACHE/omdrop-owl.stamp"
