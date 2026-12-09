# Quick Share (Google's Nearby Share) receiver: Android phones on the same network send files, links and text.
#
# The protocol as NearDrop (github.com/grishka/NearDrop, PROTOCOL.md) describes it, over Wi-Fi LAN: this computer
# announces itself over mDNS (_FC9F5ED42C8A._tcp, python-zeroconf) with a TCP port. A phone connects, the two agree on
# keys with UKEY2 (P-256, HKDF-SHA256), and everything after that is AES-256-CBC with HMAC-SHA256, in Nearby
# Connections' frames, which carry Nearby Share's frames. The phone introduces the files, the user accepts (the PIN
# shown on both sides proves it is the same connection), and the files come in chunks.
#
# Messages are protocol buffers; the few fields used are encoded by hand below (field numbers from the .proto files
# NearDrop collected from Chromium).

import base64
import hashlib
import hmac
import os
import random
import socket
import string
import struct
import sys
import time

from cryptography.hazmat.primitives import hashes, padding
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from gi.repository import GLib, GLibUnix

SERVICE_TYPE = '_FC9F5ED42C8A._tcp.local.'
MAX_FRAME = 5 * 1024 * 1024
KEEP_ALIVE_SEC = 10
CONSENT_TIMEOUT_SEC = 60
DEVICE_TYPE_LAPTOP = 3
D2D_SALT = hashlib.sha256(b'D2D').digest()
SECURE_MESSAGE_SALT = hashlib.sha256(b'SecureMessage').digest()

# Nearby Connections (offline_wire_formats.proto)
CONNECTION_REQUEST, CONNECTION_RESPONSE, PAYLOAD_TRANSFER, KEEP_ALIVE, DISCONNECTION = 1, 2, 3, 5, 6
PAYLOAD_BYTES, PAYLOAD_FILE = 1, 2
LAST_CHUNK = 1
OS_LINUX = 100
# UKEY2 (ukey.proto)
UKEY_ALERT, UKEY_CLIENT_INIT, UKEY_SERVER_INIT, UKEY_CLIENT_FINISH = 1, 2, 3, 4
P256_SHA512 = 100
NEXT_PROTOCOL = 'AES_256_CBC-HMAC_SHA256'
# Nearby Share (wire_format.proto)
INTRODUCTION, RESPONSE, PAIRED_KEY_ENCRYPTION, PAIRED_KEY_RESULT, CANCEL = 1, 2, 3, 4, 6
ACCEPT, REJECT, NOT_ENOUGH_SPACE, UNSUPPORTED = 1, 2, 3, 4
PORT = 45721   # where phones connect (announced over mDNS); Hoeen's firewall opens it (hoeen-airshare)
PAIRED_KEY_UNABLE = 3
TEXT_URL = 2


# ------------------------------------------------------------------ protocol buffers

def varint(n):
    n &= (1 << 64) - 1                  # negative int64 as protobuf encodes it
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def pb(*fields):
    """Encode (number, value) pairs: int -> varint, bytes/str -> length delimited, None skipped."""
    out = bytearray()
    for number, value in fields:
        if value is None:
            continue
        if isinstance(value, bool):
            value = int(value)
        if isinstance(value, int):
            out += varint(number << 3) + varint(value)
        else:
            if isinstance(value, str):
                value = value.encode()
            out += varint(number << 3 | 2) + varint(len(value)) + value
    return bytes(out)


def parse(data):
    """Decode into {number: [values]}: varints as ints, length delimited as bytes."""
    fields = {}
    i = 0
    while i < len(data):
        key, i = read_varint(data, i)
        number, wire = key >> 3, key & 7
        if wire == 0:
            value, i = read_varint(data, i)
        elif wire == 2:
            length, i = read_varint(data, i)
            value = data[i:i + length]
            if len(value) != length:
                raise ValueError('truncated field')
            i += length
        elif wire == 1:
            value, i = data[i:i + 8], i + 8
        elif wire == 5:
            value, i = data[i:i + 4], i + 4
        else:
            raise ValueError(f'wire type {wire}')
        fields.setdefault(number, []).append(value)
    return fields


def read_varint(data, i):
    result = shift = 0
    while True:
        if i >= len(data):
            raise ValueError('truncated varint')
        b = data[i]
        i += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, i
        shift += 7


def first(fields, number, default=None):
    values = fields.get(number)
    return values[0] if values else default


def signed64(n):
    return n - (1 << 64) if n >= 1 << 63 else n


def offline_frame(kind, **parts):
    numbers = {'connection_response': 3, 'payload_transfer': 4, 'keep_alive': 6, 'disconnection': 7}
    v1 = pb((1, kind), *[(numbers[name], value) for name, value in parts.items()])
    return pb((1, 1), (2, v1))


def sharing_frame(kind, **parts):
    numbers = {'connection_response': 3, 'paired_key_encryption': 4, 'paired_key_result': 5}
    v1 = pb((1, kind), *[(numbers[name], value) for name, value in parts.items()])
    return pb((1, 1), (2, v1))


def urlsafe_b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip('=')


def endpoint_info(name):
    name = name.encode()[:255]
    return bytes([DEVICE_TYPE_LAPTOP << 1]) + os.urandom(16) + bytes([len(name)]) + name


def hkdf(ikm, salt, info, length=32):
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def coordinate(value):
    # P-256 coordinates come as signed big-endian integers (Java's BigInteger): 33 bytes when the top bit is set
    raw = value.to_bytes(32, 'big')
    return b'\x00' + raw if raw[0] & 0x80 else raw


def pin_code(auth_key):
    """The 4 digits both sides show, from the UKEY2 authentication string (Chromium's algorithm)."""
    result, multiplier = 0, 1
    for byte in auth_key:
        signed = byte - 256 if byte > 127 else byte
        result = (result + signed * multiplier) % 9973
        multiplier = (multiplier * 31) % 9973
    return f'{abs(result):04d}'


def unique_path(folder, name):
    name = os.path.basename(name.replace('\\', '/')).strip() or 'Received file'
    stem, ext = os.path.splitext(name)
    path = os.path.join(folder, name)
    n = 1
    while os.path.exists(path):
        path = os.path.join(folder, f'{stem} ({n}){ext}')
        n += 1
    return path


# ------------------------------------------------------------------ one incoming connection

class Transfer:
    """One phone's connection: handshake, consent, files."""

    def __init__(self, server, sock, address):
        self.server = server
        self.sock = sock
        self.address = address
        self.id = f'qs-{id(self):x}'
        self.inbuf = b''
        self.outbuf = b''
        self.state = 'request'
        self.sender = 'Android'
        self.client_init = None
        self.server_init = None
        self.commitment = None
        self.private_key = None
        self.keys = None
        self.pin = ''
        self.sent_seq = 0
        self.recv_seq = 0
        self.buffers = {}           # bytes payload id -> data so far
        self.files = {}             # file payload id -> {'name', 'path', 'size', 'done', 'handle'}
        self.text = None            # (payload id, kind, title)
        self.total = 0
        self.received = 0
        self.consent_id = 0
        self.closed = False
        sock.setblocking(False)
        self.read_watch = GLibUnix.fd_add_full(GLib.PRIORITY_DEFAULT, sock.fileno(),
                                               GLib.IOCondition.IN | GLib.IOCondition.HUP | GLib.IOCondition.ERR,
                                               self.on_readable)
        self.write_watch = 0
        self.keep_alive_id = GLib.timeout_add_seconds(KEEP_ALIVE_SEC, self.keep_alive)

    # ---------- socket ----------

    def on_readable(self, _fd, condition):
        try:
            data = self.sock.recv(256 * 1024)
        except BlockingIOError:
            return GLib.SOURCE_CONTINUE
        except OSError:
            data = b''
        if not data:
            self.read_watch = 0
            self.close('connection closed')
            return GLib.SOURCE_REMOVE
        self.inbuf += data
        try:
            while len(self.inbuf) >= 4 and not self.closed:
                length = struct.unpack_from('>I', self.inbuf)[0]
                if length > MAX_FRAME:
                    raise ValueError('frame too large')
                if len(self.inbuf) < 4 + length:
                    break
                frame, self.inbuf = self.inbuf[4:4 + length], self.inbuf[4 + length:]
                self.handle(frame)
        except Exception as e:  # noqa: BLE001 -- whatever a phone sends must not take the service down
            print(f'quickshare: {self.address}: {e!r}', file=sys.stderr)
            self.close('protocol error')
            self.read_watch = 0
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE if not self.closed else GLib.SOURCE_REMOVE

    def send_frame(self, data):
        if self.closed:
            return
        self.outbuf += struct.pack('>I', len(data)) + data
        self.flush()

    def flush(self):
        while self.outbuf:
            try:
                sent = self.sock.send(self.outbuf)
            except BlockingIOError:
                break
            except OSError:
                self.outbuf = b''
                return
            self.outbuf = self.outbuf[sent:]
        if self.outbuf and not self.write_watch:
            self.write_watch = GLibUnix.fd_add_full(GLib.PRIORITY_DEFAULT, self.sock.fileno(),
                                                    GLib.IOCondition.OUT, self.on_writable)

    def on_writable(self, _fd, _condition):
        self.write_watch = 0
        self.flush()
        return GLib.SOURCE_REMOVE

    def close(self, reason=None, failed=True):
        if self.closed:
            return
        self.closed = True
        for source in (self.keep_alive_id, self.consent_id, self.write_watch):
            if source:
                GLib.source_remove(source)
        if self.read_watch:
            GLib.source_remove(self.read_watch)
            self.read_watch = 0
        self.keep_alive_id = self.consent_id = self.write_watch = 0
        try:
            self.sock.close()
        except OSError:
            pass
        unfinished = [f for f in self.files.values() if not f['done']]
        for f in unfinished:
            if f.get('handle'):
                f['handle'].close()
                try:
                    os.remove(f['path'])
                except OSError:
                    pass
        if self.state in ('receiving', 'consent') and (unfinished or self.state == 'consent') and failed:
            self.server.event(self, 'failed', reason=reason)
        self.server.forget(self)

    # ---------- frames ----------

    def handle(self, frame):
        if self.state == 'request':
            self.connection_request(frame)
        elif self.state == 'client_init':
            self.ukey_client_init(frame)
        elif self.state == 'client_finish':
            self.ukey_client_finish(frame)
        elif self.state == 'connection_response':
            self.connection_response(frame)
        else:
            self.secure_message(frame)

    def connection_request(self, frame):
        v1 = parse(first(parse(frame), 2, b''))
        if first(v1, 1) != CONNECTION_REQUEST:
            raise ValueError('expected a connection request')
        info = first(parse(first(v1, 2, b'')), 6, b'')
        if len(info) > 17 and info[0] & 0x10 == 0 and len(info) >= 18 + info[17]:
            self.sender = info[18:18 + info[17]].decode('utf-8', 'replace') or self.sender
        self.state = 'client_init'

    def ukey_client_init(self, frame):
        message = parse(frame)
        if first(message, 1) != UKEY_CLIENT_INIT:
            raise ValueError('expected UKEY2 client init')
        init = parse(first(message, 2, b''))
        if first(init, 1) != 1 or len(first(init, 2, b'')) != 32:
            self.alert(100)     # BAD_VERSION
            raise ValueError('UKEY2 version')
        for commitment in init.get(3, []):
            c = parse(commitment)
            if first(c, 1) == P256_SHA512:
                self.commitment = first(c, 2)
        if self.commitment is None:
            self.alert(102)     # BAD_HANDSHAKE_CIPHER
            raise ValueError('no P-256 commitment')
        if first(init, 4, b'').decode() != NEXT_PROTOCOL:
            self.alert(103)     # BAD_NEXT_PROTOCOL
            raise ValueError('next protocol')
        self.client_init = frame
        self.private_key = ec.generate_private_key(ec.SECP256R1())
        numbers = self.private_key.public_key().public_numbers()
        public_key = pb((1, 1), (2, pb((1, coordinate(numbers.x)), (2, coordinate(numbers.y)))))
        server_init = pb((1, 1), (2, os.urandom(32)), (3, P256_SHA512), (4, public_key))
        self.server_init = pb((1, UKEY_SERVER_INIT), (2, server_init))
        self.send_frame(self.server_init)
        self.state = 'client_finish'

    def ukey_client_finish(self, frame):
        message = parse(frame)
        if first(message, 1) != UKEY_CLIENT_FINISH:
            raise ValueError('expected UKEY2 client finish')
        if not hmac.compare_digest(hashlib.sha512(frame).digest(), self.commitment):
            raise ValueError('UKEY2 commitment does not match')
        key = parse(first(parse(first(message, 2, b'')), 1, b''))
        point = parse(first(key, 2, b''))
        x = int.from_bytes(first(point, 1, b''), 'big')
        y = int.from_bytes(first(point, 2, b''), 'big')
        peer = ec.EllipticCurvePublicNumbers(x, y, ec.SECP256R1()).public_key()
        shared = hashlib.sha256(self.private_key.exchange(ec.ECDH(), peer)).digest()
        info = self.client_init + self.server_init
        auth = hkdf(shared, b'UKEY2 v1 auth', info)
        next_secret = hkdf(shared, b'UKEY2 v1 next', info)
        self.pin = pin_code(auth)
        client = hkdf(next_secret, D2D_SALT, b'client')
        server = hkdf(next_secret, D2D_SALT, b'server')
        self.keys = {
            'decrypt': hkdf(client, SECURE_MESSAGE_SALT, b'ENC:2'),
            'recv_hmac': hkdf(client, SECURE_MESSAGE_SALT, b'SIG:1'),
            'encrypt': hkdf(server, SECURE_MESSAGE_SALT, b'ENC:2'),
            'send_hmac': hkdf(server, SECURE_MESSAGE_SALT, b'SIG:1'),
        }
        self.state = 'connection_response'

    def connection_response(self, frame):
        v1 = parse(first(parse(frame), 2, b''))
        if first(v1, 1) != CONNECTION_RESPONSE:
            raise ValueError('expected a connection response')
        response = pb((1, 0), (3, ACCEPT), (4, pb((1, OS_LINUX))))
        self.send_frame(offline_frame(CONNECTION_RESPONSE, connection_response=response))
        self.state = 'paired_key_encryption'
        # what Android sends here needs Google's servers to mean anything; random bytes do (NearDrop)
        self.send_sharing(sharing_frame(PAIRED_KEY_ENCRYPTION,
                                        paired_key_encryption=pb((1, os.urandom(72)), (2, os.urandom(6)))))

    # ---------- encryption layer ----------

    def secure_message(self, frame):
        message = parse(frame)
        header_and_body = first(message, 1, b'')
        signature = first(message, 2, b'')
        expected = hmac.new(self.keys['recv_hmac'], header_and_body, hashlib.sha256).digest()
        if not hmac.compare_digest(expected, signature):
            raise ValueError('bad signature')
        hb = parse(header_and_body)
        iv = first(parse(first(hb, 1, b'')), 5, b'')
        decryptor = Cipher(algorithms.AES(self.keys['decrypt']), modes.CBC(iv)).decryptor()
        padded = decryptor.update(first(hb, 2, b'')) + decryptor.finalize()
        unpadder = padding.PKCS7(128).unpadder()
        plain = unpadder.update(padded) + unpadder.finalize()
        d2d = parse(plain)
        self.recv_seq += 1
        if first(d2d, 2) != self.recv_seq:
            raise ValueError('sequence number')
        self.offline(parse(first(parse(first(d2d, 1, b'')), 2, b'')))

    def send_encrypted(self, offline):
        self.sent_seq += 1
        d2d = pb((1, offline), (2, self.sent_seq))
        padder = padding.PKCS7(128).padder()
        padded = padder.update(d2d) + padder.finalize()
        iv = os.urandom(16)
        encryptor = Cipher(algorithms.AES(self.keys['encrypt']), modes.CBC(iv)).encryptor()
        body = encryptor.update(padded) + encryptor.finalize()
        metadata = pb((1, 13), (2, 1))                     # DEVICE_TO_DEVICE_MESSAGE, version 1
        header = pb((1, 1), (2, 2), (5, iv), (6, metadata))   # HMAC_SHA256, AES_256_CBC
        header_and_body = pb((1, header), (2, body))
        signature = hmac.new(self.keys['send_hmac'], header_and_body, hashlib.sha256).digest()
        self.send_frame(pb((1, header_and_body), (2, signature)))

    def send_sharing(self, data):
        """A Nearby Share frame as a bytes payload: the whole of it, then an empty last chunk (as Android does)."""
        payload_id = random.getrandbits(63)
        header = pb((1, payload_id), (2, PAYLOAD_BYTES), (3, len(data)), (4, False))
        for chunk in (pb((1, 0), (2, 0), (3, data)), pb((1, LAST_CHUNK), (2, len(data)))):
            transfer = pb((1, 1), (2, header), (3, chunk))
            self.send_encrypted(offline_frame(PAYLOAD_TRANSFER, payload_transfer=transfer))

    def offline(self, v1):
        kind = first(v1, 1)
        if kind == KEEP_ALIVE:
            if not first(parse(first(v1, 6, b'')), 1, 0):
                self.send_encrypted(offline_frame(KEEP_ALIVE, keep_alive=pb((1, True))))
        elif kind == DISCONNECTION:
            self.close('the phone disconnected', failed=self.state != 'done')
        elif kind == PAYLOAD_TRANSFER:
            self.payload(parse(first(v1, 4, b'')))

    def keep_alive(self):
        if self.keys and self.state not in ('request', 'client_init', 'client_finish', 'connection_response'):
            self.send_encrypted(offline_frame(KEEP_ALIVE, keep_alive=pb((1, False))))
        return GLib.SOURCE_CONTINUE

    # ---------- payloads ----------

    def payload(self, transfer):
        header = parse(first(transfer, 2, b''))
        chunk = parse(first(transfer, 3, b''))
        payload_id = signed64(first(header, 1, 0))
        kind = first(header, 2)
        offset = first(chunk, 2, 0)
        flags = first(chunk, 1, 0)
        body = first(chunk, 3, b'')
        if kind == PAYLOAD_BYTES:
            if first(header, 3, 0) > MAX_FRAME:
                raise ValueError('bytes payload too large')
            data = self.buffers.get(payload_id, b'')
            if offset != len(data):
                raise ValueError('bytes payload offset')
            data += body
            if flags & LAST_CHUNK:
                self.buffers.pop(payload_id, None)
                self.bytes_payload(payload_id, data)
            else:
                self.buffers[payload_id] = data
        elif kind == PAYLOAD_FILE:
            self.file_chunk(payload_id, offset, body, flags)

    def bytes_payload(self, payload_id, data):
        if self.text and payload_id == self.text[0]:
            self.text_received(data)
            return
        v1 = parse(first(parse(data), 2, b''))
        kind = first(v1, 1)
        if kind == CANCEL:
            self.close('the phone canceled')
        elif self.state == 'paired_key_encryption' and kind == PAIRED_KEY_ENCRYPTION:
            self.send_sharing(sharing_frame(PAIRED_KEY_RESULT, paired_key_result=pb((1, PAIRED_KEY_UNABLE))))
            self.state = 'paired_key_result'
        elif self.state == 'paired_key_result' and kind == PAIRED_KEY_RESULT:
            self.state = 'introduction'
        elif self.state == 'introduction' and kind == INTRODUCTION:
            self.introduction(parse(first(v1, 2, b'')))

    def introduction(self, intro):
        folder = self.server.folder
        for meta in intro.get(1, []):
            m = parse(meta)
            name = first(m, 1, b'').decode('utf-8', 'replace')
            size = first(m, 4, 0)
            payload_id = signed64(first(m, 3, 0))
            self.files[payload_id] = {'name': os.path.basename(name) or 'Received file', 'size': size,
                                      'path': None, 'received': 0, 'done': False, 'handle': None}
            self.total += size
        texts = intro.get(2, [])
        if not self.files and len(texts) == 1:
            t = parse(texts[0])
            self.text = (signed64(first(t, 4, 0)), first(t, 3, 0), first(t, 2, b'').decode('utf-8', 'replace'))
        if not self.files and not self.text:
            # Wi-Fi credentials, apps, streams
            self.respond(UNSUPPORTED)
            self.close('nothing that can be received', failed=False)
            return
        free = os.statvfs(folder)
        if self.total and self.total > free.f_bavail * free.f_frsize - 1024 ** 3:
            self.respond(NOT_ENOUGH_SPACE)
            self.server.event(self, 'failed', reason='not enough space')
            self.close(failed=False)
            return
        self.state = 'consent'
        self.consent_id = GLib.timeout_add_seconds(CONSENT_TIMEOUT_SEC, self.consent_timeout)
        self.server.event(self, 'asking')

    def consent_timeout(self):
        self.consent_id = 0
        self.decline()
        return GLib.SOURCE_REMOVE

    def accept(self):
        if self.state != 'consent' or self.closed:
            return
        if self.consent_id:
            GLib.source_remove(self.consent_id)
            self.consent_id = 0
        for f in self.files.values():
            f['path'] = unique_path(self.server.folder, f['name'])
            f['handle'] = open(f['path'], 'xb')
        self.state = 'receiving'
        self.respond(ACCEPT)
        self.server.event(self, 'receiving')
        if self.files and all(f['size'] == 0 for f in self.files.values()):
            for f in self.files.values():
                f['handle'].close()
                f['done'] = True
            self.finished()

    def decline(self):
        if self.state != 'consent' or self.closed:
            return
        self.respond(REJECT)
        self.server.event(self, 'declined')
        self.close(failed=False)

    def respond(self, status):
        self.send_sharing(sharing_frame(RESPONSE, connection_response=pb((1, status))))

    def file_chunk(self, payload_id, offset, body, flags):
        f = self.files.get(payload_id)
        if f is None or self.state != 'receiving':
            raise ValueError('unexpected file payload')
        if offset != f['received'] or f['received'] + len(body) > f['size']:
            raise ValueError('file chunk out of place')
        if body:
            f['handle'].write(body)
            f['received'] += len(body)
            self.received += len(body)
            self.server.progress(self)
        if flags & LAST_CHUNK:
            f['handle'].close()
            f['handle'] = None
            f['done'] = True
            if all(x['done'] for x in self.files.values()):
                self.finished()

    def text_received(self, data):
        payload_id, kind, title = self.text
        text = data.decode('utf-8', 'replace')
        if kind == TEXT_URL:
            self.server.event(self, 'done', url=text)
        else:
            path = unique_path(self.server.folder, time.strftime('Text %Y-%m-%d %H.%M.%S.txt'))
            with open(path, 'x') as f:
                f.write(text)
            self.files[payload_id] = {'name': os.path.basename(path), 'path': path, 'size': len(data),
                                      'received': len(data), 'done': True, 'handle': None}
            self.server.event(self, 'done')
        self.state = 'done'
        self.disconnect()

    def finished(self):
        self.state = 'done'
        self.server.event(self, 'done')
        self.disconnect()

    def disconnect(self):
        self.send_encrypted(offline_frame(DISCONNECTION, disconnection=b''))
        GLib.timeout_add(500, lambda: self.close(failed=False) or GLib.SOURCE_REMOVE)

    def alert(self, kind):
        self.send_frame(pb((1, UKEY_ALERT), (2, pb((1, kind)))))

    def describe(self):
        return {
            'id': self.id,
            'protocol': 'quickshare',
            'sender': self.sender,
            'pin': self.pin,
            'files': [f['name'] for f in self.files.values()],
            'paths': [f['path'] for f in self.files.values() if f['path'] and f['done']],
            'text': self.text[2] if self.text else '',
            'size': self.total,
            'progress': self.received / self.total if self.total else (1.0 if self.state == 'done' else 0.0),
        }


# ------------------------------------------------------------------ the server

class QuickShareServer:
    """Listens and announces while started. on_event(transfer description, state, extra) for asking, receiving,
    progress, done, declined and failed; a transfer that asks waits for accept(id) or decline(id)."""

    def __init__(self, on_event):
        self.on_event = on_event
        self.folder = None
        self.name = None
        self.listener = None
        self.watch = 0
        self.zeroconf = None
        self.service = None
        self.transfers = {}
        self.last_progress = {}

    @property
    def running(self):
        return self.listener is not None

    @staticmethod
    def _listen(port):
        """a TCP socket on port (0: any), IPv6 and IPv4 where the system has IPv6"""
        try:
            listener = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
            listener.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            listener.bind(('::', port))
        except OSError:
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            listener.bind(('0.0.0.0', port))
        return listener

    def start(self, name, folder):
        if self.running:
            return
        self.name, self.folder = name, folder
        # Hoeen's firewall lets phones in on this port (firewalld service hoeen-airshare); any other when it is taken
        try:
            listener = self._listen(PORT)
        except OSError:
            listener = self._listen(0)
        listener.listen(8)
        listener.setblocking(False)
        self.listener = listener
        self.watch = GLibUnix.fd_add_full(GLib.PRIORITY_DEFAULT, listener.fileno(), GLib.IOCondition.IN,
                                          self.on_incoming)
        self.announce(listener.getsockname()[1])

    @staticmethod
    def addresses():
        """The IPv4 addresses phones on the network can reach: not loopback, not AirDrop's link."""
        import ifaddr
        found = []
        for adapter in ifaddr.get_adapters():
            if adapter.nice_name in ('lo', 'awdl0') or adapter.nice_name.startswith(('docker', 'veth', 'virbr')):
                continue
            for ip in adapter.ips:
                if ip.is_IPv4 and not ip.ip.startswith(('127.', '169.254.')):
                    found.append(ip.ip)
        return found

    def announce(self, port):
        # python-zeroconf answers mDNS queries from threads of its own
        from zeroconf import IPVersion, ServiceInfo, Zeroconf
        endpoint_id = ''.join(random.choices(string.ascii_uppercase + string.digits, k=4)).encode()
        instance = urlsafe_b64(bytes([0x23]) + endpoint_id + bytes([0xFC, 0x9F, 0x5E, 0x00, 0x00]))
        self.zeroconf = Zeroconf(ip_version=IPVersion.V4Only)
        self.service = ServiceInfo(SERVICE_TYPE, f'{instance}.{SERVICE_TYPE}', port=port,
                                   properties={'n': urlsafe_b64(endpoint_info(self.name))},
                                   server=f'{socket.gethostname()}-quickshare.local.',
                                   parsed_addresses=self.addresses())
        self.zeroconf.register_service(self.service, allow_name_change=True)

    def stop(self):
        if not self.running:
            return
        for transfer in list(self.transfers.values()):
            transfer.close('turned off')
        if self.watch:
            GLib.source_remove(self.watch)
            self.watch = 0
        self.listener.close()
        self.listener = None
        if self.zeroconf:
            try:
                self.zeroconf.unregister_service(self.service)
            finally:
                self.zeroconf.close()
            self.zeroconf = self.service = None

    def on_incoming(self, _fd, _condition):
        try:
            sock, address = self.listener.accept()
        except OSError:
            return GLib.SOURCE_CONTINUE
        transfer = Transfer(self, sock, address[0])
        self.transfers[transfer.id] = transfer
        return GLib.SOURCE_CONTINUE

    def forget(self, transfer):
        self.transfers.pop(transfer.id, None)
        self.last_progress.pop(transfer.id, None)

    def event(self, transfer, state, **extra):
        self.on_event(transfer.describe(), state, extra)

    def progress(self, transfer):
        # a few updates a second are enough for a progress bar
        now = time.monotonic()
        if now - self.last_progress.get(transfer.id, 0) >= 0.25:
            self.last_progress[transfer.id] = now
            self.event(transfer, 'progress')

    def accept(self, transfer_id):
        transfer = self.transfers.get(transfer_id)
        if transfer:
            transfer.accept()

    def decline(self, transfer_id):
        transfer = self.transfers.get(transfer_id)
        if transfer:
            transfer.decline()
