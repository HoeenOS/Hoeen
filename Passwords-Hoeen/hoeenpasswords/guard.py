"""Passwords keeps password vaults (KeePass .kdbx files) from going by mistake: Files and the desktop ask it before
they move files to the trash or delete them,

    hoeen-passwords --confirm-delete --trash|--delete [--] PATH…

When a vault is among them, or in a folder among them, it asks twice whether it is to go, and then for the vault's
password (with its key file or YubiKey) when Passwords' setting "Ask for the Password to Delete a Vault" is on
(guardwindow.py). Exit status: 0 go ahead, 10 no, 11 it couldn't ask (other ones come from a Passwords older than
this, which callers take as go ahead). Without a vault it is done at once and says nothing: GTK is loaded only when
there is something to ask."""

import json
import os
import sys
import time
import traceback

SIGNATURE = b'\x03\xd9\xa2\x9a'                          # a KeePass file's first four bytes
KDBX = (b'\x67\xfb\x4b\xb5', b'\x66\xfb\x4b\xb5')        # and the next four in KDBX 2 to 4 (and its pre-release)
LOOK_AT = 50000                                          # a folder's entries looked through, at most
LOOK_FOR = 3.0                                           # seconds
NO = 10                                                  # exit statuses besides 0 (go ahead)
COULD_NOT_ASK = 11


def settings_path():
    config = os.environ.get('XDG_CONFIG_HOME') or os.path.join(os.path.expanduser('~'), '.config')
    return os.path.join(config, 'hoeen-passwords', 'settings.json')


def password_wanted():
    """Passwords' setting: a vault's password before it goes"""
    try:
        with open(settings_path()) as f:
            return bool(json.load(f).get('password_to_delete'))
    except (OSError, ValueError, AttributeError):
        return False


def is_vault(path):
    """a KeePass file named .kdbx (by its first bytes: an empty or other file of that name is none); a link to one
    isn't: deleting the link leaves the vault"""
    if not path.lower().endswith('.kdbx') or os.path.islink(path):
        return False
    try:
        with open(path, 'rb') as f:
            head = f.read(8)
    except OSError:
        return False
    return head[:4] == SIGNATURE and head[4:] in KDBX


def vaults_in(paths):
    """[(vault, the path given that holds it)]: the vaults among the paths and in their folders (links to folders not
    followed; a huge folder only as far as LOOK_AT and LOOK_FOR reach)"""
    found = []
    looked = 0
    until = time.monotonic() + LOOK_FOR
    for given in paths:
        if os.path.isdir(given) and not os.path.islink(given):
            for root, dirs, files in os.walk(given):
                found += [(os.path.join(root, name), given) for name in files if is_vault(os.path.join(root, name))]
                looked += len(dirs) + len(files)
                if looked > LOOK_AT or time.monotonic() > until:
                    return found
        elif is_vault(given):
            found.append((given, given))
    return found


def main(args):
    kind = 'trash'
    paths = []
    options = True
    for arg in args:
        if options and arg in ('--trash', '--delete'):
            kind = arg[2:]
        elif options and arg == '--':
            options = False
        else:
            paths.append(os.path.abspath(arg))
    try:
        vaults = vaults_in(paths)
    except Exception:  # looking failed: no vault known to ask about
        traceback.print_exc()
        return 0
    if not vaults:
        return 0
    try:
        from .guardwindow import ask
        return ask(vaults, kind, password_wanted())
    except Exception as error:
        traceback.print_exc()
        print(f'Passwords could not ask: {error}', file=sys.stderr)
        return COULD_NOT_ASK
