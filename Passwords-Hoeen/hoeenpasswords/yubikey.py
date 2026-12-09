"""YubiKeys as a second key for a vault, as KeePassXC uses them: a slot set up for HMAC-SHA1 challenge-response
(slot 2 by KeePassXC's guide; `ykman otp chalresp --generate 2` sets one up) answers the vault's seed. The challenge is
padded to 64 bytes the way KeePassXC pads it (PKCS #7), so the same key opens the same vault in both apps.

Talks to the keys with Yubico's yubikit (yubikey-manager): over their OTP interface (USB HID, which the udev rules of
ykpers or yubikey-manager let the logged-in user use), else over smart card (pcscd). Without yubikit there are none."""

import importlib.util
import logging
import os

# yubikit is loaded when a key is looked for (it takes a moment); its complaints about a missing pcscd stay quiet
_yk = None
PCSCD = '/run/pcscd/pcscd.comm'


class YubiKeyError(Exception):
    pass


def available():
    return importlib.util.find_spec('ykman') is not None


def _load():
    global _yk
    if _yk is None:
        for name in ('ykman', 'yubikit', 'smartcard'):
            logging.getLogger(name).setLevel(logging.CRITICAL)
        try:
            from ykman.device import list_all_devices
            from yubikit.core.otp import OtpConnection
            from yubikit.core.smartcard import SmartCardConnection
            from yubikit.yubiotp import SLOT, YubiOtpSession
        except ImportError:
            _yk = False
            return _yk
        try:
            from yubikit.support import get_name
        except ImportError:
            get_name = None
        _yk = dict(list_all_devices=list_all_devices, OtpConnection=OtpConnection,
                   SmartCardConnection=SmartCardConnection, SLOT=SLOT, YubiOtpSession=YubiOtpSession,
                   get_name=get_name)
    return _yk


def _devices():
    yk = _load()
    if not yk:
        return []
    kinds = [yk['OtpConnection']] + ([yk['SmartCardConnection']] if os.path.exists(PCSCD) else [])
    for kind in kinds:
        try:
            found = yk['list_all_devices']([kind])
        except Exception:  # no permission, no pcscd
            found = []
        if found:
            return [(device, info, kind) for device, info in found]
    return []


def _slot(number):
    slot = _load()['SLOT']
    return slot.ONE if number == 1 else slot.TWO


def keys():
    """the YubiKeys plugged in, with their set-up slots: [{'serial', 'name', 'slots': [1, 2]}]"""
    result = []
    for device, info, kind in _devices():
        try:
            with device.open_connection(kind) as connection:
                state = _load()['YubiOtpSession'](connection).get_config_state()
                slots = [n for n in (1, 2) if state.is_configured(_slot(n))]
        except Exception:
            continue
        name = 'YubiKey'
        if _load()['get_name'] is not None:
            try:
                name = _load()['get_name'](info, device.pid.yubikey_type if device.pid else None)
            except Exception:
                pass
        result.append({'serial': info.serial, 'name': name, 'slots': slots})
    return result


def label(serial, slot, name=None):
    return f'{name or "YubiKey"} ({serial}) – Slot {slot}' if serial else f'{name or "YubiKey"} – Slot {slot}'


def challenge(serial, slot, seed, on_touch=None):
    """the key's 20-byte HMAC-SHA1 answer to seed, padded as KeePassXC pads it; on_touch() is called while the key
    waits for a touch"""
    padding = 64 - len(seed)
    block = seed + bytes([padding]) * padding if padding > 0 else seed
    devices = _devices()
    chosen = [d for d in devices if serial is None or d[1].serial == serial]
    if not chosen:
        raise YubiKeyError('not plugged in')
    device, _info, kind = chosen[0]
    touched = []

    def keepalive(status):
        if status == 2 and not touched and on_touch is not None:  # STATUS_UPNEEDED
            touched.append(True)
            on_touch()
    try:
        with device.open_connection(kind) as connection:
            session = _load()['YubiOtpSession'](connection)
            return bytes(session.calculate_hmac_sha1(_slot(slot), block, on_keepalive=keepalive))
    except Exception as error:
        raise YubiKeyError(str(error) or type(error).__name__) from error


def challenger(serial, slot, on_touch=None):
    """a function seed → answer for vault.Vault"""
    return lambda seed: challenge(serial, slot, seed, on_touch)
