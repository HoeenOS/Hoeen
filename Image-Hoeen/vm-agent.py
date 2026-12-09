#!/usr/bin/python3
"""Runs a command in the VM as root through its guest agent (QEMU's, the image has it) and passes on its output and
exit code: vm-agent.py SOCKET COMMAND [ARGS…] (vm.sh update uses it). The command may take minutes."""

import base64
import json
import socket
import sys
import time


def call(sock, command, arguments=None):
    message = {'execute': command}
    if arguments is not None:
        message['arguments'] = arguments
    sock.sendall(json.dumps(message).encode() + b'\n')
    data = b''
    while not data.endswith(b'\n'):
        chunk = sock.recv(65536)
        if not chunk:
            raise SystemExit('The guest agent closed the connection')
        data += chunk
    reply = json.loads(data.decode().strip().splitlines()[-1])
    if 'error' in reply:
        raise SystemExit(reply['error'].get('desc', reply['error']))
    return reply['return']


def main():
    path, argv = sys.argv[1], sys.argv[2:]
    sock = socket.socket(socket.AF_UNIX)
    try:
        sock.connect(path)
    except OSError:
        raise SystemExit('The VM is not running (no guest agent): start it with ./vm.sh')
    sock.settimeout(60)
    sync = int(time.time()) % 100000
    sock.sendall(json.dumps({'execute': 'guest-sync-delimited', 'arguments': {'id': sync}}).encode() + b'\n')
    buffer = b''
    while str(sync).encode() not in buffer:
        buffer += sock.recv(4096)
    pid = call(sock, 'guest-exec', {'path': argv[0], 'arg': argv[1:], 'capture-output': True})['pid']
    while True:
        status = call(sock, 'guest-exec-status', {'pid': pid})
        if status['exited']:
            break
        time.sleep(0.5)
    sys.stdout.write(base64.b64decode(status.get('out-data', '')).decode(errors='replace'))
    sys.stderr.write(base64.b64decode(status.get('err-data', '')).decode(errors='replace'))
    return status.get('exitcode', 0)


if __name__ == '__main__':
    sys.exit(main())
