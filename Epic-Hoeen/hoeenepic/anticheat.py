"""What Easy Anti-Cheat for Linux (v2: Fortnite, other protected games) asks of the computer, read without root, and
the kernel arguments that give what Hoeen's kernel can give itself.

Epic's list (its player guide, December 2026): UEFI with Secure Boot on keys the distribution manages (Fedora's and
Universal Blue's are on Epic's list: Hoeen's kernel and boot loader are Fedora's, signed), TPM 2.0 and measured boot,
signed kernel and modules, the IOMMU on without passthrough, kernel lockdown in integrity mode, kexec off, the BPF
security module on. Epic's launcher checks the same when a protected game starts and installs its anti-cheat service
(it asks for the password); nothing of it is a kernel module.

What the firmware has to do (Secure Boot, the TPM) only the user can switch, in the computer's setup; the rest comes
from Epic's kernel arguments for Fedora, set with rpm-ostree on Hoeen's atomic system."""

import glob
import os

# Epic's arguments for Fedora (intel_iommu=on does nothing on AMD, where the IOMMU is on anyway)
KARGS = ['lockdown=integrity', 'iommu.passthrough=0', 'intel_iommu=on', 'sysctl.kernel.kexec_load_disabled=1']
EFI_GLOBAL = '8be4df61-93ca-11d2-aa0d-00e098032b8c'
TAINT_UNSIGNED_MODULE = 1 << 13


def _read(path):
    try:
        with open(path, 'rb') as f:
            return f.read()
    except OSError:
        return None


def _text(path):
    data = _read(path)
    return data.decode(errors='replace').strip() if data is not None else None


def cmdline():
    return (_text('/proc/cmdline') or '').split()


def uefi():
    return os.path.isdir('/sys/firmware/efi')


def secure_boot():
    """True on, False off (no UEFI, or firmware without Secure Boot: the variable isn't there), None unknown"""
    if not uefi():
        return False
    path = f'/sys/firmware/efi/efivars/SecureBoot-{EFI_GLOBAL}'
    if not os.path.exists(path):
        return False
    data = _read(path)
    if data is None or len(data) < 5:  # four bytes of attributes, then the value
        return None
    return data[4] == 1


def tpm2():
    return _text('/sys/class/tpm/tpm0/tpm_version_major') == '2'


def unsigned_modules():
    tainted = _text('/proc/sys/kernel/tainted')
    return bool(tainted and tainted.isdigit() and int(tainted) & TAINT_UNSIGNED_MODULE)


def iommu():
    """True: on, and no group passes devices straight through"""
    try:
        if not os.listdir('/sys/class/iommu'):
            return False
    except OSError:
        return False
    types = {_text(path) for path in glob.glob('/sys/kernel/iommu_groups/*/type')}
    return bool(types) and 'identity' not in types


def lockdown():
    """True: integrity (or confidentiality), False: none, None: not readable"""
    text = _text('/sys/kernel/security/lockdown')
    if text is None:
        return None
    return '[integrity]' in text or '[confidentiality]' in text


def kexec_off():
    return _text('/proc/sys/kernel/kexec_load_disabled') == '1'


def bpf_lsm():
    text = _text('/sys/kernel/security/lsm')
    if text is None:
        return None
    return 'bpf' in text.split(',')


def kargs_active():
    args = cmdline()
    return all(arg in args for arg in KARGS)


def checks():
    """(key, ok) for each thing on Epic's list, in the order shown; ok None: couldn't be read"""
    sb = secure_boot()
    return [
        ('uefi', uefi()),
        ('secure_boot', sb),
        ('tpm', tpm2()),
        ('signed', not unsigned_modules()),
        ('iommu', iommu()),
        ('lockdown', lockdown()),
        ('kexec', kexec_off()),
        ('bpf', bpf_lsm()),
    ]


def ready():
    return all(ok for _, ok in checks())
