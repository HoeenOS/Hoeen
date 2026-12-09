"""Passwords in the browser: KeePassXC-Browser (Firefox's and Chrome's extension for KeePassXC) talks to this app as it
talks to KeePassXC, with KeePassXC's protocol (KeePassXC 2.7's BrowserAction, BrowserService, BrowserPasskeys):
fills in user names, passwords and one-time codes on the sites they belong to, saves new and changed ones, suggests
passwords, and makes and uses passkeys.

The browser starts hoeen-passwords-proxy as its native messaging host (the manifests in data/ name it); the proxy
reaches this app over a socket in the runtime folder, a line of JSON each way, and starts the app in the background
when it doesn't run. Each browser has its own keys (X25519, NaCl's crypto_box, as the extension wants); it is let in
once the user allowed it for a vault (KeePassXC's association: its key in the vault's custom data, KPXC_BROWSER_<name>,
so KeePassXC knows it too). Entries are found in every unlocked vault the browser is let into.

The window (main.py) is asked what needs the user: letting a browser in, unlocking, making or using a passkey,
deleting an entry."""

import base64
import datetime
import hashlib
import json
import os
import secrets

from gi.repository import Gio, GLib

from . import vault

try:
    from nacl.exceptions import CryptoError
    from nacl.public import Box, PrivateKey, PublicKey
except ImportError:  # PyNaCl missing: no browser
    Box = None

VERSION = '2.7.12'      # the KeePassXC the extension takes this for: what it may ask for (passkeys from 2.7.7)
SOCKET = os.path.join(GLib.get_user_runtime_dir(), 'hoeen-passwords', 'browser.socket')
KEY_PREFIX = 'KPXC_BROWSER_'
CREATED_PREFIX = '_CREATED_'
# Passwords Hoeen as an authenticator (the AAGUID sites see; KeePassXC has its own)
AAGUID = bytes.fromhex('4a1e7d3c9b2f4e5a8c6d0f1b2e3a4c5d')

# KeePassXC's error codes (BrowserMessageBuilder.h)
DATABASE_NOT_OPENED = 1
DATABASE_HASH_NOT_RECEIVED = 2
CLIENT_PUBLIC_KEY_NOT_RECEIVED = 3
CANNOT_DECRYPT_MESSAGE = 4
ACTION_CANCELLED_OR_DENIED = 6
CANNOT_ENCRYPT_MESSAGE = 7
ASSOCIATION_FAILED = 8
ENCRYPTION_KEY_UNRECOGNIZED = 10
INCORRECT_ACTION = 12
EMPTY_MESSAGE_RECEIVED = 13
NO_URL_PROVIDED = 14
NO_LOGINS_FOUND = 15
NO_GROUPS_FOUND = 16
CANNOT_CREATE_NEW_GROUP = 17
NO_VALID_UUID_PROVIDED = 18
PASSKEYS_CREDENTIAL_IS_EXCLUDED = 21
PASSKEYS_REQUEST_CANCELED = 22
PASSKEYS_EMPTY_PUBLIC_KEY = 24
PASSKEYS_INVALID_URL_PROVIDED = 25
PASSKEYS_ORIGIN_NOT_ALLOWED = 26
PASSKEYS_DOMAIN_IS_NOT_VALID = 27
PASSKEYS_DOMAIN_RPID_MISMATCH = 28
PASSKEYS_NO_SUPPORTED_ALGORITHMS = 29
PASSKEYS_UNKNOWN_ERROR = 31
PASSKEYS_INVALID_CHALLENGE = 32
PASSKEYS_INVALID_USER_ID = 33

MESSAGES = {
    DATABASE_NOT_OPENED: 'Database not opened', DATABASE_HASH_NOT_RECEIVED: 'Database hash not available',
    CLIENT_PUBLIC_KEY_NOT_RECEIVED: 'Client public key not received',
    CANNOT_DECRYPT_MESSAGE: 'Cannot decrypt message', ACTION_CANCELLED_OR_DENIED: 'Action cancelled or denied',
    CANNOT_ENCRYPT_MESSAGE: 'Message encryption failed.',
    ASSOCIATION_FAILED: 'KeePassXC association failed, try again',
    ENCRYPTION_KEY_UNRECOGNIZED: 'Encryption key is not recognized', INCORRECT_ACTION: 'Incorrect action',
    EMPTY_MESSAGE_RECEIVED: 'Empty message received', NO_URL_PROVIDED: 'No URL provided',
    NO_LOGINS_FOUND: 'No logins found', NO_GROUPS_FOUND: 'No groups found',
    CANNOT_CREATE_NEW_GROUP: 'Cannot create new group', NO_VALID_UUID_PROVIDED: 'No valid UUID provided',
}

ES256, EDDSA, RS256 = -7, -8, -257


def available():
    return Box is not None


def b64(data):
    return base64.b64encode(data).decode()


def unb64(text):
    return base64.b64decode(text or '')


def b64url(data):
    return base64.urlsafe_b64encode(data).decode().rstrip('=')


def unb64url(text):
    text = text or ''
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))


def increment(nonce):
    """libsodium's sodium_increment: the nonce as a little-endian number, plus one"""
    data = bytearray(unb64(nonce))
    for i in range(len(data)):
        data[i] = (data[i] + 1) & 0xFF
        if data[i]:
            break
    return b64(bytes(data))


def error(action, code):
    return {'action': action, 'errorCode': str(code), 'error': MESSAGES.get(code, 'Unknown error')}


def database_hash(opened):
    """KeePassXC's name for a vault: the SHA-256 of its root folder's UUID (hex)"""
    return hashlib.sha256(opened.db.root_group.uuid.hex.encode()).hexdigest()


# ---------- CBOR, as much as a passkey needs ----------

def cbor(value):
    def head(major, n):
        if n < 24:
            return bytes([major << 5 | n])
        for size, code in ((1, 24), (2, 25), (4, 26), (8, 27)):
            if n < 1 << (8 * size):
                return bytes([major << 5 | code]) + n.to_bytes(size, 'big')
        raise ValueError('too large')
    if value is True:
        return b'\xf5'
    if value is False:
        return b'\xf4'
    if isinstance(value, int):
        return head(0, value) if value >= 0 else head(1, -1 - value)
    if isinstance(value, bytes):
        return head(2, len(value)) + value
    if isinstance(value, str):
        data = value.encode()
        return head(3, len(data)) + data
    if isinstance(value, list):
        return head(4, len(value)) + b''.join(cbor(item) for item in value)
    if isinstance(value, dict):
        return head(5, len(value)) + b''.join(cbor(k) + cbor(v) for k, v in value.items())
    raise TypeError(type(value))


# ---------- passkeys: WebAuthn as KeePassXC answers it (BrowserPasskeys, PasskeyUtils) ----------

def _is_domain(host):
    if not host or host.endswith('.') or not host.isascii():
        return False
    try:
        import ipaddress
        ipaddress.ip_address(host)
        return False
    except ValueError:
        return True


def _rp_id(origin, wanted):
    """the relying party a passkey is for: the site's own domain or a registrable domain above it"""
    host = vault._host(origin)[0]
    if not origin.startswith('https://'):
        return None, PASSKEYS_INVALID_URL_PROVIDED
    if not _is_domain(host):
        return None, PASSKEYS_DOMAIN_IS_NOT_VALID
    if not wanted:
        return host, 0
    wanted = wanted.lower()
    if wanted == host:
        return host, 0
    if not _is_domain(wanted) or not host.endswith('.' + wanted) or wanted == vault.public_suffix(wanted):
        return None, PASSKEYS_DOMAIN_RPID_MISMATCH
    return wanted, 0


def _client_data(publickey, origin, get):
    return ('{"type":"%s","challenge":"%s","origin":"%s","crossOrigin":false}'
            % ('webauthn.get' if get else 'webauthn.create', publickey.get('challenge', ''), origin))


def _extensions(publickey):
    """(the authenticator's extension data, the client's results): credProps and uvm, as KeePassXC"""
    asked = {k: v for k, v in (publickey.get('extensions') or {}).items() if k in ('credProps', 'uvm') and v}
    if not asked:
        return b'', {}
    data, results = {}, {}
    if asked.get('credProps'):
        data['credProps'] = {'rk': True}
        results['credProps'] = {'rk': True}
    if asked.get('uvm'):
        data['uvm'] = [[1, 1, 1]]
        results['uvm'] = [[1, 1, 1]]
    return cbor(data), results


def _flags(extensions, attested, be=True, bs=True):
    """UP, UV, BE, BS, AT, ED (bits 0, 2, 3, 4, 6, 7)"""
    return bytes([1 | 4 | (8 if be else 0) | (16 if bs else 0) | (64 if attested else 0)
                  | (128 if extensions else 0)])


def _new_key(alg):
    """a new private key for the algorithm: (PEM, COSE public key, SPKI public key)"""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa
    if alg == RS256:
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        numbers = key.public_key().public_numbers()
        n = numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, 'big')
        e = numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, 'big')
        cose = {1: 3, 3: RS256, -1: n, -2: e}
    elif alg == EDDSA:
        key = ed25519.Ed25519PrivateKey.generate()
        raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        cose = {1: 1, 3: EDDSA, -1: 6, -2: raw}
    else:
        key = ec.generate_private_key(ec.SECP256R1())
        numbers = key.public_key().public_numbers()
        cose = {1: 2, 3: ES256, -1: 1, -2: numbers.x.to_bytes(32, 'big'), -3: numbers.y.to_bytes(32, 'big')}
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    spki = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return pem, cbor(cose), spki


def _sign(pem, data):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa
    key = serialization.load_pem_private_key(pem.encode(), password=None)
    if isinstance(key, ec.EllipticCurvePrivateKey):
        return key.sign(data, ec.ECDSA(hashes.SHA256()))
    if isinstance(key, rsa.RSAPrivateKey):
        return key.sign(data, padding.PKCS1v15(), hashes.SHA256())
    if isinstance(key, ed25519.Ed25519PrivateKey):
        return key.sign(data)
    raise ValueError('unknown key')


def register_options(publickey, origin):
    """what a passkey is made from (KeePassXC's getCredentialCreationOptions), or an error code"""
    if not publickey:
        return None, PASSKEYS_EMPTY_PUBLIC_KEY
    if len(publickey.get('challenge') or '') < 16:
        return None, PASSKEYS_INVALID_CHALLENGE
    user = publickey.get('user') or {}
    user_id = unb64url(user.get('id'))
    if not 1 <= len(user_id) <= 64:
        return None, PASSKEYS_INVALID_USER_ID
    rp = publickey.get('rp') or {}
    rp_id, code = _rp_id(origin, rp.get('id'))
    if code:
        return None, code
    params = publickey.get('pubKeyCredParams') or []
    algs = [p.get('alg') for p in params if p.get('type') == 'public-key' and p.get('alg') in (ES256, RS256, EDDSA)]
    if params and not algs:
        return None, PASSKEYS_NO_SUPPORTED_ALGORITHMS
    data, results = _extensions(publickey)
    selection = publickey.get('authenticatorSelection') or {}
    return {'rp_id': rp_id, 'rp_name': rp.get('name') or rp_id, 'user_id': user.get('id'),
            'username': user.get('name') or '', 'alg': algs[0] if algs else ES256,
            'attachment': selection.get('authenticatorAttachment') or 'platform',
            'client_data': _client_data(publickey, origin, False), 'extensions': data, 'results': results,
            'exclude': [c.get('id') for c in publickey.get('excludeCredentials') or []]}, 0


def register(options):
    """a new passkey: (its credential, what is kept: credential ID and private key PEM)"""
    credential_id = secrets.token_bytes(32)
    pem, cose, spki = _new_key(options['alg'])
    extensions = options['extensions']
    rp_hash = hashlib.sha256(options['rp_id'].encode()).digest()
    attested = (rp_hash + _flags(extensions, True) + bytes(4) + AAGUID + len(credential_id).to_bytes(2, 'big')
                + credential_id + cose + extensions)
    attestation = cbor({'fmt': 'none', 'attStmt': {}, 'authData': attested})
    auth_data = rp_hash + _flags(extensions, False) + bytes(4) + extensions
    response = {
        'attestationObject': b64url(attestation),
        'clientDataJSON': b64url(options['client_data'].encode()),
        'clientExtensionResults': options['results'],
        'authenticatorData': b64url(auth_data),
        'publicKey': b64url(spki),
        'publicKeyAlgorithm': options['alg'],
    }
    credential = {'authenticatorAttachment': options['attachment'], 'id': b64url(credential_id),
                  'response': response, 'type': 'public-key'}
    return credential, b64url(credential_id), pem


def assertion_options(publickey, origin):
    if not publickey:
        return None, PASSKEYS_EMPTY_PUBLIC_KEY
    rp_id, code = _rp_id(origin, publickey.get('rpId'))
    if code:
        return None, code
    data, results = _extensions(publickey)
    allowed = []
    for credential in publickey.get('allowCredentials') or []:
        transports = credential.get('transports') or []
        if credential.get('type') == 'public-key' and credential.get('id') and (
                not transports or set(transports) & {'internal', 'nfc', 'usb'}):
            allowed.append(credential['id'])
    return {'rp_id': rp_id, 'client_data': _client_data(publickey, origin, True), 'extensions': data,
            'results': results, 'allowed': allowed,
            'any': not publickey.get('allowCredentials')}, 0


def assert_with(options, entry):
    props = entry.custom_properties
    be = props.get(vault.PASSKEY_FLAG_BE, '1') in ('1', 'true')
    bs = props.get(vault.PASSKEY_FLAG_BS, '1') in ('1', 'true')
    rp_hash = hashlib.sha256(options['rp_id'].encode()).digest()
    auth_data = rp_hash + _flags(options['extensions'], False, be, bs) + bytes(4) + options['extensions']
    client_data = options['client_data'].encode()
    signature = _sign(props[vault.PASSKEY_PRIVATE_KEY], auth_data + hashlib.sha256(client_data).digest())
    response = {'authenticatorData': b64url(auth_data), 'clientDataJSON': b64url(client_data),
                'clientExtensionResults': options['results'], 'signature': b64url(signature),
                'userHandle': props.get(vault.PASSKEY_USER_HANDLE, '')}
    return {'authenticatorAttachment': 'platform', 'id': vault.passkey_credential_id(entry), 'response': response,
            'type': 'public-key'}


class Client:
    """one browser (its extension's clientID): its keys for this session, whether it is let in"""

    def __init__(self):
        self.public_key = None
        self.secret = None
        self.associated = False


class BrowserService:
    """the socket the proxy connects to, and the answers. ui: the app's side (main.py's BrowserUi)"""

    def __init__(self, ui):
        self.ui = ui
        self.clients = {}
        self.connections = []
        self.service = None

    def start(self):
        if Box is None or self.service is not None:
            return False
        os.makedirs(os.path.dirname(SOCKET), mode=0o700, exist_ok=True)
        try:
            os.unlink(SOCKET)
        except FileNotFoundError:
            pass
        self.service = Gio.SocketService()
        self.service.add_address(Gio.UnixSocketAddress.new(SOCKET), Gio.SocketType.STREAM,
                                 Gio.SocketProtocol.DEFAULT, None)
        self.service.connect('incoming', self._incoming)
        self.service.start()
        return True

    def stop(self):
        if self.service is not None:
            self.service.stop()
            self.service.close()
            self.service = None
        for connection in list(self.connections):
            connection.close(None)
        self.connections.clear()

    # ---------- the proxies ----------

    def _incoming(self, _service, connection, _source):
        self.connections.append(connection)
        self.ui.connected(len(self.connections))
        stream = Gio.DataInputStream.new(connection.get_input_stream())
        self._read(connection, stream)
        return True

    def _read(self, connection, stream):
        def done(stream, result):
            try:
                line, _length = stream.read_line_finish_utf8(result)
            except GLib.Error:
                line = None
            if line is None:
                self._closed(connection)
                return
            if line.strip():
                try:
                    message = json.loads(line)
                except ValueError:
                    message = None
                if isinstance(message, dict):
                    self._handle(connection, message)
            self._read(connection, stream)
        stream.read_line_async(GLib.PRIORITY_DEFAULT, None, done)

    def _closed(self, connection):
        if connection in self.connections:
            self.connections.remove(connection)
            self.ui.connected(len(self.connections))

    def _send(self, connection, message):
        if connection not in self.connections or not message:
            return
        data = (json.dumps(message, separators=(',', ':')) + '\n').encode()
        try:
            connection.get_output_stream().write_all(data, None)
        except GLib.Error:
            self._closed(connection)

    def broadcast(self, action):
        """database-locked, database-unlocked: the extension asks again"""
        for connection in list(self.connections):
            self._send(connection, {'action': action})

    # ---------- the messages ----------

    def _handle(self, connection, message):
        client_id = message.get('clientID')
        if not client_id:
            return
        client = self.clients.setdefault(client_id, Client())
        action = message.get('action') or ''

        def reply(response):
            self._send(connection, response)
        if not action:
            reply(error(action, INCORRECT_ACTION))
            return
        if action == 'change-public-keys':
            reply(self._change_keys(client, message))
            return
        if not self.ui.vaults():
            if client.public_key is None:
                reply(error(action, CLIENT_PUBLIC_KEY_NOT_RECEIVED))
                return
            if message.get('triggerUnlock') == 'true':
                self.ui.unlock()
            reply(error(action, DATABASE_NOT_OPENED))
            return
        request = self._decrypt(client, message)
        if request is None:
            reply(error(action, CANNOT_DECRYPT_MESSAGE))
            return
        nonce = increment(message.get('nonce'))
        handler = getattr(self, '_' + action.replace('-', '_'), None)
        if handler is None:
            reply(error(action, INCORRECT_ACTION))
            return

        def answer(params=None, code=0):
            if code:
                reply(error(action, code))
            else:
                reply(self._response(client, action, nonce, params or {}))
        handler(client, request, answer)

    def _change_keys(self, client, message):
        nonce, public_key = message.get('nonce'), message.get('publicKey')
        if not nonce or not public_key:
            return error('change-public-keys', CLIENT_PUBLIC_KEY_NOT_RECEIVED)
        client.associated = False
        client.secret = PrivateKey.generate()
        try:
            client.public_key = PublicKey(unb64(public_key))
        except Exception:
            return error('change-public-keys', ENCRYPTION_KEY_UNRECOGNIZED)
        return {'action': 'change-public-keys', 'version': VERSION, 'success': 'true', 'nonce': increment(nonce),
                'publicKey': b64(bytes(client.secret.public_key))}

    def _decrypt(self, client, message):
        if client.public_key is None or not message.get('message') or not message.get('nonce'):
            return None
        try:
            plain = Box(client.secret, client.public_key).decrypt(unb64(message['message']), unb64(message['nonce']))
            request = json.loads(plain.decode())
        except (CryptoError, ValueError, UnicodeDecodeError):
            return None
        return request if isinstance(request, dict) else None

    def _response(self, client, action, nonce, params):
        body = {'version': VERSION, 'success': 'true', 'nonce': nonce}
        body.update(params)
        try:
            sealed = Box(client.secret, client.public_key).encrypt(json.dumps(body).encode(), unb64(nonce))
        except Exception:
            return error(action, CANNOT_ENCRYPT_MESSAGE)
        return {'action': action, 'message': b64(sealed.ciphertext), 'nonce': nonce}

    # ---------- which vaults the browser is let into ----------

    def _shown(self):
        """the vault shown in the window (KeePassXC's current database), else the first unlocked one"""
        return self.ui.vault() or next(iter(self.ui.vaults()), None)

    def _connected(self, request):
        """the unlocked vaults one of the request's keys lets the browser into: [(vault, key name)]"""
        found = []
        keys = [(k.get('id'), k.get('key')) for k in request.get('keys') or [] if isinstance(k, dict)]
        for opened in self.ui.vaults():
            data = opened.custom_data()
            for name, key in keys:
                if name and key and data.get(KEY_PREFIX + name) == key:
                    found.append((opened, name))
                    break
        return found

    def _get_databasehash(self, client, request, answer):
        shown = self._shown()
        if shown is None:
            answer(code=DATABASE_HASH_NOT_RECEIVED)
            return
        answer({'hash': database_hash(shown)})

    def _associate(self, client, request, answer):
        key, id_key = request.get('key'), request.get('idKey')
        shown = self._shown()
        if not key or client.public_key is None or key != b64(bytes(client.public_key)) or shown is None:
            answer(code=ASSOCIATION_FAILED)
            return

        def allowed(name):
            if not name or shown not in self.ui.vaults():
                answer(code=ACTION_CANCELLED_OR_DENIED)
                return
            shown.set_custom_data(KEY_PREFIX + name, id_key or key)
            shown.set_custom_data(CREATED_PREFIX + name, datetime.datetime.now().strftime('%x %X'))
            if not self.ui.save(shown):
                answer(code=ACTION_CANCELLED_OR_DENIED)
                return
            client.associated = True
            answer({'hash': database_hash(shown), 'id': name})
        self.ui.ask_association(shown, allowed)

    def _test_associate(self, client, request, answer):
        name, key = request.get('id'), request.get('key')
        shown = self._shown()
        if not name or not key or shown is None:
            answer(code=DATABASE_NOT_OPENED)
            return
        if not any(opened.custom_data().get(KEY_PREFIX + name) == key for opened in self.ui.vaults()):
            answer(code=ASSOCIATION_FAILED)
            return
        client.associated = True
        answer({'hash': database_hash(shown), 'id': name})

    # ---------- passwords ----------

    def _search(self, request, url, passkeys=False):
        """the entries of the connected vaults that belong to url (KeePassXC's search: one domain level up when
        nothing matched): [(vault, entry)]"""
        found = []
        connected = self._connected(request)
        host = vault._host(url)[0]
        candidate = url
        while True:
            for opened, _name in connected:
                for entry in opened.entries():
                    if passkeys:
                        hit = (vault.passkey(entry) or ('',))[0] == host
                    else:
                        hit = any(vault.url_matches(u, candidate, wildcards) for u, wildcards in vault.entry_urls(entry))
                    if hit:
                        found.append((opened, entry))
            if found or passkeys:
                return found
            parts = vault._host(candidate)
            up = vault.remove_first_label(parts[0])
            if up is None:
                return found
            candidate = candidate.replace(parts[0], up, 1)

    def _entry_json(self, entry):
        result = {'login': entry.username or '', 'password': entry.password or '', 'name': entry.title or '',
                  'uuid': entry.uuid.hex, 'group': entry.group.name or ''}
        code = vault.code(entry)
        if code:
            result['totp'] = code[0]
        if entry.expired:
            result['expired'] = 'true'
        result['stringFields'] = [{key: value} for key, value in entry.custom_properties.items()
                                  if key.startswith('KPH: ')]
        return result

    def _get_logins(self, client, request, answer):
        if not client.associated:
            answer(code=ASSOCIATION_FAILED)
            return
        url = request.get('url')
        if not url:
            answer(code=NO_URL_PROVIDED)
            return
        found = [entry for _opened, entry in self._search(request, url) if not entry.expired]
        if not found:
            answer(code=NO_LOGINS_FOUND)
            return
        host = vault._host(url)[0]
        # the best match first: the entry naming exactly this host, then by title
        found.sort(key=lambda e: (vault._host(e.url or '')[0] != host, (e.title or '').casefold()))
        self.ui.used()
        answer({'count': len(found), 'entries': [self._entry_json(e) for e in found],
                'hash': database_hash(self._shown()), 'id': request.get('id', '')})

    def _get_totp(self, client, request, answer):
        if not client.associated:
            answer(code=ASSOCIATION_FAILED)
            return
        for opened in self.ui.vaults():
            entry = opened.entry(request.get('uuid'))
            if entry is not None:
                code = vault.code(entry)
                answer({'totp': code[0] if code else ''})
                return
        answer(code=NO_VALID_UUID_PROVIDED)

    def _generate_password(self, client, request, answer):
        params = {'password': self.ui.generate()}
        if request.get('requestID'):
            params['requestID'] = request['requestID']
        answer(params)

    def _set_login(self, client, request, answer):
        if not client.associated:
            answer(code=ASSOCIATION_FAILED)
            return
        url = request.get('url')
        if not url:
            answer(code=NO_URL_PROVIDED)
            return
        login, password, uuid = request.get('login') or '', request.get('password') or '', request.get('uuid')
        connected = [opened for opened, _name in self._connected(request)]
        shown = self._shown()
        target = shown if shown in connected else (connected[0] if connected else None)
        if target is None:
            answer(code=ASSOCIATION_FAILED)
            return
        entry = None
        if uuid:
            entry = next((e for e in (o.entry(uuid) for o in connected) if e is not None), None)
            if entry is None and len(uuid) != 32:
                answer(code=NO_VALID_UUID_PROVIDED)
                return
        owner = next((o for o in connected if entry is not None and o.entry(uuid) is entry), target)
        try:
            if entry is not None:
                fields = {'password': password}
                if login:
                    fields['username'] = login
                owner.update(entry, **fields)
            else:
                folder = None
                group_uuid = request.get('groupUuid')
                if request.get('group') and group_uuid:
                    folder = next((g for g, _d in target.folders() if g.uuid.hex == group_uuid), None)
                target.add(folder, vault._host(url)[0] or url, login, password, url=url)
                owner = target
        except (OSError, vault.ChangedElsewhere):
            answer({'count': None, 'entries': None, 'error': 'error', 'hash': database_hash(shown or target)})
            return
        self.ui.changed(owner)
        answer({'count': None, 'entries': None, 'error': 'success', 'hash': database_hash(shown or target)})

    def _delete_entry(self, client, request, answer):
        if not client.associated:
            answer(code=ASSOCIATION_FAILED)
            return
        for opened in self.ui.vaults():
            entry = opened.entry(request.get('uuid'))
            if entry is None:
                continue

            def decided(yes, opened=opened, entry=entry):
                ok = False
                if yes:
                    try:
                        opened.delete(entry)
                        ok = True
                        self.ui.changed(opened)
                    except (OSError, vault.ChangedElsewhere):
                        pass
                answer({'success': 'true' if ok else 'false'})
            self.ui.ask_delete(entry, decided)
            return
        answer(code=NO_VALID_UUID_PROVIDED)

    def _lock_database(self, client, request, answer):
        self.ui.lock()
        answer()

    def _get_database_groups(self, client, request, answer):
        if not client.associated:
            answer(code=ASSOCIATION_FAILED)
            return
        shown = self._shown()

        def children(group):
            return [{'name': sub.name or '', 'uuid': sub.uuid.hex, 'children': children(sub)}
                    for sub in group.subgroups if shown.trash is None or sub.uuid != shown.trash.uuid]
        root = shown.db.root_group
        answer({'groups': {'groups': [{'name': root.name or '', 'uuid': root.uuid.hex, 'children': children(root)}]}})

    def _create_new_group(self, client, request, answer):
        if not client.associated:
            answer(code=ASSOCIATION_FAILED)
            return
        name, shown = request.get('groupName') or '', self._shown()
        if not name:
            answer(code=CANNOT_CREATE_NEW_GROUP)
            return
        try:
            group = shown.folder_path(name)
            shown.save()
        except (OSError, vault.ChangedElsewhere):
            answer(code=CANNOT_CREATE_NEW_GROUP)
            return
        self.ui.changed(shown)
        answer({'name': group.name, 'uuid': group.uuid.hex})

    def _request_autotype(self, client, request, answer):
        answer(code=ACTION_CANCELLED_OR_DENIED)

    # ---------- passkeys ----------

    def _passkeys_register(self, client, request, answer):
        if not client.associated:
            answer(code=ASSOCIATION_FAILED)
            return
        origin = request.get('origin') or ''
        options, code = register_options(request.get('publicKey') or {}, origin)
        if code:
            answer({'response': {'errorCode': code}})
            return
        found = self._search(request, 'https://' + options['rp_id'], passkeys=True)
        if any(vault.passkey_credential_id(e) in options['exclude'] for _o, e in found):
            answer({'response': {'errorCode': PASSKEYS_CREDENTIAL_IS_EXCLUDED}})
            return
        connected = [opened for opened, _name in self._connected(request)]
        target = self._shown() if self._shown() in connected else (connected[0] if connected else None)
        if target is None:
            answer(code=ASSOCIATION_FAILED)
            return

        def decided(yes):
            if not yes:
                answer({'response': {'errorCode': PASSKEYS_REQUEST_CANCELED}})
                return
            credential, credential_id, pem = register(options)
            try:
                entry = self._passkey_entry(target, options, origin)
                for key, value, protect in (
                        (vault.PASSKEY_USERNAME, options['username'], False),
                        (vault.PASSKEY_CREDENTIAL_ID, credential_id, True),
                        (vault.PASSKEY_PRIVATE_KEY, pem, True),
                        (vault.PASSKEY_RELYING_PARTY, options['rp_id'], False),
                        (vault.PASSKEY_USER_HANDLE, options['user_id'], True),
                        (vault.PASSKEY_FLAG_BE, '1', False), (vault.PASSKEY_FLAG_BS, '1', False)):
                    entry.set_custom_property(key, value, protect=protect)
                tags = [t for t in (entry.tags or []) if t != 'Passkey'] + ['Passkey']
                entry.tags = tags
                target.save()
            except (OSError, vault.ChangedElsewhere):
                answer({'response': {'errorCode': PASSKEYS_UNKNOWN_ERROR}})
                return
            self.ui.changed(target)
            answer({'response': credential})
        self.ui.ask_passkey_save(options['rp_id'], options['username'], decided)

    def _passkey_entry(self, target, options, origin):
        """the entry the new passkey goes into: the one password of this site and user without a passkey (Apple
        keeps both together too), else a new one"""
        same = [e for e in target.entries() if vault.passkey(e) is None and (e.username or '') == options['username']
                and any(vault.url_matches(u, origin) for u, _w in vault.entry_urls(e))]
        if len(same) == 1:
            return same[0]
        return target.db.add_entry(target.db.root_group, options['rp_name'], options['username'], '', url=origin,
                                   force_creation=True)

    def _passkeys_get(self, client, request, answer):
        if not client.associated:
            answer(code=ASSOCIATION_FAILED)
            return
        options, code = assertion_options(request.get('publicKey') or {}, request.get('origin') or '')
        if code:
            answer({'response': {'errorCode': code}})
            return
        candidates = []
        for opened, entry in self._search(request, 'https://' + options['rp_id'], passkeys=True):
            if vault.passkey(entry) and vault.passkey(entry)[0] == options['rp_id'] and (
                    vault.passkey_credential_id(entry) in options['allowed']
                    or options['any'] and entry.custom_properties.get(vault.PASSKEY_USER_HANDLE)):
                candidates.append(entry)
        if not candidates:
            answer({'response': {'errorCode': NO_LOGINS_FOUND}})
            return

        def chosen(entry):
            if entry is None:
                answer({'response': {'errorCode': PASSKEYS_REQUEST_CANCELED}})
                return
            try:
                credential = assert_with(options, entry)
            except Exception:
                answer({'response': {'errorCode': PASSKEYS_UNKNOWN_ERROR}})
                return
            self.ui.used()
            answer({'response': credential})
        self.ui.ask_passkey_use(options['rp_id'], candidates, chosen)
