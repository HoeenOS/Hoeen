# Shared by install.sh and update.sh (sourced): moving over from MacTahoe Hardware, the earlier name of this package.

old_cache=${XDG_CACHE_HOME:-$HOME/.cache}/mactahoe-hardware
if [ -d "$old_cache" ] && [ ! -e "$CACHE" ]; then
    mv "$old_cache" "$CACHE"
fi

# installed under exactly this name ("pacman -Q" also counts names a package provides, as the new ones do the old)
installed() { pacman -Qq 2>/dev/null | grep -xF "$1" >/dev/null; }

replace_old_package() {
    installed mactahoe-hardware || return 0
    echo "    replacing mactahoe-hardware (its settings move along)"
    systemctl --user disable --now mactahoe-rgbd.service mactahoe-batteryd.service 2>/dev/null || true
    # stopping the fan service hands every fan back to the BIOS until the new one takes over
    sudo pacman -Rdd --noconfirm mactahoe-hardware
}
