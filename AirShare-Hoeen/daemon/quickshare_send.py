# Quick Share (Google's Nearby Share) sender: files from this computer to Android phones on the same network.
#
# The other half of quickshare.py, as NearDrop's sender does it (github.com/grishka/NearDrop, PROTOCOL.md): phones
# that may be sent to (Quick Share visible to "Everyone", or its share screen open) announce themselves over mDNS
# (_FC9F5ED42C8A._tcp) with their name; this computer connects, takes UKEY2's client side, introduces the files, and
# sends them in chunks once the phone's user accepts. Blocking sockets in a thread of its own: events go out through
# a callback the caller hands to its main loop.

import base64
import hashlib
import hmac
import mimetypes
import os
import random
import select
import socket
import string
import struct
import threading
import time

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from quickshare import (ACCEPT, CANCEL, CONNECTION_REQUEST, CONNECTION_RESPONSE, D2D_SALT, DISCONNECTION,
                        INTRODUCTION, KEEP_ALIVE, LAST_CHUNK, MAX_FRAME, NEXT_PROTOCOL, OS_LINUX, P256_SHA512,
                        PAIRED_KEY_ENCRYPTION, PAIRED_KEY_RESULT, PAIRED_KEY_UNABLE, PAYLOAD_BYTES, PAYLOAD_FILE,
                        PAYLOAD_TRANSFER, PORT, RESPONSE, SECURE_MESSAGE_SALT, SERVICE_TYPE, UKEY_CLIENT_FINISH,
                        UKEY_CLIENT_INIT, UKEY_SERVER_INIT, coordinate, endpoint_info, first, hkdf, parse, pb,
                        pin_code, signed64)

CHUNK = 512 * 1024
CONNECT_TIMEOUT = 10
STEP_TIMEOUT = 30           # a handshake step
CONSENT_TIMEOUT = 120       # the phone's user deciding
WIFI_LAN = 5
DEVICE_TYPES = {1: 'phone', 2: 'tablet', 3: 'laptop'}
FILE_TYPES = {'image': 1, 'video': 2, 'audio': 4}       # FileMetadata.Type; the rest UNKNOWN (0)


class SendError(Exception):
    pass


def b64decode(text):
    text = text.decode() if isinstance(text, bytes) else text
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))


def describe_endpoint(info):
    """(name or None, 'phone' | 'tablet' | 'laptop' | 'device') from a peer's endpoint info"""
    if not info:
        return None, 'device'
    kind = DEVICE_TYPES.get((info[0] >> 1) & 7, 'device')
    hidden = info[0] & 0x10
    if not hidden and len(info) > 17 and len(info) >= 18 + info[17]:
        name = info[18:18 + info[17]].decode('utf-8', 'replace').strip()
        return name or None, kind
    return None, kind


# ---------- finding phones ----------

class Browser:
    """found(key, name, kind, addresses, port) and lost(key), from python-zeroconf's thread. This computer's own
    receiver (same address and port) is left out."""

    def __init__(self, found, lost, include_self=False):
        from zeroconf import IPVersion, ServiceBrowser, ServiceStateChange, Zeroconf
        self.found, self.lost = found, lost
        self.include_self = include_self
        self._change = ServiceStateChange
        self.own = set(own_addresses())
        self.zeroconf = Zeroconf(ip_version=IPVersion.V4Only)
        self.browser = ServiceBrowser(self.zeroconf, SERVICE_TYPE, handlers=[self._changed])

    def _changed(self, zeroconf, service_type, name, state_change):
        if state_change == self._change.Removed:
            self.lost(name)
            return
        info = zeroconf.get_service_info(service_type, name, 3000)
        if info is None:
            return
        addresses = info.parsed_addresses()
        if not self.include_self and info.port == PORT and set(addresses) & self.own:
            return
        try:
            label = b64decode(name.split('.')[0])
            if len(label) < 5 or label[0] != 0x23:
                return
        except ValueError:
            return
        endpoint = info.properties.get(b'n') if info.properties else None
        try:
            device_name, kind = describe_endpoint(b64decode(endpoint) if endpoint else b'')
        except ValueError:
            device_name, kind = None, 'device'
        self.found(name, device_name, kind, addresses, info.port)

    def close(self):
        try:
            self.browser.cancel()
        finally:
            self.zeroconf.close()


def own_addresses():
    try:
        import ifaddr
    except ImportError:
        return []
    return [ip.ip for adapter in ifaddr.get_adapters() for ip in adapter.ips if ip.is_IPv4]


# ---------- sending ----------

def offline_v1(kind, **parts):
    numbers = {'connection_request': 2, 'connection_response': 3, 'payload_transfer': 4, 'keep_alive': 6,
               'disconnection': 7}
    v1 = pb((1, kind), *[(numbers[name], value) for name, value in parts.items()])
    return pb((1, 1), (2, v1))


def sharing_v1(kind, **parts):
    numbers = {'introduction': 2, 'connection_response': 3, 'paired_key_encryption': 4, 'paired_key_result': 5}
    v1 = pb((1, kind), *[(numbers[name], value) for name, value in parts.items()])
    return pb((1, 1), (2, v1))


class Sender:
    """Sends paths to the phone at (address, port). events(kind, **data) from the sending thread:
    'connecting', 'pin' (pin), 'waiting' (for the phone's user), 'sending' (sent, total), 'done',
    'declined', 'failed' (reason), 'canceled'."""

    def __init__(self, address, port, paths, name, events):
        self.address, self.port = address, port
        self.paths = [path for path in paths if os.path.isfile(path)]
        self.name = name
        self.events = events
        self.sock = None
        self.keys = None
        self.sent_seq = self.recv_seq = 0
        self.buffers = {}
        self.canceled = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()

    def cancel(self):
        self.canceled.set()

    # ---------- the socket ----------

    def send_frame(self, data):
        self.sock.sendall(struct.pack('>I', len(data)) + data)

    def _read_exactly(self, count, deadline):
        data = b''
        while len(data) < count:
            if self.canceled.is_set():
                raise SendError('canceled')
            left = deadline - time.monotonic()
            if left <= 0:
                raise SendError('the phone stopped answering')
            ready, _, _ = select.select([self.sock], [], [], min(left, 0.5))
            if not ready:
                continue
            chunk = self.sock.recv(count - len(data))
            if not chunk:
                raise SendError('the phone closed the connection')
            data += chunk
        return data

    def read_frame(self, timeout=STEP_TIMEOUT):
        deadline = time.monotonic() + timeout
        length = struct.unpack('>I', self._read_exactly(4, deadline))[0]
        if length > MAX_FRAME:
            raise SendError('frame too large')
        return self._read_exactly(length, deadline)

    # ---------- the encryption layer ----------

    def send_encrypted(self, offline):
        self.sent_seq += 1
        d2d = pb((1, offline), (2, self.sent_seq))
        padder = padding.PKCS7(128).padder()
        padded = padder.update(d2d) + padder.finalize()
        iv = os.urandom(16)
        encryptor = Cipher(algorithms.AES(self.keys['encrypt']), modes.CBC(iv)).encryptor()
        body = encryptor.update(padded) + encryptor.finalize()
        header = pb((1, 1), (2, 2), (5, iv), (6, pb((1, 13), (2, 1))))
        header_and_body = pb((1, header), (2, body))
        signature = hmac.new(self.keys['send_hmac'], header_and_body, hashlib.sha256).digest()
        self.send_frame(pb((1, header_and_body), (2, signature)))

    def read_offline(self, timeout):
        """the next Nearby Connections frame (v1) after the handshake; keep-alives are answered on the way"""
        while True:
            message = parse(self.read_frame(timeout))
            header_and_body = first(message, 1, b'')
            expected = hmac.new(self.keys['recv_hmac'], header_and_body, hashlib.sha256).digest()
            if not hmac.compare_digest(expected, first(message, 2, b'')):
                raise SendError('bad signature')
            hb = parse(header_and_body)
            iv = first(parse(first(hb, 1, b'')), 5, b'')
            decryptor = Cipher(algorithms.AES(self.keys['decrypt']), modes.CBC(iv)).decryptor()
            padded = decryptor.update(first(hb, 2, b'')) + decryptor.finalize()
            unpadder = padding.PKCS7(128).unpadder()
            d2d = parse(unpadder.update(padded) + unpadder.finalize())
            self.recv_seq += 1
            if first(d2d, 2) != self.recv_seq:
                raise SendError('sequence number')
            v1 = parse(first(parse(first(d2d, 1, b'')), 2, b''))
            if first(v1, 1) == KEEP_ALIVE:
                if not first(parse(first(v1, 6, b'')), 1, 0):
                    self.send_encrypted(offline_v1(KEEP_ALIVE, keep_alive=pb((1, True))))
                continue
            return v1

    def read_sharing(self, timeout):
        """the next Nearby Share frame (v1), put together from its bytes payload"""
        while True:
            v1 = self.read_offline(timeout)
            kind = first(v1, 1)
            if kind == DISCONNECTION:
                raise SendError('the phone disconnected')
            if kind != PAYLOAD_TRANSFER:
                continue
            transfer = parse(first(v1, 4, b''))
            header = parse(first(transfer, 2, b''))
            chunk = parse(first(transfer, 3, b''))
            if first(header, 2) != PAYLOAD_BYTES:
                continue
            payload_id = signed64(first(header, 1, 0))
            data = self.buffers.get(payload_id, b'') + first(chunk, 3, b'')
            if first(chunk, 1, 0) & LAST_CHUNK:
                self.buffers.pop(payload_id, None)
                return parse(first(parse(data), 2, b''))
            self.buffers[payload_id] = data

    def send_sharing(self, data):
        payload_id = random.getrandbits(63)
        header = pb((1, payload_id), (2, PAYLOAD_BYTES), (3, len(data)), (4, False))
        for chunk in (pb((1, 0), (2, 0), (3, data)), pb((1, LAST_CHUNK), (2, len(data)))):
            self.send_encrypted(offline_v1(PAYLOAD_TRANSFER, payload_transfer=pb((1, 1), (2, header), (3, chunk))))

    # ---------- the steps ----------

    def _handshake(self):
        endpoint_id = ''.join(random.choices(string.ascii_uppercase + string.digits, k=4))
        request = pb((1, endpoint_id), (2, self.name), (4, random.getrandbits(31)), (5, WIFI_LAN),
                     (6, endpoint_info(self.name)))
        self.send_frame(offline_v1(CONNECTION_REQUEST, connection_request=request))

        private_key = ec.generate_private_key(ec.SECP256R1())
        numbers = private_key.public_key().public_numbers()
        public_key = pb((1, 1), (2, pb((1, coordinate(numbers.x)), (2, coordinate(numbers.y)))))
        finish = pb((1, UKEY_CLIENT_FINISH), (2, pb((1, public_key))))
        commitment = pb((1, P256_SHA512), (2, hashlib.sha512(finish).digest()))
        client_init = pb((1, UKEY_CLIENT_INIT), (2, pb((1, 1), (2, os.urandom(32)), (3, commitment),
                                                         (4, NEXT_PROTOCOL))))
        self.send_frame(client_init)
        server_init = self.read_frame()
        message = parse(server_init)
        if first(message, 1) != UKEY_SERVER_INIT:
            raise SendError('the phone refused the handshake')
        key = parse(first(parse(first(message, 2, b'')), 4, b''))
        point = parse(first(key, 2, b''))
        peer = ec.EllipticCurvePublicNumbers(int.from_bytes(first(point, 1, b''), 'big'),
                                             int.from_bytes(first(point, 2, b''), 'big'),
                                             ec.SECP256R1()).public_key()
        self.send_frame(finish)

        shared = hashlib.sha256(private_key.exchange(ec.ECDH(), peer)).digest()
        info = client_init + server_init
        auth = hkdf(shared, b'UKEY2 v1 auth', info)
        next_secret = hkdf(shared, b'UKEY2 v1 next', info)
        client = hkdf(next_secret, D2D_SALT, b'client')
        server = hkdf(next_secret, D2D_SALT, b'server')
        self.keys = {
            'encrypt': hkdf(client, SECURE_MESSAGE_SALT, b'ENC:2'),
            'send_hmac': hkdf(client, SECURE_MESSAGE_SALT, b'SIG:1'),
            'decrypt': hkdf(server, SECURE_MESSAGE_SALT, b'ENC:2'),
            'recv_hmac': hkdf(server, SECURE_MESSAGE_SALT, b'SIG:1'),
        }
        self.events('pin', pin=pin_code(auth))

        self.send_frame(offline_v1(CONNECTION_RESPONSE,
                                   connection_response=pb((1, 0), (3, ACCEPT), (4, pb((1, OS_LINUX))))))
        v1 = parse(first(parse(self.read_frame()), 2, b''))
        if first(v1, 1) != CONNECTION_RESPONSE:
            raise SendError('the phone did not answer the connection')
        response = parse(first(v1, 3, b''))
        if first(response, 3, ACCEPT) != ACCEPT and first(response, 1, 0) != 0:
            raise SendError('the phone refused the connection')

    def _paired_keys(self):
        # what Android sends here needs Google's servers to mean anything; random bytes do (NearDrop)
        self.send_sharing(sharing_v1(PAIRED_KEY_ENCRYPTION,
                                     paired_key_encryption=pb((1, os.urandom(72)), (2, os.urandom(6)))))
        while first(self.read_sharing(STEP_TIMEOUT), 1) != PAIRED_KEY_ENCRYPTION:
            pass
        self.send_sharing(sharing_v1(PAIRED_KEY_RESULT, paired_key_result=pb((1, PAIRED_KEY_UNABLE))))
        while first(self.read_sharing(STEP_TIMEOUT), 1) != PAIRED_KEY_RESULT:
            pass

    def _introduce(self):
        self.files = []
        metadata = []
        for path in self.paths:
            payload_id = random.getrandbits(63)
            size = os.path.getsize(path)
            mime = mimetypes.guess_type(path)[0] or 'application/octet-stream'
            kind = FILE_TYPES.get(mime.split('/')[0], 0)
            metadata.append(pb((1, os.path.basename(path)), (2, kind), (3, payload_id), (4, size), (5, mime),
                               (6, random.getrandbits(63))))
            self.files.append((path, payload_id, size))
        self.send_sharing(sharing_v1(INTRODUCTION, introduction=pb(*[(1, item) for item in metadata])))
        self.events('waiting')
        while True:
            v1 = self.read_sharing(CONSENT_TIMEOUT)
            kind = first(v1, 1)
            if kind == CANCEL:
                raise SendError('declined')
            if kind == RESPONSE:
                status = first(parse(first(v1, 3, b'')), 1, 0)
                if status != ACCEPT:
                    raise SendError('declined')
                return

    def _send_files(self):
        total = sum(size for _path, _id, size in self.files)
        sent = 0
        for path, payload_id, size in self.files:
            header = pb((1, payload_id), (2, PAYLOAD_FILE), (3, size), (4, False))
            offset = 0
            with open(path, 'rb') as source:
                while True:
                    if self.canceled.is_set():
                        raise SendError('canceled')
                    body = source.read(CHUNK)
                    if not body:
                        break
                    chunk = pb((1, 0), (2, offset), (3, body))
                    self.send_encrypted(offline_v1(PAYLOAD_TRANSFER,
                                                   payload_transfer=pb((1, 1), (2, header), (3, chunk))))
                    offset += len(body)
                    sent += len(body)
                    self.events('sending', sent=sent, total=total)
                    self._answer_keep_alives()
            last = pb((1, LAST_CHUNK), (2, offset))
            self.send_encrypted(offline_v1(PAYLOAD_TRANSFER, payload_transfer=pb((1, 1), (2, header), (3, last))))

    def _answer_keep_alives(self):
        """a phone checks during long transfers that we are there: answer what came meanwhile"""
        while select.select([self.sock], [], [], 0)[0]:
            v1 = self.read_offline(STEP_TIMEOUT)
            kind = first(v1, 1)
            if kind == DISCONNECTION:
                raise SendError('the phone disconnected')
            if kind == PAYLOAD_TRANSFER:
                transfer = parse(first(v1, 4, b''))
                data = first(parse(first(transfer, 3, b'')), 3, b'')
                if data and first(parse(first(parse(data), 2, b'')), 1) == CANCEL:
                    raise SendError('declined')

    def _run(self):
        try:
            if not self.paths:
                raise SendError('nothing to send')
            self.events('connecting')
            self.sock = socket.create_connection((self.address, self.port), timeout=CONNECT_TIMEOUT)
            self.sock.settimeout(None)
            self._handshake()
            self._paired_keys()
            self._introduce()
            self._send_files()
            try:
                self.send_encrypted(offline_v1(DISCONNECTION, disconnection=b''))
            except OSError:
                pass
            self.events('done')
        except SendError as error:
            reason = str(error)
            if reason == 'declined':
                self.events('declined')
            elif reason == 'canceled':
                self._tell_canceled()
                self.events('canceled')
            else:
                self.events('failed', reason=reason)
        except (OSError, ValueError) as error:
            self.events('failed', reason=getattr(error, 'strerror', None) or str(error))
        finally:
            if self.sock:
                try:
                    self.sock.close()
                except OSError:
                    pass

    def _tell_canceled(self):
        if self.keys and self.sock:
            try:
                self.send_sharing(sharing_v1(CANCEL))
            except OSError:
                pass
