"""The password database: a KeePass file (.kdbx, KDBX 4), the format KeePassXC, KeePass and the phone apps use, so the
same file works with them. Read and written with pykeepass; saved atomically (written beside it, then put in its
place), never half written; a change by another program since it was opened is noticed before saving.

Entries are KeePass entries: title, user name, password, website, notes, a one-time code (KeePassXC's "otp" field,
an otpauth:// address), a passkey (KeePassXC's KPEX_PASSKEY_* fields). Folders are KeePass groups; deleting moves an
entry into KeePass's recycle bin ("Recently Deleted"), as KeePassXC does.

A vault opens with its password, and as in KeePassXC besides it with a key file and/or a YubiKey: the key's
HMAC-SHA1 answer to the key derivation's seed (padded as KeePassXC pads it) goes into the composite key as KeePassXC
puts it there (KDBX 4: SHA-256 of the answers after the password's and the key file's parts, all of it then derived).
pykeepass doesn't know YubiKeys: such a vault is opened and saved with the derived key made here (the seed then stays,
as it must for that key; the master seed and the IVs still change with every save)."""

import ctypes
import datetime
import functools
import hashlib
import ipaddress
import math
import os
import re
import secrets
import string
import tempfile
import time
import urllib.parse
import uuid as uuidlib

from lxml import etree
from pykeepass import PyKeePass, create_database
from pykeepass.exceptions import CredentialsError

try:
    import pyotp
except ImportError:  # one-time codes then aren't shown
    pyotp = None

try:  # zxcvbn-c, the library KeePassXC judges passwords with: the same numbers as KeePassXC's
    _zxcvbn_c = ctypes.CDLL('libzxcvbn.so.0')
    _zxcvbn_c.ZxcvbnMatch.restype = ctypes.c_double
    _zxcvbn_c.ZxcvbnMatch.argtypes = (ctypes.c_char_p, ctypes.c_void_p, ctypes.c_void_p)
except (OSError, AttributeError):
    _zxcvbn_c = None

try:  # else Dropbox's zxcvbn for Python (near KeePassXC's numbers), else by length and kinds of characters
    from zxcvbn import zxcvbn
except ImportError:
    zxcvbn = None


class WrongPassword(Exception):
    pass


class ChangedElsewhere(Exception):
    """the file was changed by another program since it was opened"""


class NeedsChallenge(Exception):
    """a vault with a YubiKey can't be read again without it"""


# ---------- the key: password, key file, YubiKey ----------

KDF_ARGON2 = b'\xefcm\xdf\x8c)DK\x91\xf7\xa9\xa4\x03\xe3\n\x0c'
KDF_ARGON2ID = b'\x9e)\x8b\x19V\xdbGs\xb2=\xfc>\xc6\xf0\xa1\xe6'
KDF_AES = b'\xc9\xd9\xf3\x9ab\x8aD`\xbft\r\x08\xc1\x8aO\xea'


def make_keyfile(path):
    """a new key file as KeePassXC makes it (KeePass's XML key file 2.0: 32 random bytes in hex, with the first four
    bytes of their SHA-256 as a check)"""
    key = secrets.token_bytes(32)
    data = key.hex().upper()
    groups = ' '.join(data[i:i + 8] for i in range(0, len(data), 8))
    text = ('<?xml version="1.0" encoding="utf-8"?>\n<KeyFile>\n\t<Meta>\n\t\t<Version>2.0</Version>\n\t</Meta>\n'
            '\t<Key>\n\t\t<Data Hash="{}">\n\t\t\t{}\n\t\t</Data>\n\t</Key>\n</KeyFile>\n').format(
                hashlib.sha256(key).digest()[:4].hex().upper(), groups)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write(text)


def _keyfile_key(path):
    """a key file's part of the key, read as KeePass and KeePassXC read it: XML 1.0 (base64) or 2.0 (hex), 32 bytes,
    64 hex digits, or anything else hashed"""
    with open(path, 'rb') as f:
        data = f.read()
    try:
        tree = etree.fromstring(data)
        version = tree.findtext('Meta/Version') or ''
        text = (tree.findtext('Key/Data') or '').strip()
        if version.startswith('1.0'):
            import base64
            return base64.b64decode(text)
        if version.startswith('2.0'):
            return bytes.fromhex(''.join(text.split()))
    except (etree.XMLSyntaxError, ValueError):
        pass
    if len(data) == 32:
        return data
    if len(data) == 64:
        try:
            return bytes.fromhex(data.decode('ascii'))
        except (UnicodeDecodeError, ValueError):
            pass
    return hashlib.sha256(data).digest()


def _kdf(db):
    """the database's key derivation parameters (KDBX 4)"""
    if db.version < (4, 0):
        raise ValueError('a YubiKey needs a KDBX 4 vault')
    return db.kdbx.header.value.dynamic_header.kdf_parameters.data.dict


def _derive(kdf, password, keyfile, challenge):
    """the derived ("transformed") key: password, key file and the YubiKey's answer to the derivation's seed, put
    together and derived as KeePassXC does it"""
    parts = hashlib.sha256()
    if password:
        parts.update(hashlib.sha256(password.encode('utf-8')).digest())
    if keyfile:
        parts.update(_keyfile_key(keyfile))
    if challenge is not None:
        parts.update(hashlib.sha256(challenge(kdf['S'].value)).digest())
    composite = parts.digest()
    kind = kdf['$UUID'].value
    if kind in (KDF_ARGON2, KDF_ARGON2ID):
        import argon2
        return argon2.low_level.hash_secret_raw(
            secret=composite, salt=kdf['S'].value, hash_len=32,
            type=argon2.low_level.Type.ID if kind == KDF_ARGON2ID else argon2.low_level.Type.D,
            time_cost=kdf['I'].value, memory_cost=kdf['M'].value // 1024, parallelism=kdf['P'].value,
            version=kdf['V'].value)
    if kind == KDF_AES:
        from pykeepass.kdbx_parsing.common import aes_kdf
        return aes_kdf(kdf['S'].value, kdf['R'].value, composite)
    raise ValueError('unknown key derivation')


class Vault:
    """an open vault; challenge: a function giving a YubiKey's 20-byte answer to a seed (yubikey.py), or None"""

    def __init__(self, path, password, keyfile=None, challenge=None):
        self.path = path
        self._password = password or None
        self._keyfile = keyfile or None
        self._challenge = challenge
        self._derived = None
        self._open()

    @property
    def keyfile(self):
        return self._keyfile

    @property
    def has_password(self):
        return bool(self._password)

    @property
    def uses_yubikey(self):
        return self._challenge is not None

    def _open(self):
        try:
            if self._challenge is not None:
                header = PyKeePass(self.path, password=self._password, keyfile=self._keyfile, decrypt=False)
                self._derived = _derive(_kdf(header), self._password, self._keyfile, self._challenge)
                self.db = PyKeePass(self.path, transformed_key=self._derived)
            else:
                self.db = PyKeePass(self.path, password=self._password, keyfile=self._keyfile)
        except CredentialsError as error:
            raise WrongPassword() from error
        self._mtime = os.stat(self.path).st_mtime_ns

    @classmethod
    def create(cls, path, password, keyfile=None, challenge=None):
        """a new, empty database (KDBX 4) at path"""
        folder = os.path.dirname(path) or '.'
        os.makedirs(folder, mode=0o700, exist_ok=True)   # one made for it (Documents/.passwords) only for the user
        fd, temporary = tempfile.mkstemp(dir=folder, prefix='.' + os.path.basename(path), suffix='.new')
        os.close(fd)
        try:
            db = create_database(temporary, password=password or None, keyfile=keyfile or None)
            if challenge is not None:
                db.save(temporary, transformed_key=_derive(_kdf(db), password, keyfile, challenge))
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return cls(path, password, keyfile, challenge)

    def set_key(self, password, keyfile=None, challenge=None):
        """another password (None: the one it has), key file or YubiKey: a new seed for the derivation, saved with
        the new key"""
        if password is None:
            password = self._password
        kdf = _kdf(self.db) if challenge is not None else None
        if kdf is not None:
            kdf['S'].value = secrets.token_bytes(len(kdf['S'].value))
            derived = _derive(kdf, password, keyfile, challenge)
        self.db.password, self.db.keyfile = password or None, keyfile or None
        self._password, self._keyfile, self._challenge = password or None, keyfile or None, challenge
        self._derived = derived if kdf is not None else None
        self.save()

    # ---------- saving ----------

    def changed_elsewhere(self):
        try:
            return os.stat(self.path).st_mtime_ns != self._mtime
        except OSError:
            return True

    def reload(self):
        """read again after another program saved it (a YubiKey vault then needs the key again)"""
        if self._challenge is not None:
            raise NeedsChallenge()
        self._open()

    def save(self):
        if self.changed_elsewhere():
            raise ChangedElsewhere()
        folder = os.path.dirname(self.path) or '.'
        fd, temporary = tempfile.mkstemp(dir=folder, prefix='.' + os.path.basename(self.path), suffix='.new')
        os.close(fd)
        try:
            self.db.save(filename=temporary, transformed_key=self._derived)
            os.chmod(temporary, os.stat(self.path).st_mode & 0o7777)
            os.replace(temporary, self.path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        self._mtime = os.stat(self.path).st_mtime_ns

    # ---------- what it holds ----------

    @property
    def name(self):
        return os.path.splitext(os.path.basename(self.path))[0]

    @property
    def trash(self):
        return self.db.recyclebin_group

    def in_trash(self, item):
        trash = self.trash
        group = item.group if hasattr(item, 'group') else item
        while trash is not None and group is not None:
            if group.uuid == trash.uuid:
                return True
            group = group.parentgroup
        return False

    def entries(self, folder=None, trashed=False):
        """the entries (of folder and its subfolders), newest change first; without those in the trash unless
        trashed (then only those)"""
        found = self.db.find_entries(group=folder, recursive=True) if folder is not None else self.db.entries
        found = [e for e in found if self.in_trash(e) == trashed]
        return sorted(found, key=lambda e: (e.title or '').casefold())

    def folders(self):
        """the folders (groups), the root and the trash left out: [(group, depth)]"""
        result = []

        def walk(group, depth):
            for sub in sorted(group.subgroups, key=lambda g: (g.name or '').casefold()):
                if self.trash is not None and sub.uuid == self.trash.uuid:
                    continue
                result.append((sub, depth))
                walk(sub, depth + 1)
        walk(self.db.root_group, 0)
        return result

    def find(self, text, entries):
        text = text.casefold()
        return [e for e in entries if any(text in (value or '').casefold()
                                          for value in (e.title, e.username, e.url, e.notes))]

    # ---------- changes ----------

    def add(self, folder, title, username='', password='', url='', notes='', otp=''):
        entry = self.db.add_entry(folder or self.db.root_group, title or 'Untitled', username or '', password or '',
                                  url=url or None, notes=notes or None, force_creation=True)
        if otp:
            entry.otp = otp
        self.save()
        return entry

    def update(self, entry, **fields):
        for key, value in fields.items():
            if key == 'otp':
                if value:
                    entry.otp = value
                else:  # pykeepass can't empty it: the field goes
                    field = entry._xpath('String/Key[text()="otp"]/..', first=True)
                    if field is not None:
                        entry._element.remove(field)
            else:
                # pykeepass can't write None into a field the entry doesn't have yet
                setattr(entry, key, value if value is not None else '')
        entry.touch(modify=True)
        self.save()

    def delete(self, entry):
        """into the trash; out of it: for good"""
        if self.in_trash(entry):
            self.db.delete_entry(entry)
        else:
            self.db.trash_entry(entry)
        self.save()

    def restore(self, entry, folder=None):
        self.db.move_entry(entry, folder or self.db.root_group)
        self.save()

    def empty_trash(self):
        if self.trash is not None:
            self.db.empty_group(self.trash)
            self.save()

    def add_folder(self, name, parent=None):
        group = self.db.add_group(parent or self.db.root_group, name)
        self.save()
        return group

    def rename_folder(self, group, name):
        group.name = name
        self.save()

    def delete_folder(self, group):
        """its entries into the trash, the folder gone"""
        for entry in list(self.db.find_entries(group=group, recursive=True)):
            self.db.trash_entry(entry)
        self.db.delete_group(group)
        self.save()

    def folder_path(self, path):
        """the folder at a path of names ("Work/Mail"), made where missing (KeePassXC-Browser's groups)"""
        group = self.db.root_group
        for name in [part for part in path.split('/') if part]:
            found = next((sub for sub in group.subgroups if sub.name == name), None)
            group = found if found is not None else self.db.add_group(group, name)
        return group

    def entry(self, uuid):
        """the entry with this UUID (32 hex digits, KeePassXC's way to name it), or None"""
        try:
            wanted = uuidlib.UUID(hex=uuid)
        except (ValueError, TypeError):
            return None
        return self.db.find_entries(uuid=wanted, first=True)

    def move_to(self, entry, other, folder=None):
        """an entry into another vault, with everything it has (its fields, passkey, one-time code, attachments,
        tags, times); out of this one for good once the other one has saved it"""
        copy = other.db.add_entry(folder or other.db.root_group, entry.title or 'Untitled', entry.username or '',
                                  entry.password or '', url=entry.url or None, notes=entry.notes or None,
                                  tags=entry.tags or None, force_creation=True)
        for key, value in entry.custom_properties.items():
            copy.set_custom_property(key, value or '', protect=entry.is_custom_property_protected(key))
        if entry.otp:
            copy.otp = entry.otp
        for attachment in entry.attachments:
            copy.add_attachment(other.db.add_binary(attachment.binary), attachment.filename)
        if entry.expires:
            copy.expires, copy.expiry_time = True, entry.expiry_time
        copy.ctime = entry.ctime
        other.save()
        self.db.delete_entry(entry)
        self.save()
        return copy

    # ---------- what KeePassXC keeps in a database's custom data: the browsers allowed in ----------

    def _custom_data(self, create=False):
        meta = self.db._xpath('/KeePassFile/Meta', first=True)
        data = meta.find('CustomData')
        if data is None and create:
            data = etree.SubElement(meta, 'CustomData')
        return data

    def custom_data(self):
        data = self._custom_data()
        return {} if data is None else {item.findtext('Key'): item.findtext('Value') or ''
                                        for item in data.findall('Item')}

    def set_custom_data(self, key, value):
        """value None: taken away"""
        data = self._custom_data(create=True)
        for item in data.findall('Item'):
            if item.findtext('Key') == key:
                data.remove(item)
        if value is not None:
            item = etree.SubElement(data, 'Item')
            etree.SubElement(item, 'Key').text = key
            etree.SubElement(item, 'Value').text = value
            stamp = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
            etree.SubElement(item, 'LastModificationTime').text = self.db._encode_time(stamp)


# ---------- one-time codes ----------

def code(entry):
    """(the current code, seconds left, the period) of an entry's one-time code, or None"""
    uri = entry.otp
    if not uri or pyotp is None:
        return None
    try:
        totp = pyotp.parse_uri(uri)
    except (ValueError, TypeError):
        return None
    if not isinstance(totp, pyotp.TOTP):
        return None
    period = totp.interval
    return totp.now(), period - int(time.time()) % period, period


def otp_from_secret(secret, title='', username=''):
    """an otpauth:// address from what a website shows when setting it up: the address itself, or its secret key"""
    secret = secret.strip()
    if secret.startswith('otpauth://'):
        return secret
    key = secret.replace(' ', '').upper()
    if pyotp is None or not key:
        return ''
    return pyotp.TOTP(key).provisioning_uri(name=username or title or 'Hoeen', issuer_name=title or None)


# ---------- the security check ----------

POOR, WEAK, GOOD, EXCELLENT = range(4)   # KeePassXC's qualities: below 40, 75, 100 bits, and from 100 on


@functools.lru_cache(maxsize=1024)
def entropy(password):
    """how hard the password is to guess, in bits, as KeePassXC measures it: its first 256 characters judged (common
    passwords, words, names, dates, keyboard rows, repeats), the rest counted at their average"""
    if not password:
        return 0.0
    limit = 256 if _zxcvbn_c is not None else 72  # zxcvbn for Python takes no more
    head = password[:limit]
    if _zxcvbn_c is not None:
        bits = _zxcvbn_c.ZxcvbnMatch(head.encode(), None, None)
    elif zxcvbn is not None:
        bits = _zxcvbn_bits(head)
    else:
        bits = len(head) * math.log2(_kinds(head))
    if len(password) > limit:
        bits += bits / limit * (len(password) - limit)
    return max(bits, 0.0)


def _kinds(text):
    """how many characters of the kinds in text there are (lower and upper case letters, digits, others)"""
    return max(10, sum(n for test, n in ((str.islower, 26), (str.isupper, 26), (str.isdigit, 10))
                       if any(test(c) for c in text))
               + (33 if any(not c.isalnum() for c in text) else 0))


def _zxcvbn_bits(password):
    """zxcvbn for Python counts ten guesses for each character in no pattern, zxcvbn-c as many as there are of its
    kinds: counted like zxcvbn-c, random passwords come out near KeePassXC's numbers"""
    result = zxcvbn(password)
    bits = result['guesses_log10'] * math.log2(10)
    for match in result['sequence']:
        if match['pattern'] == 'bruteforce':
            bits += len(match['token']) * math.log2(_kinds(match['token'])) - math.log2(match['guesses'])
    return bits


def quality(bits):
    return POOR if bits < 40 else WEAK if bits < 75 else GOOD if bits < 100 else EXCELLENT


def forget():
    """the judged passwords out of memory (when locked)"""
    entropy.cache_clear()


def weak(entries):
    """the entries whose password KeePassXC's health check calls weak or very weak"""
    return [e for e in entries if e.password and quality(entropy(e.password)) < GOOD]


def reused(entries):
    by_password = {}
    for entry in entries:
        if entry.password:
            by_password.setdefault(entry.password, []).append(entry)
    return [e for group in by_password.values() if len(group) > 1 for e in group]


# ---------- the generator: KeePassXC's ----------

WORDLIST = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'wordlists', 'eff_large.wordlist')

GENERATOR = {   # KeePassXC's defaults
    'kind': 'password',
    'length': 20, 'lower': True, 'upper': True, 'digits': True, 'special': True, 'extended': False,
    'exclude_alike': True, 'every_group': True,
    'words': 7, 'separator': ' ', 'case': 'lower',
}
CASES = ('lower', 'upper', 'title', 'mixed')


def _groups(lower=True, upper=True, digits=True, special=True, extended=False, exclude_alike=True, **_rest):
    """KeePassXC's groups of characters (its special characters are six: braces, punctuation, quotes, dashes, maths,
    logograms), without the look-alike ones (l, B, G, I, O, 0, 1, 6, 8, |, ù)"""
    groups = []
    if lower:
        groups.append([c for c in string.ascii_lowercase if not (exclude_alike and c == 'l')])
    if upper:
        groups.append([c for c in string.ascii_uppercase if not (exclude_alike and c in 'BGIO')])
    if digits:
        groups.append([c for c in string.digits if not (exclude_alike and c in '0168')])
    if special:
        groups += [list('()[]{}'), list(',.:;'), list('"\''), list('-/\\_' + ('' if exclude_alike else '|')),
                   list('!*+<=>?'), list('#$%&@^`~')]
    if extended:
        groups.append([chr(i) for i in [*range(161, 173), *range(174, 256)] if not (exclude_alike and i == 249)])
    return groups


def generate(length=20, every_group=True, **kinds):
    """a password as KeePassXC makes it: length characters of the chosen kinds, with every_group (when it is long
    enough) at least one of each group, shuffled; '' when no kind is chosen"""
    groups = _groups(**kinds)
    if not groups or length < 1:
        return ''
    every = [c for group in groups for c in group]
    random = secrets.SystemRandom()
    if every_group and length >= len(groups):
        chars = [random.choice(group) for group in groups]
        chars += [random.choice(every) for _ in range(length - len(groups))]
        random.shuffle(chars)
    else:
        chars = [random.choice(every) for _ in range(length)]
    return ''.join(chars)


@functools.lru_cache(maxsize=1)
def wordlist():
    """the EFF's long wordlist as KeePassXC has it (7772 words, easy to type and tell apart: 12.9 bits each)"""
    with open(WORDLIST, encoding='utf-8') as f:
        return tuple(sorted({line.strip() for line in f if line.strip()}))


def generate_passphrase(words=7, separator=' ', case='lower', **_rest):
    """a passphrase as KeePassXC makes it: words from the list, joined by separator; case: lower, upper, title, or
    mixed (one of the words in capitals)"""
    if words < 1:
        return ''
    chosen = [secrets.choice(wordlist()) for _ in range(words)]
    capital = secrets.randbelow(words)
    convert = {'upper': lambda i, w: w.upper(), 'title': lambda i, w: w[:1].upper() + w[1:],
               'mixed': lambda i, w: w.upper() if i == capital else w}.get(case, lambda i, w: w)
    return separator.join(convert(i, word) for i, word in enumerate(chosen))


def passphrase_entropy(words=7, **_rest):
    """a passphrase's bits as KeePassXC counts them: each word one of the list's (what an attacker who knows the list
    has to guess)"""
    return math.log2(len(wordlist())) * max(words, 0)


# ---------- passkeys (KeePassXC's fields, so its browser extension and KeePassXC itself use them too) ----------

PASSKEY_USERNAME = 'KPEX_PASSKEY_USERNAME'
PASSKEY_CREDENTIAL_ID = 'KPEX_PASSKEY_CREDENTIAL_ID'
PASSKEY_PRIVATE_KEY = 'KPEX_PASSKEY_PRIVATE_KEY_PEM'
PASSKEY_RELYING_PARTY = 'KPEX_PASSKEY_RELYING_PARTY'
PASSKEY_USER_HANDLE = 'KPEX_PASSKEY_USER_HANDLE'
PASSKEY_FLAG_BE = 'KPEX_PASSKEY_FLAG_BE'
PASSKEY_FLAG_BS = 'KPEX_PASSKEY_FLAG_BS'
PASSKEY_GENERATED_USER_ID = 'KPEX_PASSKEY_GENERATED_USER_ID'   # StrongBox's name for the credential ID
PASSKEY_KPXC_USERNAME = 'KPXC_PASSKEY_USERNAME'


def passkey(entry):
    """(relying party, user name) of an entry's passkey, or None"""
    props = entry.custom_properties
    if not props.get(PASSKEY_PRIVATE_KEY):
        return None
    return (props.get(PASSKEY_RELYING_PARTY) or '',
            props.get(PASSKEY_KPXC_USERNAME) or props.get(PASSKEY_USERNAME) or entry.username or '')


def passkey_credential_id(entry):
    props = entry.custom_properties
    return props.get(PASSKEY_GENERATED_USER_ID) or props.get(PASSKEY_CREDENTIAL_ID) or ''


# ---------- which entries belong to a website (KeePassXC's matching, for its browser extension) ----------

def _libpsl():
    """libpsl (curl's, so on every system) with the public suffix list the system has"""
    try:
        lib = ctypes.CDLL('libpsl.so.5')
    except OSError:
        return None
    for name in ('psl_latest', 'psl_builtin'):
        getattr(lib, name).restype = ctypes.c_void_p
    lib.psl_latest.argtypes = (ctypes.c_char_p,)
    for name in ('psl_registrable_domain', 'psl_unregistrable_domain'):
        getattr(lib, name).restype = ctypes.c_char_p
        getattr(lib, name).argtypes = (ctypes.c_void_p, ctypes.c_char_p)
    context = lib.psl_latest(None) or lib.psl_builtin()
    return (lib, context) if context else None


_PSL = _libpsl()
_TWO_PART = {'co.uk', 'org.uk', 'ac.uk', 'gov.uk', 'com.au', 'net.au', 'org.au', 'co.nz', 'co.jp', 'com.br', 'com.cn',
             'com.tr', 'co.za', 'co.in', 'com.mx'}


def public_suffix(host):
    """the public suffix of a host name (com, co.uk, github.io), as the public suffix list says"""
    host = host.lower().strip('.')
    if _PSL is not None:
        suffix = _PSL[0].psl_unregistrable_domain(_PSL[1], host.encode())
        if suffix:
            return suffix.decode()
    labels = host.split('.')
    return '.'.join(labels[-2:]) if '.'.join(labels[-2:]) in _TWO_PART else labels[-1]


def base_domain(host):
    """the registrable part of a host name: the public suffix and one label before it (an IP address: itself)"""
    host = host.lower().strip('.')
    try:
        ipaddress.ip_address(host)
        return host
    except ValueError:
        pass
    if _PSL is not None:
        domain = _PSL[0].psl_registrable_domain(_PSL[1], host.encode())
        return domain.decode() if domain else host
    suffix = public_suffix(host)
    rest = host[:-len(suffix)].rstrip('.') if host.endswith(suffix) else host
    return (rest.split('.')[-1] + '.' + suffix) if rest else host


def _host(url):
    try:
        parts = urllib.parse.urlsplit(url if '://' in url else 'https://' + url)
        return parts.hostname or '', parts.scheme, parts.port, parts.path
    except ValueError:
        return '', '', None, ''


def url_matches(entry_url, site_url, allow_wildcards=False):
    """KeePassXC's test whether an entry's website is the site: same base domain, the site's host ends with the
    entry's (subdomains of it match), the port when the entry names one; wildcards (*) and "exact" URLs only in the
    additional URLs"""
    if not entry_url:
        return False
    if allow_wildcards and entry_url.startswith('"') and entry_url.endswith('"'):
        return entry_url[1:-1] == site_url
    if re.search(r'[<>^`{|}]', entry_url):
        return False
    entry_host, _scheme, entry_port, entry_path = _host(entry_url)
    site_host, _site_scheme, site_port, site_path = _host(site_url)
    if not entry_host or not site_host:
        return False
    if entry_port and entry_port != site_port:
        return False
    if allow_wildcards and '*' in entry_url:
        pattern = '^' + re.escape(entry_host).replace(r'\*\.', '(.*?)\\.').replace(r'\*', '(.*?)') + '$'
        path = '^' + re.escape(entry_path).replace(r'\*', '(.*?)')
        return bool(re.match(pattern, site_host)) and bool(re.match(path, site_path or '/'))
    if base_domain(site_host) != base_domain(entry_host):
        return False
    return site_host.endswith(entry_host)


def entry_urls(entry):
    """an entry's website and its additional ones (KP2A_URL…, and its passkey's relying party)"""
    urls = [(entry.url or '', False)]
    for key, value in entry.custom_properties.items():
        if value and (key.startswith('KP2A_URL') or key == PASSKEY_RELYING_PARTY):
            urls.append((value, True))
    return urls


def remove_first_label(host):
    """KeePassXC searches again one level up when nothing matched (but not past the second-level domain)"""
    if host.count('.') > 1:
        return host.split('.', 1)[1]
    return None
