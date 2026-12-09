#!/bin/bash
# Builds all of Hoeen as the pacman package repository "hoeen", signed with Hoeen's own key:
#
#     ~/.local/share/hoeen-repo/x86_64/    the packages, their signatures, hoeen.db (HOEEN_REPO=… for elsewhere)
#
# The VM (VM-Hoeen/build.sh) and the ISO (ISO-Hoeen/build.sh) install from it; put on a web server it brings Hoeen's
# updates to installed systems.
#
#     ./build-repo.sh          builds our quick packages anew where their files changed since they were built last
#                              (the others are kept: a part's fingerprint, its files' names, sizes and times); the
#                              slow ones (GNOME Settings, the terminal, the RGB server, Air Share's radio) are taken
#                              as their install.sh built them last
#     ./build-repo.sh --all    builds every quick package anew
#     ./build-repo.sh --key    only makes the signing key (once)
#
# The key lives in a keyring of its own (~/.local/share/hoeen-repo/gnupg, not yours, without a passphrase: keep that
# folder to yourself); its public part goes into Desktop-Hoeen/keyring, the package hoeen-keyring, so that systems
# trust what it signs.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")" && pwd)
OUT=${HOEEN_REPO:-${XDG_DATA_HOME:-$HOME/.local/share}/hoeen-repo}
REPO=$OUT/x86_64
KEYS=$OUT/gnupg
CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/hoeen-repo
KEYRING=$ROOT/Desktop-Hoeen/keyring

# built when they changed (a few minutes together when all did)
QUICK=(Clock-Hoeen Calendar-Hoeen Weather-Hoeen Reminders-Hoeen Hardware-Hoeen AirShare-Hoeen Desktop-Hoeen
       Installer-Hoeen Notes-Hoeen Vitals-Hoeen/app Files-Hoeen TextEditor-Hoeen Calculator-Hoeen Preview-Hoeen
       Player-Hoeen Camera-Hoeen DiskUtility-Hoeen WindowsApps-Hoeen Passwords-Hoeen Backup-Hoeen Contacts-Hoeen
       Chess-Hoeen Fusion-Hoeen Photos-Hoeen Mail-Hoeen Epic-Hoeen)
# compiling takes long: as their install.sh built them (package, where it is, the script that builds it)
PREBUILT=(
    "gnome-control-center:$HOME/.cache/hardware-hoeen/gnome-control-center:Hardware-Hoeen/install.sh"
    "gnome-keybindings:$HOME/.cache/hardware-hoeen/gnome-control-center:Hardware-Hoeen/install.sh"
    "hoeen-rgb:$HOME/.cache/hoeen-rgb/pkg:OpenRGB-Hoeen/install.sh"
    "hoeen-terminal:$HOME/.cache/hoeen-terminal/pkg:BlackBox-Hoeen/install.sh"
    "omdrop-owl:$HOME/.cache/airshare-hoeen/omdrop-owl:AirShare-Hoeen/install.sh"
)

say() { echo "==> $*"; }
die() { echo "$*" >&2; exit 1; }
gpg_hoeen() { gpg --homedir "$KEYS" --batch --quiet "$@"; }

if [ "$(id -u)" = 0 ]; then
    die "Run this as your normal user."
fi

# ---------- the signing key ----------

mkdir -p "$OUT"
if [ ! -d "$KEYS" ] || [ -z "$(gpg_hoeen --list-secret-keys --with-colons 2>/dev/null | grep '^sec')" ]; then
    if [ -e "$KEYRING/hoeen.gpg" ]; then
        die "Desktop-Hoeen/keyring has a key, but its secret part isn't in $KEYS (made on another computer?)."
    fi
    say "Hoeen's signing key (once)"
    install -d -m 700 "$KEYS"
    gpg_hoeen --passphrase '' --quick-gen-key 'Hoeen Packages' ed25519 sign never
fi
KEY=$(gpg_hoeen --list-secret-keys --with-colons | awk -F: '/^fpr/ { print $10; exit }')
if [ ! -e "$KEYRING/hoeen.gpg" ]; then
    mkdir -p "$KEYRING"
    gpg_hoeen --armor --export "$KEY" > "$KEYRING/hoeen.gpg"
    echo "$KEY:4:" > "$KEYRING/hoeen-trusted"
    : > "$KEYRING/hoeen-revoked"
    echo "    key $KEY, its public part in Desktop-Hoeen/keyring"
fi
gpgconf --homedir "$KEYS" --kill all 2>/dev/null || true
[ "${1:-}" = --key ] && exit 0

# ---------- the packages ----------

mkdir -p "$CACHE/logs" "$CACHE/sources"
staging=$CACHE/staging
rm -rf "$staging"
mkdir -p "$staging"

# what a part is made of: its folder; Desktop-Hoeen packs the extensions', the login screen's and the default apps'
# folders too, Vitals' app its icons one folder up
inputs() {
    case "$1" in
        Desktop-Hoeen)
            (startdir=$ROOT/Desktop-Hoeen
             # shellcheck source=Desktop-Hoeen/PKGBUILD
             source "$ROOT/Desktop-Hoeen/PKGBUILD" > /dev/null 2>&1
             echo Desktop-Hoeen Login-Screen-Hoeen "${_extensions[@]}" "${_apps[@]/%//data}") ;;
        Vitals-Hoeen/app) echo Vitals-Hoeen ;;
        *) echo "$1" ;;
    esac
}
# a part's fingerprint: its files' names, sizes and times, and its PKGBUILDs without the version makepkg writes in
fingerprint() {
    local folders
    read -ra folders <<< "$(inputs "$1")"
    (cd "$ROOT" && {
        find "${folders[@]}" -type f -not -path '*/__pycache__/*' -not -path '*/.git/*' -not -name PKGBUILD \
            -not -name gschemas.compiled -printf '%p %s %T@\n' | sort
        find "${folders[@]}" -name PKGBUILD -not -path '*/.git/*' -exec grep -v '^pkgver=' {} \;
    } | sha256sum | cut -d' ' -f1)
}

for part in "${QUICK[@]}"; do
    log=$CACHE/logs/${part//\//-}.log
    pkgdest=$CACHE/pkg/${part//\//-}
    print=$(fingerprint "$part")
    if [ "${1:-}" != --all ] && [ "$(cat "$pkgdest.fingerprint" 2>/dev/null)" = "$print" ] && \
            compgen -G "$pkgdest/*.pkg.tar.zst" > /dev/null; then
        say "$part (unchanged)"
    else
        say "$part"
        rm -rf "$pkgdest" "$pkgdest.fingerprint"
        mkdir -p "$pkgdest"
        (cd "$ROOT/$part" && SRCDEST="$CACHE/sources" BUILDDIR="$CACHE/build" PKGDEST="$pkgdest" \
            makepkg --force --cleanbuild --nodeps --noconfirm > "$log" 2>&1) || die "Building $part failed, see $log"
        echo "$print" > "$pkgdest.fingerprint"
    fi
    find "$pkgdest" -name '*.pkg.tar.zst' -not -name '*-debug-*' -exec cp {} "$staging/" \;
done

missing=()
for item in "${PREBUILT[@]}"; do
    IFS=: read -r name dir script <<< "$item"
    # the newest (not its debug symbols)
    file=$(ls -t "$dir/$name"-[0-9]*.pkg.tar.zst 2>/dev/null | head -1 || true)
    if [ -z "$file" ]; then
        missing+=("$name ($script)")
        continue
    fi
    echo "    $name: $(basename "$file") (built before)"
    cp "$file" "$staging/"
done
if [ ${#missing[@]} -gt 0 ]; then
    die "Never built, so the repository would lack them: ${missing[*]}. Run those install.sh first."
fi

# ---------- signed into the repository ----------

say "Signing into $REPO"
rm -rf "$REPO.new"
mkdir -p "$REPO.new"
# a package's files with their checksums, without the build's own data (time, build info): equal when the contents are
contents() {
    bsdtar -xOf "$1" .MTREE | gzip -dc | grep -v '^\./\.' | sed -E 's/ time=[0-9.]+//'
}
kept=0
for file in "$staging"/*.pkg.tar.zst; do
    name=$(basename "$file")
    # a version that is out already stays the file it was when built again unchanged: same name, other bytes (its build
    # time), and a pacman that has the first in its cache would take it for a corrupted package. With other contents
    # (a part rebuilt under the same version) the new one is taken: the old would be stale
    if [ -e "$REPO/$name" ] && [ -e "$REPO/$name.sig" ]; then
        if [ "$(contents "$REPO/$name")" = "$(contents "$file")" ]; then
            cp -p "$REPO/$name" "$REPO/$name.sig" "$REPO.new/"
            kept=$((kept + 1))
            continue
        fi
        echo "    $name: other contents under the same version, the new one is taken (raise its version next time)"
    fi
    cp "$file" "$REPO.new/"
    gpg_hoeen --local-user "$KEY" --detach-sign --no-armor --output "$REPO.new/$name.sig" "$file"
done
echo "    $kept unchanged (kept as they were), $(( $(ls "$staging"/*.pkg.tar.zst | wc -l) - kept )) new"
GNUPGHOME=$KEYS repo-add --quiet --sign --key "$KEY" "$REPO.new/hoeen.db.tar.gz" "$REPO.new"/*.pkg.tar.zst
gpgconf --homedir "$KEYS" --kill all 2>/dev/null || true
rm -rf "$REPO"
mv "$REPO.new" "$REPO"

echo
echo "Done: $(ls "$REPO"/*.pkg.tar.zst | wc -l) packages in $REPO, signed by $KEY."
