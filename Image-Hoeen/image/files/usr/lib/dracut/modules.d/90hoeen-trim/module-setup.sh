#!/bin/bash
# Hoeen's dracut module: the initramfs' firmware, kernel modules and microcode deleted right before the switch to the
# system (hoeen-initrd-trim.sh, before initrd-switch-root.service's switch). Added by dracut.conf.d/90-hoeen-lean.conf.

check() {
    # only where asked for
    return 255
}

depends() {
    echo systemd
}

install() {
    inst_multiple rm stat mount
    inst_script "$moddir/hoeen-initrd-trim.sh" /usr/lib/hoeen-initrd-trim
    inst_simple "$moddir/hoeen-initrd-trim.conf" \
        "$systemdsystemunitdir/initrd-switch-root.service.d/hoeen-initrd-trim.conf"
}
