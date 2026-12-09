#!/bin/bash
# Builds the Hoeen OS image (localhost/hoeen:latest) with podman, as your normal user (no root needed):
#   - the payload: our apps, extensions, theme and defaults, unpacked from the packages of Hoeen's repository
#     (../build-repo.sh makes them; those parts are only files and run on Fedora as they are);
#   - what has to be compiled for Fedora (Containerfile.parts: GNOME Settings with our pages, the first start's setup,
#     Wine's DLLs, the terminal, the RGB server, Hardware Hoeen's services, Air Share's radio, the boot menu's look;
#     DXVK and VKD3D-Proton fetched): only a part that changed. Each part has a key, made of its instructions, its sources and the versions
#     of the Fedora packages it is built against (GNOME Settings: the gnome-control-center it replaces; Wine: Fedora's
#     Wine; the others: the libraries they link, by major and minor version); what a key made is kept in
#     ~/.cache/hoeen-image/parts/<part>/<key> (the two newest keys of each part). A new base image alone compiles
#     nothing. Should a library change below a minor version and a program not find it, the image's last step stops
#     (setup.sh checks them): then --rebuild that part.
# Options: --pull (the newest base image first), --base IMAGE (another base, e.g. ghcr.io/ublue-os/silverblue-main:45),
# --rebuild PART[,PART…] or all (compiled anew though its key is known), --fresh-wine (the same as --rebuild wine),
# --nvidia (also the image for computers with an NVIDIA graphics card, localhost/hoeen-nvidia:latest: the image with
# NVIDIA's driver on top, Containerfile.nvidia; Hoeen's update service switches such computers to it by itself).
# Then ./vm.sh makes a VM of it.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
TOP=$(dirname "$HERE")
REPO=${HOEEN_REPO_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/hoeen-repo/x86_64}
IMAGE=${HOEEN_IMAGE:-localhost/hoeen:latest}
CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/hoeen-image/parts
BASE=$(sed -n 's/^ARG BASE=//p' "$HERE/Containerfile.parts")
NVIDIA_IMAGE=${HOEEN_NVIDIA_IMAGE:-localhost/hoeen-nvidia:latest}
# NVIDIA's open driver, built by Universal Blue for each kernel of Fedora's (tags main-<fedora>-<kernel>)
AKMODS=ghcr.io/ublue-os/akmods-nvidia-open
# the parts that are only files (the compiled ones are built in the Containerfile; omdrop-owl's scripts come from
# its package, its daemon is built there)
PAYLOAD=(hoeen-shell hoeen-look hoeen-defaults
         hoeen-clock hoeen-calendar hoeen-weather hoeen-reminders hoeen-notes hoeen-vitals hoeen-passwords hoeen-backup
         hoeen-contacts hoeen-chess hoeen-fusion hoeen-photos hoeen-mail hoeen-epic
         hoeen-files hoeen-text-editor hoeen-calculator hoeen-preview hoeen-player hoeen-camera hoeen-disk-utility
         hoeen-windows-apps hardware-hoeen airshare-hoeen omdrop-owl)

# ---------- the compiled parts: what each is built from ----------
PARTS=(settings setup wine terminal rgb native radio games grubtheme)
declare -A SOURCES=(
    [settings]="Hardware-Hoeen/gnome-control-center/panels Hardware-Hoeen/gnome-control-center/po
                Hardware-Hoeen/gnome-control-center/hoeen-settings.patch Image-Hoeen/build/settings-spec.py"
    [setup]="Image-Hoeen/gnome-initial-setup Image-Hoeen/build/setup-spec.py"
    [wine]="Image-Hoeen/wine/hoeen-wine.patch Image-Hoeen/wine/hoeen-theme.py"
    [terminal]="BlackBox-Hoeen"
    [rgb]="OpenRGB-Hoeen"
    [native]="Hardware-Hoeen/native"
    [radio]=""
    [games]=""
    [grubtheme]="reFind-Hoeen/hoeen reFind-Hoeen/icons/256-96 Desktop-Hoeen/branding/hoeen-logo-white.svg"
)
# the Fedora packages each is built against: "=name" the exact version (the one it replaces or matches), "name" its
# major and minor version (a library it links); "installed:" the base's own, else the newest in Fedora's repositories
# (what the stage and the image get)
declare -A PACKAGES=(
    [settings]="installed:=gnome-control-center"
    [setup]="installed:=gnome-initial-setup"
    [wine]="=wine-core"
    [terminal]="gtk4 libadwaita vte291-gtk4 glib2 json-glib libgee pcre2"
    [rgb]="qt6-qtbase hidapi libusb1 mbedtls systemd-libs"
    [native]="glib2 json-glib NetworkManager-libnm"
    [radio]="libpcap libev libnl3"
    [games]=""
    [grubtheme]="grub2-tools-extra adobe-source-code-pro-fonts"
)
CONTEXTS=(--build-context settings-src="$TOP/Hardware-Hoeen/gnome-control-center"
          --build-context terminal-src="$TOP/BlackBox-Hoeen"
          --build-context rgb-src="$TOP/OpenRGB-Hoeen"
          --build-context native-src="$TOP/Hardware-Hoeen/native"
          --build-context refind-src="$TOP/reFind-Hoeen"
          --build-context branding-src="$TOP/Desktop-Hoeen/branding")

pull=missing
nvidia=
base_digest=
rebuild=()
while [ $# -gt 0 ]; do
    case "$1" in
        --pull) pull=newer ;;
        --base) BASE=$2; shift ;;
        --base-digest) base_digest=$2; shift ;;
        --rebuild) IFS=, read -r -a more <<< "$2"; rebuild+=("${more[@]}"); shift ;;
        --fresh-wine) rebuild+=(wine) ;;
        --nvidia) nvidia=1 ;;
        *) echo "Unknown option $1 (--pull, --base IMAGE, --base-digest DIGEST, --rebuild PART[,PART…]|all," \
                "--fresh-wine, --nvidia)" >&2
           exit 1 ;;
    esac
    shift
done
for part in "${rebuild[@]}"; do
    [[ $part == all || " ${PARTS[*]} " == *" $part "* ]] || { echo "No part $part (${PARTS[*]}, all)" >&2; exit 1; }
done

command -v podman > /dev/null || { echo "podman is missing: sudo pacman -S podman" >&2; exit 1; }
# the base image alone takes about 9 GB, the build stages and the image some more
storage=$(podman info --format '{{.Store.GraphRoot}}' 2>/dev/null || echo "$HOME/.local/share/containers")
mkdir -p "$storage"
free=$(df --output=avail -BG "$storage" | tail -1 | tr -dc 0-9)
if [ "$free" -lt 25 ]; then
    echo "Only ${free} GB free where podman keeps its images ($storage); building needs about 25 GB." >&2
    exit 1
fi

echo "==> The payload from $REPO"
payload=$HERE/work/payload
rm -rf "${payload:?}"
mkdir -p "$payload"
for name in "${PAYLOAD[@]}"; do
    file=$(find "$REPO" -maxdepth 1 -name "$name-[0-9]*.pkg.tar.zst" | sort -V | tail -1)
    if [ -z "$file" ]; then
        echo "$name is not in $REPO: run ../build-repo.sh first." >&2
        exit 1
    fi
    echo "    $(basename "$file")"
    bsdtar -xf "$file" -C "$payload" --exclude .PKGINFO --exclude .BUILDINFO --exclude .MTREE --exclude .INSTALL \
        --exclude 'usr/share/libalpm'
done

# what the base layer needs of our parts (setup-base.sh: the boot splash's logo), apart from the payload, so that a
# change of the payload doesn't make podman build the base anew
mkdir -p "$HERE/work/boot"
install -p -m 644 "$TOP/Desktop-Hoeen/branding/hoeen-logo.svg" "$HERE/work/boot/hoeen-logo.svg"
# files that are the same more than once in our parts as hard links: less to store and to send to a VM
hardlink -q "$payload" > /dev/null 2>&1 || true

# gently: half the cores for compiling, and a memory limit for every build step (half the RAM, at least 6 GB), so a
# hungry compiler fails the build instead of freezing the computer (it crashed with all cores and no limit)
jobs=${JOBS:-$(( $(nproc) / 2 > 1 ? $(nproc) / 2 : 1 ))}
memory_kb=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)
memory=${BUILD_MEMORY:-$(( memory_kb / 2 / 1024 > 6144 ? memory_kb / 2 / 1024 : 6144 ))m}

# ---------- the base, and the versions the parts are built against ----------
# --base-digest: the base as it was then, under its usual name (so the parts' keys stay the same). GitHub's workflow
# builds a push on the base of the image published before: only what changed in Hoeen is new, the update is small
if [ -n "$base_digest" ]; then
    echo "==> The base image $BASE as it was at $base_digest"
    if podman pull "${BASE%:*}@$base_digest"; then
        podman tag "${BASE%:*}@$base_digest" "$BASE"
    else
        echo "==> Not there any more: the newest" >&2
        podman pull "$BASE"
    fi
elif [ "$pull" = newer ] || ! podman image exists "$BASE"; then
    echo "==> The base image $BASE"
    podman pull "$BASE"
fi
base_digest=$(podman image inspect --format '{{.Digest}}' "$BASE")
installed=() repo=()
for part in "${PARTS[@]}"; do
    for entry in ${PACKAGES[$part]}; do
        name=${entry#installed:}; name=${name#=}
        if [[ $entry == installed:* ]]; then installed+=("$name"); else repo+=("$name"); fi
    done
done
echo "==> The versions of Fedora's packages the parts are built against"
# shellcheck disable=SC2016
facts=$(podman run --rm --pull=never "$BASE" sh -c '
    echo "fedora $(rpm -E %fedora)"
    rpm -q --qf "%{NAME} %{VERSION}-%{RELEASE}\n" "$@" | sed "s/^/installed /"
    dnf -q repoquery --latest-limit 1 --arch x86_64,noarch --qf "%{name} %{version}-%{release}\n" '"${repo[*]}"' \
        2> /dev/null | sed "s/^/repo /"' sh "${installed[@]}")
version_of() { # where name: its version, or nothing
    awk -v where="$1" -v name="$2" '$1 == where && $2 == name {print $3; exit}' <<< "$facts"
}
for name in "${installed[@]}"; do
    [ -n "$(version_of installed "$name")" ] || { echo "The base has no $name." >&2; exit 1; }
done
for name in "${repo[@]}"; do
    [ -n "$(version_of repo "$name")" ] || { echo "Fedora's repositories didn't answer for $name (offline?)." >&2; exit 1; }
done

stage_text() { # the part's instructions in Containerfile.parts, without comments (and ARG DEPS: what it carries
    # is in the key anyway)
    awk -v part="$1" '
        $0 == "FROM ${BASE} AS " part {on = 1; print; next}
        on && /^FROM / {exit}
        on && !/^[[:space:]]*#/ && $0 != "ARG DEPS" {print}' "$HERE/Containerfile.parts"
}
sources_hash() { # the files' paths (from the project's top, so moving it changes nothing) and contents
    local path files=()
    for path in "$@"; do files+=("$TOP/$path"); done
    [ ${#files[@]} -gt 0 ] || { echo none; return; }
    find "${files[@]}" -type f -not -path '*/.git/*' -not -path '*/__pycache__/*' -print0 | sort -z \
        | xargs -0 sha256sum | sed "s|  $TOP/|  |" | sha256sum | cut -d' ' -f1
}
describe() { # what the part's key is made of
    local part=$1 entry name version
    echo "part $part"
    # the base by its name without the tag (its beta and its release of the same Fedora are the same to the parts:
    # what they are built against are the versions below)
    echo "base ${BASE%:*}"
    grep '^fedora ' <<< "$facts"
    for entry in ${PACKAGES[$part]}; do
        name=${entry#installed:}
        if [[ $entry == installed:* ]]; then version=$(version_of installed "${name#=}"); else version=$(version_of repo "${name#=}"); fi
        [[ $name == =* ]] || version=$(sed -E 's/^([0-9]+(\.[0-9]+)?).*/\1/' <<< "$version")
        echo "package ${name#=} $version"
    done
    echo "sources $(sources_hash ${SOURCES[$part]})"
    echo "instructions $(stage_text "$part" | sha256sum | cut -d' ' -f1)"
}

# ---------- the parts: from the cache, or built ----------
declare -A KEY
for part in "${PARTS[@]}"; do
    [ -n "$(stage_text "$part")" ] || { echo "Containerfile.parts has no stage $part." >&2; exit 1; }
    info=$(describe "$part")
    KEY[$part]=$(sha256sum <<< "$info" | cut -c1-16)
    dir=$CACHE/$part/${KEY[$part]}
    if [ -d "$dir" ] && [[ ! " ${rebuild[*]} " =~ \ ($part|all)\  ]]; then
        echo "==> $part: from the cache (${KEY[$part]})"
        touch "$dir"
        continue
    fi
    echo "==> $part: building (${KEY[$part]}; $jobs jobs, at most $memory of memory per step)"
    args=(--pull=never --target "$part" -t "localhost/hoeen-part-$part" -f "$HERE/Containerfile.parts"
          --build-arg BASE="$BASE" --build-arg JOBS="$jobs" --memory "$memory" --memory-swap "$memory" "${CONTEXTS[@]}"
          --build-arg DEPS="$(awk '/^package / {printf "%s ", $0}' <<< "$info")")
    [[ " ${rebuild[*]} " =~ \ ($part|all)\  ]] && args+=(--no-cache)
    # Wine's stage as the builds before this cache made it (its layers then still serve)
    if [ "$part" = wine ] && [ -s "$HERE/work/wine-refresh" ]; then
        args+=(--build-arg "WINE_REFRESH=$(cat "$HERE/work/wine-refresh")")
    fi
    podman build "${args[@]}" "$HERE"
    mkdir -p "$CACHE/$part"
    new=$(mktemp -d "$CACHE/$part/.new.XXXXXX")
    container=$(podman create --pull=never "localhost/hoeen-part-$part")
    podman cp "$container:/out/." "$new/"
    podman rm -f "$container" > /dev/null
    rm -rf "${dir:?}"
    mv "$new" "$dir"
    echo "$info" > "$dir.info"
    # the two newest of each part stay (another base or the last build's), the older go
    find "$CACHE/$part" -mindepth 1 -maxdepth 1 -type d -not -name '.*' -printf '%T@ %p\n' | sort -rn | tail -n +3 \
        | while read -r _ old; do rm -rf "${old:?}" "$old.info"; done
done

# the version: Fedora's release, the day and the time of the build (UTC), e.g. 45.20261209.1430
version=${HOEEN_VERSION:-$(awk '$1 == "fedora" {print $2}' <<< "$facts").$(date -u +%Y%m%d.%H%M)}
echo "==> Building $IMAGE ($version)"
outs=()
for part in "${PARTS[@]}"; do
    outs+=(--build-context "$part-out=$CACHE/$part/${KEY[$part]}")
done
# HOEEN_LAYER_CACHE=REGISTRY/REPOSITORY: the image's layers also from and to a registry (GitHub's workflow, which
# starts empty each time): a step whose instructions and inputs didn't change keeps its layer, so an update brings
# installed systems only the layers that changed
cache=()
if [ -n "${HOEEN_LAYER_CACHE:-}" ]; then
    cache=(--layers --cache-from "$HOEEN_LAYER_CACHE" --cache-to "$HOEEN_LAYER_CACHE")
fi
podman build --pull=never -t "$IMAGE" -f "$HERE/Containerfile" --build-arg BASE="$BASE" --build-arg VERSION="$version" \
    --build-arg BASE_DIGEST="$base_digest" --memory "$memory" --memory-swap "$memory" "${cache[@]}" "${outs[@]}" "$HERE"

if [ -n "$nvidia" ]; then
    fedora=$(awk '$1 == "fedora" {print $2}' <<< "$facts")
    kernel=$(podman run --rm --pull=never "$IMAGE" rpm -q --queryformat '%{VERSION}-%{RELEASE}.%{ARCH}' kernel-core)
    echo "==> NVIDIA's driver for the kernel $kernel ($AKMODS:main-$fedora-$kernel)"
    podman pull "$AKMODS:main-$fedora-$kernel"
    akmods=$AKMODS@$(podman image inspect --format '{{.Digest}}' "$AKMODS:main-$fedora-$kernel")
    podman pull -q "$akmods" > /dev/null
    echo "==> Building $NVIDIA_IMAGE"
    podman build --pull=never -t "$NVIDIA_IMAGE" -f "$HERE/Containerfile.nvidia" --build-arg HOEEN="$IMAGE" \
        --build-arg AKMODS="$akmods" --memory "$memory" --memory-swap "$memory" "${cache[@]}" "$HERE"
fi

echo
echo "==> Done: $IMAGE${nvidia:+ and $NVIDIA_IMAGE}. A VM of it: ./vm.sh"
