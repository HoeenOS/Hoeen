#!/bin/bash
# Publishes the image built last as Hoeen's update: signed, to Hoeen's registry, where installed systems look for
# their updates. They take an image from there only with a signature of Hoeen's key (image/setup.sh: the policy;
# image/files/etc/pki/containers/hoeen.pub: the public key), so whatever else gets there is refused.
#
#     ./publish.sh            localhost/hoeen:latest        → ghcr.io/hoeenos/hoeen:<version> and :latest
#     ./publish.sh --nvidia   localhost/hoeen-nvidia:latest → ghcr.io/hoeenos/hoeen-nvidia:<version> and :latest
#
# The version is the image's (build.sh puts it in its labels). The newest goes to :latest only once the whole image
# is up under its version, so a computer never sees half an update.
#
# The signing key: ~/.local/share/hoeen-signing/hoeen.private and hoeen.passphrase (HOEEN_SIGNING for another folder;
# keep a copy of that folder somewhere safe: without the key no installed system takes an update any more), or the
# files SIGNING_KEY_FILE and SIGNING_PASSPHRASE_FILE (GitHub's workflow writes its secrets there). Logging in to the
# registry: REGISTRY_USER and REGISTRY_TOKEN (the workflow's), else the GitHub CLI's login (gh auth token: it needs
# the scope write:packages, once: gh auth refresh -h github.com -s write:packages).
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
REGISTRY=${HOEEN_REGISTRY:-ghcr.io/hoeenos}
NAME=hoeen
IMAGE=${HOEEN_IMAGE:-localhost/hoeen:latest}
case "${1:-}" in
    '') ;;
    --nvidia) NAME=hoeen-nvidia; IMAGE=${HOEEN_IMAGE:-localhost/hoeen-nvidia:latest} ;;
    *) echo "Usage: publish.sh [--nvidia]" >&2; exit 2 ;;
esac
SIGNING=${HOEEN_SIGNING:-${XDG_DATA_HOME:-$HOME/.local/share}/hoeen-signing}
KEY=${SIGNING_KEY_FILE:-$SIGNING/hoeen.private}
PASSPHRASE=${SIGNING_PASSPHRASE_FILE:-$SIGNING/hoeen.passphrase}

die() { echo "$*" >&2; exit 1; }

podman image exists "$IMAGE" || die "There is no $IMAGE: build it first (build.sh)."
version=$(podman image inspect --format '{{index .Labels "org.opencontainers.image.version"}}' "$IMAGE")
[ -n "$version" ] || die "$IMAGE has no version (org.opencontainers.image.version): build it with build.sh."
[ -s "$KEY" ] && [ -s "$PASSPHRASE" ] || die "The signing key isn't there ($KEY, $PASSPHRASE)."
# signed with another key than the one the image trusts, the update would be refused by every computer
if [ -s "$SIGNING/hoeen.pub" ] && ! cmp -s "$SIGNING/hoeen.pub" "$HERE/image/files/etc/pki/containers/hoeen.pub"; then
    die "$SIGNING/hoeen.pub isn't the key the image trusts (image/files/etc/pki/containers/hoeen.pub)."
fi

echo "==> Logging in to ${REGISTRY%%/*}"
if [ -n "${REGISTRY_TOKEN:-}" ]; then
    printf '%s' "$REGISTRY_TOKEN" | podman login --username "${REGISTRY_USER:?REGISTRY_USER with REGISTRY_TOKEN}" \
        --password-stdin "${REGISTRY%%/*}"
else
    command -v gh > /dev/null || die "Log in with REGISTRY_USER and REGISTRY_TOKEN, or install the GitHub CLI (gh)."
    gh auth token | podman login --username "$(gh api user --jq .login)" --password-stdin "${REGISTRY%%/*}"
fi

# the signature goes beside the image in the registry (a sigstore attachment), where the systems look for it
# (image/files/etc/containers/registries.d/hoeen.yaml); podman reads this from $HOME/.config, whatever XDG_CONFIG_HOME
# says, and from /etc only where that folder isn't there
config=$HOME/.config/containers/registries.d
mkdir -p "$config"
printf 'docker:\n  %s:\n    use-sigstore-attachments: true\n' "$REGISTRY" > "$config/hoeen-publish.yaml"

# gzip, as Universal Blue's base is: its layers are taken over in the registry instead of sent again
echo "==> $IMAGE as $REGISTRY/$NAME:$version, signed (only what the registry doesn't have yet is sent)"
pushed=$(mktemp)
trap 'rm -f "$pushed"' EXIT
podman push --digestfile "$pushed" --sign-by-sigstore-private-key "$KEY" --sign-passphrase-file "$PASSPHRASE" \
    "$IMAGE" "docker://$REGISTRY/$NAME:$version"
digest=$(cat "$pushed")
# the same manifest under :latest (its signature belongs to the digest, so it is signed there too)
echo "==> $REGISTRY/$NAME:latest"
podman push --digestfile "$pushed" "$IMAGE" "docker://$REGISTRY/$NAME:latest"
latest=$(cat "$pushed")
[ "$latest" = "$digest" ] || die ":latest got another digest ($latest) than :$version ($digest)."

echo
echo "==> Published: $REGISTRY/$NAME:$version ($digest), the update of every Hoeen following $REGISTRY/$NAME:latest"
