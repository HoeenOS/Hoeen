#!/bin/sh
# Hoeen, in the initramfs only, right before the switch to the system: deletes the initramfs' firmware, kernel modules
# and microcode. Nothing needs them any more (the drivers the initramfs needed are loaded; later ones and their firmware
# come from the system). Linux 7.x keeps the initramfs in memory after the switch (an idle thread per CPU pins it,
# systemd issue 43911): what is deleted here doesn't stay there.

# never anywhere but in an initramfs, which lives in memory
[ -e /etc/initrd-release ] || exit 0
case "$(stat -f -c %T /)" in
    ramfs|tmpfs) ;;
    *) exit 0 ;;
esac
# the initramfs (and /usr in it, where that is a mount of its own) may be mounted read-only by then
remount=$(mount -o remount,rw / 2>&1)
usr="not a mount"
grep -q ' /usr ' /proc/self/mountinfo && usr=$(mount -o remount,rw /usr 2>&1 || mount -o remount,bind,rw /usr 2>&1)
if ! rm -rf /usr/lib/firmware /usr/lib/modules /kernel 2>/dev/null; then
    echo "could not delete the initramfs' firmware, kernel modules and microcode (remount /: ${remount:-ok}, /usr: ${usr:-ok})"
    grep -E ' /usr[ /]| / ' /proc/self/mountinfo
    echo "$(grep -c '' /proc/self/mountinfo) mounts"
fi
